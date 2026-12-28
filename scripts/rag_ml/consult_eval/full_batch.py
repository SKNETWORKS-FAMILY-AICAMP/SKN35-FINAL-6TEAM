"""공식 Batch API에 검증된 파일만 예약하고 ID로 결과를 복구한다."""

import argparse
import fcntl
import json
import os
import time

import httpx
from dotenv import dotenv_values
from full_inputs import FULL, SHARD, encode, read, verified
from pilot_sol import ROOT, extract

SERVICE = "https://api.openai.com/v1/"
TAG = (
    "bw48-"
    + json.loads((FULL / "inputs.json").read_bytes())["sha"]["requests.jsonl.gz"][:12]
    if (FULL / "inputs.json").exists()
    else ""
)
DB = FULL / "batch.json"
LIVE = ("validating", "in_progress", "finalizing", "cancelling")


def save(job):
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, indent=2))
    tmp.replace(DB)


def call(c, verb, url, **kw):
    res = c.request(verb, url, **kw)
    if not res.is_success:
        try:
            e = res.json()["error"]
            print(
                res.status_code,
                e.get("code"),
                e.get("param"),
                str(e.get("message", ""))[:160]
                if res.status_code in (400, 429)
                else "",
                flush=True,
            )
        except (ValueError, KeyError):
            print(res.status_code, flush=True)
        raise RuntimeError("Batch 응답 확인")
    return res


def status(job, doc):
    if doc["input_file_id"] != job["file"] or doc["endpoint"] != "/v1/responses":
        raise ValueError("파일 확인")
    job.update(
        id=doc["id"],
        status=doc["status"],
        counts=doc.get("request_counts"),
        out=doc.get("output_file_id"),
        err=doc.get("error_file_id"),
    )
    errors = (doc.get("errors") or {}).get("data") or []
    if errors:
        job["error_codes"] = [x["code"] for x in errors[:3]]
        print(
            "수락 오류",
            job["error_codes"],
            str(errors[0].get("message", ""))[:230],
            flush=True,
        )


def submit(c, jobs, i):
    k = str(i)
    job = jobs.setdefault(k, {})
    path = verified(f"sol-input-{i:02d}.jsonl")
    if "id" in job or job.get("pending"):
        raise ValueError("중복 방지")
    if "file" not in job:
        with path.open("rb") as fp:
            info = call(
                c,
                "POST",
                "files",
                data={"purpose": "batch"},
                files={"file": (path.name, fp, "application/jsonl")},
            ).json()
        job.update(file=info["id"])
        save(jobs)
    job["pending"] = True
    save(jobs)
    doc = call(
        c,
        "POST",
        "batches",
        json={
            "completion_window": "24h",
            "input_file_id": job["file"],
            "endpoint": "/v1/responses",
            "metadata": {"exam": TAG, "part": k},
        },
    ).json()
    status(job, doc)
    job.pop("pending", None)
    save(jobs)
    print("등록", i, job["status"], flush=True)


def collect(c, i, job):
    path = FULL / f"sol-responses-{int(i):02d}.jsonl"
    if path.exists():
        return
    if job.get("err") or not job["out"] or job["counts"]["failed"]:
        raise ValueError("부분 오류 확인 필요")
    raw = call(c, "GET", "files/" + job["out"] + "/content").content
    want = {x["custom_id"] for x in read(verified(f"sol-input-{int(i):02d}.jsonl"))}
    lines = []
    for line in raw.splitlines():
        row = json.loads(line)
        want.remove(row["custom_id"])
        if row.get("error") or row["response"]["status_code"] != 200:
            raise ValueError("응답 오류")
        doc = extract(row["response"]["body"])
        lines.append(encode({"custom_id": row["custom_id"], **doc}))
    if want or len(lines) != SHARD * 2:
        raise ValueError("ID 누락")
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(b"".join(lines))
    tmp.replace(path)


def process(c, limit):
    jobs = json.loads(DB.read_bytes()) if DB.exists() else {}
    for i, j in jobs.items():
        if j.get("pending"):
            docs = call(c, "GET", "batches?limit=100").json()["data"]
            (doc,) = [
                d
                for d in docs
                if d["input_file_id"] == j["file"]
                and (d.get("metadata") or {}).get("exam") == TAG
            ]
            status(j, doc)
            j.pop("pending")
        if j.get("status") in LIVE:
            status(j, call(c, "GET", "batches/" + j["id"]).json())
        save(jobs)
        if j.get("status") == "completed":
            collect(c, i, j)
    failed = [
        (i, j.get("error_codes"))
        for i, j in jobs.items()
        if j.get("status") in ("failed", "cancelled", "expired")
    ]
    print(
        "Batch",
        len(jobs),
        "완료 요청",
        sum((j.get("counts") or {}).get("completed", 0) for j in jobs.values()),
        "실패",
        failed,
        flush=True,
    )
    if failed:
        return False
    for i in range(limit):
        if not jobs.get(str(i), {}).get("id"):
            submit(c, jobs, i)
    return len(jobs) == 24 and all(
        j.get("status") == "completed" for j in jobs.values()
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--submit", type=int, choices=[0, 1, 2, 4, 8, 12, 24], default=0)
    cli.add_argument("--watch", action="store_true")
    opt = cli.parse_args()
    os.umask(0o077)
    token = dotenv_values(ROOT / ".env", interpolate=False, encoding="utf-8-sig")[
        "OPENAI_API_KEY"
    ]
    with (
        (FULL / "inputs.json").open("r") as lock,
        httpx.Client(
            base_url=SERVICE,
            headers={"Authorization": "Bearer " + token},
            timeout=150,
            trust_env=False,
        ) as client,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for _ in range(360):
            if process(client, opt.submit) or not opt.watch:
                break
            time.sleep(240)
