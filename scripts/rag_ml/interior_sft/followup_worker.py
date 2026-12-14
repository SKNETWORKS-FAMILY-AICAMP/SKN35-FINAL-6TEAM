"""Evaluation worker. Runs the ordinary answer generator with one fixed set of weights."""

import argparse
import hashlib
import json

from intent_compare import verify_adapter
from peft import PeftModel
from runtime import REV, ROOT, load_model, load_tokenizer
from serve import answer, serve_local


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("variant", choices=("base", "epoch1", "intent-v2", "followup-v3"))
    parser.add_argument("trace")
    parser.add_argument("--diagnose", action="store_true")
    args = parser.parse_args()
    base = load_model().eval()
    tok = load_tokenizer()
    model = base
    meta = dict(revision=REV, active=[])
    if args.variant != "base":
        run = ROOT / args.variant
        verify_adapter(run)
        meta["adapter_sha256"] = json.loads((run / "complete.json").read_text("utf8"))[
            "adapter_sha256"
        ]
        model = PeftModel.from_pretrained(base, run / "adapter").eval()
        assert model.active_adapters and model.get_model_status().enabled is True
        meta["active"] = model.active_adapters
    diagnostic = ROOT / "intent-v2/가상_책상추천_상담.json"
    allowed = set()
    if args.diagnose:
        known = json.loads(diagnostic.read_text("utf8"))
        assert known["is_synthetic"]
        allowed = {r["question"] for r in known["turns"]}

    def reply(x):
        facts = x.get("server", {})
        audit = dict(
            meta,
            variant=args.variant,
            history_turns=len(x.get("history", [])),
            catalog_items=len(facts.get("catalog", {}).get("items", {})),
            has_balance=facts.get("catalog", {}).get("remaining_krw") is not None,
        )
        if args.diagnose:
            if x["question"] not in allowed or any(
                m["content"] not in allowed for m in x["history"] if m["role"] == "user"
            ):
                raise ValueError("Only the known synthetic diagnosis session is permitted")
            audit["catalog"] = x.get("server", {}).get("catalog", {})
            audit["conditions"] = x.get("conditions", {})
            audit["prior_user_mentioned_own_chair"] = any(
                "의자는 이미 있어요" in m["content"] for m in x["history"] if m["role"] == "user"
            )
            audit["input_digest"] = hashlib.sha256(
                json.dumps(x, ensure_ascii=False, sort_keys=True).encode()
            ).hexdigest()
        return answer(model, tok, x), audit

    serve_local(reply, ROOT / args.trace)


if __name__ == "__main__":
    main()
