"""Freeze held-out inputs with the installed furniture BGE retriever. Use backend Python."""

import hashlib
import json
import os
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
from app.consultation.llm import context_query
from app.domains.interior.consultation.retrieval import (
    index_fingerprint,
    open_retriever,
)

root = Path(__file__).resolve().parents[3] / "var/buildwise-interior/llama-sft"


def main():
    src = root / "heldout.jsonl"
    rows = []
    with open_retriever() as retriever:
        assert retriever.mode == "hybrid"
        for line in src.read_text("utf8").splitlines():
            row = json.loads(line)
            query = context_query(row["question"], row["history"])
            cards = retriever.search(row["question"], limit=3)
            if query != row["question"]:
                cards += retriever.search(query, limit=3)
            cards = list({card.key: card for card in cards}.values())[:6]
            documents = []
            for card in cards:
                for source in card.sources:
                    documents.append(
                        dict(
                            id=len(documents),
                            source=source["title"],
                            fact=card.text,
                            scope=source.get("role", card.title),
                        )
                    )
            rows.append(
                dict(
                    id=row["id"],
                    group=row["group"],
                    source=row["source"],
                    reference=row["answer"],
                    inputs=dict(
                        history=row["history"],
                        question=row["question"],
                        conditions={},
                        server={},
                        documents=documents,
                    ),
                )
            )
    out = root / "evaluation_inputs.jsonl"
    with out.open("w", encoding="utf8", newline="\n") as f:
        for r in rows:
            print(json.dumps(r, ensure_ascii=False), file=f)
    print(
        json.dumps(
            dict(
                count=len(rows),
                retrieval=index_fingerprint(),
                input_sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
            )
        )
    )


if __name__ == "__main__":
    main()
