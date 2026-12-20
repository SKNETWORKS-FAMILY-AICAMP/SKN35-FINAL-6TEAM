"""한 CUDA 모델에서 PC 의도 LoRA와 기본 모델의 구조화 생성을 분리한다."""

import argparse
import json
import re
import sys

from run import (
    DATA,
    EXTRA_VALIDATIONS,
    HERE,
    MAX_LENGTH,
    MAX_NEW,
    PROMPTS,
    check,
    digest,
    dumps,
    messages,
    rag_queries,
    unique_fields,
    valid,
)

# 초기 세 버전은 공통 검증만 사용한다. 이후 버전은 학습기의 검증 목록을 따른다.
DATASETS = (
    "v1",
    "v2",
    "v3",
    *(key.removeprefix("intent-") for key in EXTRA_VALIDATIONS),
)


def parse_plan(text):
    target = json.loads(text, object_pairs_hook=unique_fields)
    if not valid(target, "plan"):
        raise ValueError("잘못된 의도 출력")
    return target


def project(text):
    return project_plan(parse_plan(text))


def project_plan(target):
    # 학습 모델이 추정한 금액, 구매 승인, 상품 선택은 실행 경로로 보내지 않는다.
    queries = rag_queries(target)
    if target["intent"] in {"price", "stock", "support", "recall", "accept"} or (
        not queries and not target.get("ask")
    ):
        return None
    return {
        "intent": target["intent"],
        "ask": target.get("ask"),
        "query": " ".join(queries[:2]),
    }


def verify(run, revision, data=None):
    cfg = json.loads((run / "run.json").read_text("utf8"))
    files = [
        {"file": "manifest.json", "sha256": digest((data or DATA) / "manifest.json")}
    ]
    if (
        cfg["revision"] != revision
        or cfg["system"] != PROMPTS
        or cfg["input_sha256"] != files
    ):
        raise ValueError("기본 모델, 지침 또는 학습 데이터 버전이 다릅니다.")
    expected = json.loads((run / "complete.json").read_text("utf8"))["adapter_sha256"]
    if digest(run / "adapter/adapter_model.safetensors") != expected:
        raise ValueError("어댑터 체크섬이 다릅니다.")
    return expected


def resolve_run(dataset, name):
    if dataset not in DATASETS:
        raise ValueError("지원하지 않는 데이터 버전")
    if name is None:
        name = f"pc-{dataset}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,55}", name):
        raise ValueError("학습 실행 이름을 확인하세요.")
    data = DATA.parent / f"intent-{dataset}"
    manifest = json.loads((data / "manifest.json").read_text("utf8"))
    if manifest.get("dataset", "intent-v1") != data.name:
        raise ValueError("선택한 버전과 데이터 폴더가 다릅니다.")
    check(data)
    return data, data / "runs" / name


def structured_prompt(data):
    instruction, schema, payload = data["instructions"], data["schema"], data["input"]
    if (
        not isinstance(instruction, str)
        or not isinstance(schema, dict)
        or not isinstance(payload, str)
    ):
        raise TypeError("구조화 생성 요청 형식 오류")
    return [
        {
            "role": "system",
            "content": instruction
            + "\n아래 JSON Schema를 만족하는 JSON 객체 하나만 출력한다. "
            "마크다운이나 해설을 붙이지 않는다.\n" + dumps(schema),
        },
        {"role": "user", "content": payload},
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=DATASETS, default="v1")
    parser.add_argument("--run")
    args = parser.parse_args()
    data_dir, run = resolve_run(args.dataset, args.run)
    sys.path.insert(0, str(HERE.parent / "interior_sft"))
    from peft import PeftModel
    from runtime import REV, encode_prompt, generate, load_model, load_tokenizer
    from serve import serve_local

    checksum = verify(run, REV, data_dir)
    identity = f"{args.dataset}/{run.name}"
    tok = load_tokenizer()
    model = PeftModel.from_pretrained(
        load_model(), run / "adapter", is_trainable=False
    ).eval()
    if not model.active_adapters or model.get_model_status().merged_adapters:
        raise RuntimeError("PC 의도 어댑터를 활성화할 수 없습니다.")

    def reply(data):
        if not isinstance(data, dict):
            raise TypeError("잘못된 모델 요청")
        task = data.get("task", "plan")
        meta = {"model": identity, "adapter_sha256": checksum, "task": task}
        if task == "identity":
            return dumps(
                {"model": identity, "adapter_sha256": checksum, "revision": REV}
            ), meta
        if task == "structured":
            # The intent adapter was trained on short Plan/Route JSON, not dialogue or ranking.
            with model.disable_adapter():
                output = generate(
                    model, tok, structured_prompt(data), max_new_tokens=2048
                )
            parsed = json.loads(output, object_pairs_hook=unique_fields)
            if not isinstance(parsed, dict):
                raise ValueError("JSON 객체가 필요합니다.")
            return dumps({"model": identity, "text": dumps(parsed)}), dict(
                meta, active=[]
            )
        if task != "plan":
            raise ValueError("지원하지 않는 모델 작업")
        turns = data["turns"]
        if (
            not isinstance(turns, list)
            or len(turns) not in (1, 3, 5)
            or not all(isinstance(t, str) and 0 < len(t) <= 2000 for t in turns)
        ):
            raise ValueError("잘못된 상담 이력")
        while True:
            prompt = messages({"task": "plan", "turns": turns})
            if len(encode_prompt(tok, prompt)) + MAX_NEW <= MAX_LENGTH:
                break
            if len(turns) == 1:
                raise ValueError("입력 길이 초과")
            turns = turns[2:]
        output = generate(model, tok, prompt, max_new_tokens=MAX_NEW)
        plan = parse_plan(output)
        hint = project_plan(plan) or {
            "intent": plan["intent"],
            "ask": plan.get("ask"),
            "query": "",
        }
        return dumps(dict(**hint, plan=plan, model=identity)), dict(
            meta, active=model.active_adapters
        )

    print(f"PC {identity} · {REV} · adapter {checksum[:12]}", flush=True)
    serve_local(reply, run / "inference.jsonl", port=18762)


if __name__ == "__main__":
    main()
