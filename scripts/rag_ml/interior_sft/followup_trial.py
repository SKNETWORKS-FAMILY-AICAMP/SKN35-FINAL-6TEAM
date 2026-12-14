"""Run independent multi-turn clients against a disposable storefront and a fixed CUDA worker."""

import argparse
import hashlib
import json
import os
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from api_trial import WORK, stop, storefront, wait_port


def run(variant, cases, dest, *, diagnose=False):
    dest.mkdir(parents=True, exist_ok=True)
    trace = dest / (variant + "-calls.jsonl")
    out = dest / (variant + "-sessions.jsonl")
    done = (
        {json.loads(v)["id"] for v in out.read_text("utf8").splitlines()} if out.exists() else set()
    )
    pending = [c for c in cases if c["id"] not in done]
    if not pending:
        return
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 18761)) == 0:
            raise RuntimeError("Another local generator is listening")
    script = Path(__file__).with_name("followup_worker.py")
    env = {
        **os.environ,
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "WANDB_MODE": "disabled",
        "LANGCHAIN_TRACING_V2": "false",
        "LANGSMITH_TRACING": "false",
        "OPENAI_API_KEY": "",
    }
    with ExitStack() as stack:
        worker = subprocess.Popen(
            [
                str(WORK / ".venv/Scripts/python.exe"),
                "-B",
                "-X",
                "utf8",
                "-u",
                str(script),
                variant,
                str(trace.relative_to(WORK)),
                *(["--diagnose"] if diagnose else []),
            ],
            env=env,
        )
        stack.callback(stop, worker)
        client, conn = stack.enter_context(storefront())
        wait_port(18761, worker, 120)
        for case in pending:
            session = str(uuid4())
            with conn.cursor() as cur:
                # This connection is created inside storefront's new temporary MySQL instance.
                cur.execute(
                    "DELETE FROM buildwise_interior.catalog_items WHERE company_id=%s",
                    (2026113001,),
                )
                for i, item in enumerate(case["stock"]):
                    role, name, price, w, d = item
                    specs = dict(product_type=role, width_mm=w, depth_mm=d, height_mm=750)
                    cur.execute(
                        "INSERT INTO buildwise_interior.catalog_items (company_id,sku,category,name,color,price,stock,specs) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (
                            2026113001,
                            f"SYN-{case['id']}-{i}",
                            role,
                            name,
                            "흰색",
                            price,
                            3,
                            json.dumps(specs),
                        ),
                    )
                conn.commit()
            records = []
            for turn in case["turns"]:
                q = turn["question"]
                offset = trace.stat().st_size if trace.exists() else 0
                res = client.post(
                    "/api/interior-consult/messages",
                    json=dict(question=q, session_id=session, turn_id=str(uuid4())),
                )
                res.raise_for_status()
                with trace.open("rb") as f:
                    f.seek(offset)
                    calls = [json.loads(line) for line in f]
                assert calls and all(c["variant"] == variant for c in calls)
                if variant != "base":
                    expected = json.loads((WORK / variant / "complete.json").read_text("utf8"))[
                        "adapter_sha256"
                    ]
                    assert all(c["adapter_sha256"] == expected and c["active"] for c in calls)
                obj = res.json()
                records.append(
                    dict(
                        question=q,
                        answer=obj["text"],
                        kind=obj["kind"],
                        sources=obj["sources"],
                        http_status=res.status_code,
                        calls=len(calls),
                    )
                )
            history = client.get(f"/api/interior-consult/sessions/{session}/messages")
            history.raise_for_status()
            assert len(history.json()["messages"]) == 2 * len(records)
            with out.open("a", encoding="utf8") as f:
                print(
                    json.dumps(
                        dict(id=case["id"], synthetic=True, turns=records), ensure_ascii=False
                    ),
                    file=f,
                )
            print(variant, case["id"], len(records), "turns", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("variant", choices=("base", "epoch1", "intent-v2", "followup-v3"))
    p.add_argument("--diagnose", action="store_true")
    p.add_argument("--eval-dir", help="Local results directory name under the model workspace")
    args = p.parse_args()
    if args.diagnose:
        old = json.loads((WORK / "intent-v2/가상_책상추천_상담.json").read_text("utf8"))
        assert old["is_synthetic"]
        cases = [
            dict(
                id="historical-desk",
                stock=[
                    ["desk", r["name"], r["price"], r["width_mm"], r["depth_mm"]]
                    for r in old["catalog"]
                ],
                turns=old["turns"],
            )
        ]
        dest = WORK / "followup-data-v3/diagnosis"
    else:
        dest = WORK / "followup-v3-eval"
        data_dir = WORK / "followup-data-v3"
        blob = (data_dir / "external_holdout.json").read_bytes()
        expected = json.loads((data_dir / "selection.json").read_text("utf8"))["files"][
            "external_holdout.json"
        ]
        assert hashlib.sha256(blob).hexdigest() == expected
        fixture = json.loads(blob)
        assert fixture["synthetic"] and len(fixture["cases"]) == 30
        cases = fixture["cases"]
    if args.eval_dir:
        if Path(args.eval_dir).name != args.eval_dir or args.eval_dir in (".", ".."):
            p.error("--eval-dir takes a directory name")
        dest = WORK / args.eval_dir
    run(args.variant, cases, dest, diagnose=args.diagnose)


if __name__ == "__main__":
    main()
