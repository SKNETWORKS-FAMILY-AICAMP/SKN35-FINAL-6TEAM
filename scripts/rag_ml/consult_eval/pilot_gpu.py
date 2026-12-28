"""비공개 V12 이미지에서만 실행한다. 고정 입력 이외의 자료는 읽지 않는다."""

import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

APP = Path("/app")
JOB = Path("/tmp/bw240")
STAGES = ("plan", "answer")


def pc_runner():
    import runtime as rt
    from peft import PeftModel
    from runpod_worker import verify_files
    from serve_intent import REPLY_DIR, verify_reply

    rt.BASE = APP / "base" / rt.REV
    verify_files(APP, rt.BASE, rt.MODEL, rt.REV)
    verify_reply(REPLY_DIR, rt.MODEL, rt.REV)
    tok = rt.load_tokenizer()
    net = PeftModel.from_pretrained(
        rt.load_model(), str(APP / "pc-v5/adapter"), is_trainable=False
    )
    net.load_adapter(str(REPLY_DIR), adapter_name="reply_v12", is_trainable=False)
    torch = rt.torch
    print("CUDA", torch.cuda.get_device_name(0), torch.__version__, flush=True)

    def run(group, stage):
        adapter = "default" if stage == "plan" else "reply_v12"
        net.set_adapter(adapter)
        net.eval()
        if net.active_adapters != [adapter]:
            raise ValueError("어댑터 확인")
        torch.cuda.synchronize()
        start = time.perf_counter()
        prompts = [rt.encode_prompt(tok, r[stage]) for r in group]
        width = max(map(len, prompts))
        if width + 256 > 1024:
            raise ValueError("길이 초과")
        if len(group) == 1:
            texts = [rt.generate(net, tok, group[0][stage], max_new_tokens=256)]
        else:
            with torch.inference_mode():
                out = net.generate(
                    input_ids=torch.tensor(
                        [[tok.eos_token_id] * (width - len(x)) + x for x in prompts],
                        device="cuda",
                    ),
                    attention_mask=torch.tensor(
                        [[0] * (width - len(x)) + [1] * len(x) for x in prompts],
                        device="cuda",
                    ),
                    max_new_tokens=256,
                    do_sample=False,
                    num_beams=1,
                    pad_token_id=tok.eos_token_id,
                    use_cache=True,
                )
                texts = tok.batch_decode(out[:, width:], skip_special_tokens=True)
        torch.cuda.synchronize()
        seconds = time.perf_counter() - start
        return [
            (t.strip(), seconds, len(tok.encode(t, add_special_tokens=False)))
            for t in texts
        ]

    return run


def room_runner(parallel=8, timeout=95):
    import worker

    cmd = worker.QWEN
    cmd[cmd.index("--parallel") + 1] = str(parallel)
    cmd[cmd.index("--ctx-size") + 1] = str(2048 * parallel)
    worker.ready("interior", timeout=max(110, timeout))

    def complete(messages):
        conn = HTTPConnection("127.0.0.1", 18761, timeout=timeout)
        start = time.perf_counter()
        try:
            req = {
                "messages": messages,
                "model": "Qwen3.5-9B",
                "temperature": 0,
                "max_tokens": 256,
                "stream": False,
            }
            conn.request(
                "POST",
                "/v1/chat/completions",
                json.dumps(req, ensure_ascii=False).encode(),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            result = json.load(response)
            if response.status != 200:
                raise RuntimeError("Qwen 응답 오류")
            text = result["choices"][0]["message"]["content"] or ""
            return (
                text.strip(),
                time.perf_counter() - start,
                result["usage"]["completion_tokens"],
            )
        finally:
            conn.close()

    def run(group, stage):
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            return list(pool.map(complete, [q[stage] for q in group]))

    return run


def main():
    os.chdir(APP)
    sys.path[:0] = [
        str(APP),
        str(APP / "scripts/rag_ml/pc_intent"),
        str(APP / "scripts/rag_ml/interior_sft"),
    ]
    rows = [
        json.loads(line) for line in (JOB / "pilot.jsonl").read_bytes().splitlines()
    ]
    singles = set(json.loads((JOB / "singles.json").read_bytes()))
    if len({q["id"] for q in rows}) != 240 or len(singles) != 48:
        raise ValueError("시험 수량")
    with (JOB / "gpu.jsonl").open("x", encoding="utf8") as f:
        for domain, factory in [("pc", pc_runner), ("interior", room_runner)]:
            start = time.monotonic()
            run = factory()
            print("READY", domain, round(time.monotonic() - start, 3), flush=True)
            for single in [True, False]:
                section = [
                    q
                    for q in rows
                    if q["domain"] == domain and (q["id"] in singles) == single
                ]
                width = 1 if single else 24
                for i in range(0, len(section), width):
                    group = section[i : i + width]
                    for stage in STAGES:
                        start = time.perf_counter()
                        outputs = run(group, stage)
                        batch_sec = time.perf_counter() - start
                        for q, (text, elapsed, tokens) in zip(
                            group, outputs, strict=True
                        ):
                            record = {
                                "id": q["id"],
                                "input_hash": q["input_hash"],
                                "stage": stage,
                                "domain": domain,
                                "text": text,
                                "seconds": elapsed,
                                "group_size": len(group),
                                "share_seconds": batch_sec / len(group),
                                "tokens": tokens,
                            }
                            print(
                                json.dumps(record, ensure_ascii=False),
                                file=f,
                                flush=True,
                            )
                    if (i + width) % 8 == 0:
                        print("DONE", domain, width, i + width, flush=True)
    data = (JOB / "gpu.jsonl").read_bytes()
    if len(data.splitlines()) != 480:
        raise ValueError("응답 누락")
    (JOB / "done").write_text(hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
