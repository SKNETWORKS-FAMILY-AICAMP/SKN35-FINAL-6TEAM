"""검증한 PC LoRA로만 로컬 검색 보조 정보를 생성한다."""

import argparse
import json
import re
import sys

from run import (
    DATA,
    HERE,
    MAX_LENGTH,
    MAX_NEW,
    PROMPTS,
    digest,
    dumps,
    messages,
    rag_queries,
    unique_fields,
    valid,
)


def project(text):
    target = json.loads(text, object_pairs_hook=unique_fields)
    if not valid(target, "plan"):
        raise ValueError("잘못된 의도 출력")
    # 학습 모델이 추정한 금액, 구매 승인, 상품 선택은 실행 경로로 보내지 않는다.
    queries = rag_queries(target)
    if target["intent"] in {"price", "stock", "support", "recall", "accept"} or (
        not queries and not target.get("ask")
    ):
        return None
    return dict(intent=target["intent"], ask=target.get("ask"), query=" ".join(queries[:2]))


def verify(run, revision):
    cfg = json.loads((run / "run.json").read_text("utf8"))
    files = [dict(file="manifest.json", sha256=digest(DATA / "manifest.json"))]
    if cfg["revision"] != revision or cfg["system"] != PROMPTS or cfg["input_sha256"] != files:
        raise ValueError("기본 모델, 지침 또는 학습 데이터 버전이 다릅니다.")
    expected = json.loads((run / "complete.json").read_text("utf8"))["adapter_sha256"]
    if digest(run / "adapter/adapter_model.safetensors") != expected:
        raise ValueError("어댑터 체크섬이 다릅니다.")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="pc-v1")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,55}", args.run):
        parser.error("학습 실행 이름을 확인하세요.")
    sys.path.insert(0, str(HERE.parent / "interior_sft"))
    from peft import PeftModel
    from runtime import REV, encode_prompt, generate, load_model, load_tokenizer
    from serve import serve_local

    run = DATA / "runs" / args.run
    checksum = verify(run, REV)
    tok = load_tokenizer()
    model = PeftModel.from_pretrained(load_model(), run / "adapter", is_trainable=False).eval()
    if not model.active_adapters or model.get_model_status().merged_adapters:
        raise RuntimeError("PC 의도 어댑터를 활성화할 수 없습니다.")

    def reply(data):
        turns = data["turns"]
        if (
            not isinstance(turns, list)
            or len(turns) not in (1, 3, 5)
            or not all(isinstance(t, str) and 0 < len(t) <= 2000 for t in turns)
        ):
            raise ValueError("잘못된 상담 이력")
        prompt = messages(dict(task="plan", turns=turns))
        if len(encode_prompt(tok, prompt)) + MAX_NEW > MAX_LENGTH:
            raise ValueError("입력 길이 초과")
        result = project(generate(model, tok, prompt, max_new_tokens=MAX_NEW))
        return dumps(result) if result else "", dict(
            adapter_sha256=checksum, active=model.active_adapters
        )

    serve_local(reply, run / "inference.jsonl", port=18762)


if __name__ == "__main__":
    main()
