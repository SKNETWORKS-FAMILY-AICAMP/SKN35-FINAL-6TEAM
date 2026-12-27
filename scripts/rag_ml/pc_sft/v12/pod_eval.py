"""RunPod에서 정답 없이 V12 확대 시험을 수행한다. 중단 시 완료된 묶음부터 검증하고 건너뛴다."""

import gc
import hashlib
import json
import time
from pathlib import Path

ORDER = ("v12", "base", "v6", "v11", "v7-e", "v8-30k", "v9-100k", "v10-60k")
BATCH = 100
BLOCK = 2500
TOTAL = 12500


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def batches():
    for start in range(0, TOTAL, BLOCK):
        for name in ORDER:
            yield name, start, f"{start:05}-{name}.json"


def validate(block, ids, fingerprint):
    if block["run"] != fingerprint or [a["id"] for a in block["answers"]] != ids:
        raise ValueError("입력 해시 또는 응답 순서 불일치")
    if not all(
        isinstance(a["answer"], str) and len(a["answer"]) <= 4096
        for a in block["answers"]
    ):
        raise ValueError("응답 형식 오류")


def infer(rt, tok, ids, model):
    torch = rt.torch
    texts = []
    with torch.inference_mode():
        for offset in range(0, len(ids), BATCH):
            part = ids[offset : offset + BATCH]
            width = max(map(len, part))
            result = model.generate(
                input_ids=torch.tensor(
                    [[tok.eos_token_id] * (width - len(x)) + x for x in part],
                    device="cuda",
                ),
                attention_mask=torch.tensor(
                    [[0] * (width - len(x)) + [1] * len(x) for x in part], device="cuda"
                ),
                do_sample=False,
                num_beams=1,
                use_cache=True,
                pad_token_id=tok.eos_token_id,
                max_new_tokens=128,
            )
            texts.extend(
                t.strip()
                for t in tok.batch_decode(result[:, width:], skip_special_tokens=True)
            )
    return texts


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf8")
    tmp.replace(path)


def run():
    import runtime as rt
    from peft import PeftModel

    spec = json.loads(Path("manifest.json").read_bytes())
    fingerprint = sha(Path("SHA256SUMS"))
    if (
        spec["revision"] != rt.REV
        or spec["batch"] != BATCH
        or set(spec["models"]) != set(ORDER)
    ):
        raise ValueError("시험 모델·배치 변경")
    rt.BASE = Path("base").resolve()
    tok = rt.load_tokenizer()
    inputs = [
        json.loads(line) for line in Path("inputs.jsonl").read_bytes().splitlines()
    ]
    keys = [x["id"] for x in inputs]
    tokens = [rt.encode_prompt(tok, x["messages"]) for x in inputs]
    digest = hashlib.sha256(
        json.dumps(tokens, separators=(",", ":")).encode()
    ).hexdigest()
    if (
        len(set(keys)) != TOTAL
        or len(inputs) != TOTAL
        or digest != spec["input_ids_sha256"]
        or max(map(len, tokens)) + 128 > 1024
    ):
        raise ValueError("맥북 토큰 또는 문항과 불일치")
    out = Path("results")
    out.mkdir(exist_ok=True)
    print(
        "VERIFIED",
        len(inputs),
        "questions",
        rt.torch.cuda.get_device_name(),
        rt.torch.__version__,
        flush=True,
    )
    for name, start, filename in batches():
        path = out / filename
        ids = keys[start : start + BLOCK]
        if not path.exists():
            begin = time.monotonic()
            model = rt.load_model()
            if name != "base":
                model = PeftModel.from_pretrained(
                    model, Path("models") / name, is_trainable=False
                )
            model.eval()
            print("START", name, start, flush=True)
            texts = infer(rt, tok, tokens[start : start + BLOCK], model)
            answers = [{"id": k, "answer": a} for k, a in zip(ids, texts, strict=True)]
            block = {
                "run": fingerprint,
                "model": name,
                "start": start,
                "seconds": round(time.monotonic() - begin, 3),
                "answers": answers,
            }
            validate(block, ids, fingerprint)
            save(path, block)
            del model
            gc.collect()
            rt.torch.cuda.empty_cache()
        block = json.loads(path.read_bytes())
        validate(block, ids, fingerprint)
        if block["model"] != name or block["start"] != start:
            raise ValueError("모델별 저장 위치 오류")
        print("DONE", filename, block["seconds"], sha(path), flush=True)
    print("ALL COMPLETE", TOTAL * len(ORDER), flush=True)


if __name__ == "__main__":
    run()
