"""고정 240문항만 처리하는 일반 Responses API 실행기. 완료 단계는 재사용한다."""

import argparse
import asyncio
import hashlib
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "var/buildwise-consult-eval"
MODEL = "gpt-6.2-sol"
RUN = OUT / "pilot-240"
STAGES = ("plan", "answer")


def pilot():
    data = (OUT / "pilot.jsonl").read_bytes()
    if (
        hashlib.sha256(data).hexdigest()
        != "b61ce57fa7e6f0edf4fbd864afaad63fc35478e5a34376abe642340c3bf292df"
    ):
        raise ValueError("사전 시험 변경")
    rows = [json.loads(x) for x in data.splitlines()]
    if len(rows) != 240 or len({r["id"] for r in rows}) != 240:
        raise ValueError("문항 수")
    return rows


def extract(doc, model=MODEL):
    if doc["model"] != model and not doc["model"].startswith(model + "-"):
        raise ValueError("모델 불일치")
    texts = [
        c["text"]
        for m in doc["output"]
        if m["type"] == "message"
        for c in m["content"]
        if c["type"] == "output_text"
    ]
    return {
        "model": doc["model"],
        "state": doc["status"],
        "usage": doc["usage"],
        "text": "".join(texts).strip() if doc["status"] == "completed" else "",
        "tier": doc.get("service_tier", "default"),
    }


async def run(limit):
    questions = pilot()[:limit]
    RUN.mkdir(exist_ok=True, mode=0o700)
    log = RUN / "sol_calls.jsonl"
    known = {}
    if log.exists():
        for line in log.read_bytes().splitlines():
            r = json.loads(line)
            k = (r["id"], r["stage"])
            if k in known:
                raise ValueError("기록 중복")
            known[k] = r
    token = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")[
        "OPENAI_API_KEY"
    ]
    sem = asyncio.Semaphore(6)
    stop = asyncio.Event()
    started = time.monotonic()
    async with httpx.AsyncClient(
        headers={"Authorization": "Bearer " + token}, timeout=90, trust_env=False
    ) as client:

        async def pair(q):
            async with sem:
                for stage in STAGES:
                    if stop.is_set():
                        return
                    if (q["id"], stage) in known:
                        continue
                    body = {
                        "model": MODEL,
                        "input": q[stage],
                        "max_output_tokens": 1024,
                        "store": False,
                        "reasoning": {"effort": "low"},
                        "service_tier": "default",
                    }
                    for retry in range(6):
                        before = time.monotonic()
                        try:
                            response = await client.post(
                                "https://api.openai.com/v1/responses", json=body
                            )
                        except httpx.HTTPError as e:
                            stop.set()
                            print(
                                "연결 오류",
                                type(e).__name__,
                                q["id"],
                                stage,
                                flush=True,
                            )
                            return
                        elapsed = time.monotonic() - before
                        if response.status_code == 200:
                            result = extract(response.json())
                            result.update(
                                id=q["id"], stage=stage, seconds=round(elapsed, 5)
                            )
                            with log.open("a", encoding="utf8") as fp:
                                print(json.dumps(result, ensure_ascii=False), file=fp)
                            known[q["id"], stage] = result
                            if len(known) % 40 == 0 or limit == 1:
                                print(
                                    len(known),
                                    result["model"],
                                    result["state"],
                                    result["usage"],
                                    round(time.monotonic() - started, 2),
                                    flush=True,
                                )
                            break
                        try:
                            err = response.json()["error"]
                        except (KeyError, ValueError):
                            err = {}
                        code = err.get("code")
                        if (
                            response.status_code == 429
                            and code == "rate_limit_exceeded"
                            and retry < 5
                        ):
                            await asyncio.sleep(min(60, 2 ** (retry + 2)))
                            if stop.is_set():
                                return
                            continue
                        stop.set()
                        print(
                            "요청 거절",
                            response.status_code,
                            code,
                            err.get("param"),
                            flush=True,
                        )
                        return

        await asyncio.gather(*(pair(q) for q in questions))
    if stop.is_set():
        raise RuntimeError("일부 미완료. 기록 확인 필요")
    if limit == 240:
        with (RUN / "sol.jsonl").open("x", encoding="utf8") as f:
            for q in questions:
                row = {"id": q["id"], "input_hash": q["input_hash"]}
                for stage in STAGES:
                    row[stage] = known[q["id"], stage]["text"]
                print(json.dumps(row, ensure_ascii=False), file=f)


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("--limit", type=int, choices=(1, 240), required=True)
    asyncio.run(run(cli.parse_args().limit))
