"""임시 GPU Pod에서 정답 없이 여섯 모델을 같은 순서로 평가한다."""

import gc
import hashlib
import json
import time
from pathlib import Path


def infer(rt, tok, model, parts, limit, batch):
    torch = rt.torch
    texts = []
    with torch.inference_mode():
        for start in range(0, len(parts), batch):
            ids = parts[start : start + batch]
            width = max(map(len, ids))
            outputs = model.generate(
                input_ids=torch.tensor(
                    [[tok.eos_token_id] * (width - len(x)) + x for x in ids],
                    device="cuda",
                ),
                attention_mask=torch.tensor(
                    [[0] * (width - len(x)) + [1] * len(x) for x in ids], device="cuda"
                ),
                max_new_tokens=limit,
                do_sample=False,
                num_beams=1,
                pad_token_id=tok.eos_token_id,
                use_cache=True,
            )
            texts.extend(
                t.strip()
                for t in tok.batch_decode(outputs[:, width:], skip_special_tokens=True)
            )
    return texts


def validate(block, name, fingerprint, keys):
    if (
        block["model"] != name
        or block["run"] != fingerprint
        or [a["id"] for a in block["answers"]] != keys
    ):
        raise ValueError("모델·입력 지문·문항 순서 불일치")
    if not all(
        isinstance(a["answer"], str) and len(a["answer"]) <= 8192
        for a in block["answers"]
    ):
        raise ValueError("응답 형식 오류")


def main():
    import runtime as rt
    from peft import PeftModel

    spec = json.loads(Path("intent-spec.json").read_bytes())
    rt.BASE = Path("base").resolve()
    if spec["revision"] != rt.REV or spec["models"] != [
        "base",
        "v1",
        "v2",
        "v3",
        "v4",
        "v5",
    ]:
        raise ValueError("기준 모델 변경")
    tok = rt.load_tokenizer()
    rows = [json.loads(x) for x in Path("inputs.jsonl").read_bytes().splitlines()]
    ids = [rt.encode_prompt(tok, r["messages"]) for r in rows]
    keys = [r["id"] for r in rows]
    if (
        len(set(keys)) != 1057
        or len(rows) != 1057
        or max(map(len, ids)) + 256 > 1024
        or hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode()).hexdigest()
        != spec["input_ids_sha256"]
    ):
        raise ValueError("맥북과 토큰 불일치")
    print("VERIFIED", len(keys), rt.torch.cuda.get_device_name(), flush=True)
    out = Path("intent-results")
    out.mkdir(exist_ok=True)
    run = hashlib.sha256(Path("SHA256SUMS").read_bytes()).hexdigest()
    for name in spec["models"]:
        file = out / (name + ".json")
        if not file.exists():
            print("START", name, flush=True)
            start = time.monotonic()
            model = rt.load_model()
            if name != "base":
                model = PeftModel.from_pretrained(
                    model, Path("models") / name, is_trainable=False
                )
            model.eval()
            answers = {}
            for task, limit in (("route", 40), ("plan", 256)):
                idx = [i for i, r in enumerate(rows) if r["task"] == task]
                texts = infer(
                    rt, tok, model, [ids[i] for i in idx], limit, spec["batch"]
                )
                answers.update(zip(idx, texts, strict=True))
            block = {
                "model": name,
                "run": run,
                "seconds": round(time.monotonic() - start, 3),
                "answers": [
                    {"id": k, "answer": answers[i]} for i, k in enumerate(keys)
                ],
            }
            validate(block, name, run, keys)
            temp = file.with_suffix(".tmp")
            temp.write_text(
                json.dumps(block, ensure_ascii=False) + "\n", encoding="utf8"
            )
            temp.replace(file)
            del model
            gc.collect()
            rt.torch.cuda.empty_cache()
        validate(json.loads(file.read_bytes()), name, run, keys)
        print("DONE", name, flush=True)


if __name__ == "__main__":
    main()
