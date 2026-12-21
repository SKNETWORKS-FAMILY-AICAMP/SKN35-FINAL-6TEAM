"""Loopback-only consultation worker. Logs contain counters and weight hashes."""

import argparse
import hashlib
import json
from http.server import BaseHTTPRequestHandler, HTTPServer


def consultation_messages(data):
    from runtime import messages

    if data.get("task") == "recommendation_intent":
        context = {key: data[key] for key in ("question", "history", "wanted")}
        return [
            {
                "role": "system",
                "content": data["instruction"] + " 분류한 영문 레이블 하나만 출력한다.",
            },
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]
    context = {k: data[k] for k in ("conditions", "server", "documents") if data.get(k)}
    turns = messages(data["history"], data["question"], context)
    turns[0]["content"] += (
        " 금액·재고는 해당 판매점 조회, 배치 확정은 해당 방의 실측 검사로만 판단하세요."
        " 본문에는 출처나 자료 제목을 적지 마세요."
    )
    if data.get("draft"):
        turns[0]["content"] += " 핵심 답과 이유만 두 문장 정도로 줄이세요."
    if data.get("server", {}).get("quote_check"):
        turns[0]["content"] += (
            " 이번 조회의 상품과 원 단위 금액을 정확히 사용하세요. 잔액이 음수이면 그 절댓값만큼 "
            "예산을 초과합니다. 보유 가구와 구매 품목을 구별하고 요청한 항목을 모두 답하세요."
        )
        if data["server"].get("verify_quote"):
            turns[0]["content"] += (
                " 직전 답에서 사실 확인이 필요했습니다. 현재 서버 조회값과 고객 조건을 다시 대조하세요."
            )
        if data["server"]["quote_check"].get("requested", {}).get("reason") and data["server"].get(
            "catalog", {}
        ).get("desk_selection"):
            turns[0]["content"] += (
                " 추천 이유에는 선택된 상품의 실제 치수와 고객의 용도·방 조건을 연결하세요. "
                "선택 기준과 비교 후보가 뒷받침하는 장점만 말하세요. 잔액을 물으면 서버의 계산값을 그대로 쓰세요."
            )
    return turns


def answer(model, tokenizer, data):
    from runtime import generate

    return generate(model, tokenizer, consultation_messages(data))


def main():
    from peft import PeftModel
    from runtime import REV, ROOT, load_model, load_tokenizer

    p = argparse.ArgumentParser()
    p.add_argument("--run", default="epoch1")
    args = p.parse_args()
    run = ROOT / args.run
    config = json.loads((run / "run.json").read_text("utf8"))
    with (run / "adapter/adapter_model.safetensors").open("rb") as weights:
        digest = hashlib.file_digest(weights, "sha256").hexdigest()
    expected = json.loads((run / "complete.json").read_text("utf8"))["adapter_sha256"]
    if config["revision"] != REV or digest != expected:
        raise RuntimeError("기본 모델 리비전 또는 어댑터 체크섬이 학습 기록과 다릅니다.")
    tokenizer = load_tokenizer()
    model = PeftModel.from_pretrained(load_model(), run / "adapter", is_trainable=False).eval()
    if not model.active_adapters or model.get_model_status().merged_adapters:
        raise RuntimeError("저장한 LoRA 어댑터를 활성화할 수 없습니다.")

    def generate_reply(data):
        return answer(model, tokenizer, data), dict(
            adapter_sha256=digest, active=model.active_adapters
        )

    serve_local(generate_reply, run / "inference.jsonl")


def serve_local(generate_reply, trace, *, port=18761):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if (
                self.path != "/generate"
                or self.headers.get("Content-Type") != "application/json"
                or self.headers.get("Origin")
            ):
                self.send_error(403)
                return
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= 512_000:
                    raise ValueError("request size")
                data = json.loads(self.rfile.read(size))
                text, metadata = generate_reply(data)
                body = json.dumps(dict(text=text, citations=[]), ensure_ascii=False).encode()
                with trace.open("a", encoding="utf8") as stream:
                    print(
                        json.dumps(
                            dict(
                                **metadata,
                                response_bytes=len(body),
                            )
                        ),
                        file=stream,
                    )
            except (ValueError, KeyError, TypeError, RuntimeError):
                self.send_error(422)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Ready on 127.0.0.1:{port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
