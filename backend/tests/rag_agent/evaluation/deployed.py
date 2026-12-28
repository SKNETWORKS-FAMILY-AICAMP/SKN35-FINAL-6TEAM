"""Run independent one-turn consultations on the deployed service, never infer retrieval ranks from citations."""

import getpass
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Lock
from urllib.parse import quote

import httpx

URL = "https://skn35buildwise.duckdns.org"
LOCK = Lock()


def timed_post(client, path, record, step, **kwargs):
    record["step"] = step
    record.pop("http", None)
    start = time.perf_counter()
    try:
        response = client.post(path, **kwargs)
    finally:
        record["ms"] = round((time.perf_counter() - start) * 1000, 2)
    record["http"] = response.status_code
    response.raise_for_status()
    return response


def call(client, case, record=None):
    record = {} if record is None else record
    question = case["question"]
    if case["domain"] == "pc":
        response = timed_post(
            client,
            "/api/pc-consult/sessions",
            record,
            "상담 시작",
            headers={"X-Buildwise-Customer-Session": "required"},
        )
        session = quote(response.json()["session_id"], safe="")
        path = "/api/pc-consult/sessions/" + session + "/messages"
        body = {"text": question, "selected": {}}
    else:
        path = "/api/interior-consult/messages"
        body = {"question": question}
    response = timed_post(client, path, record, "질문 전송", json=body)
    ms = record["ms"]
    data = response.json()
    answer = data["text"]
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("empty answer")
    sources = [
        {k: s[k] for k in ("title", "chunk_key", "chunk_id", "source_id") if k in s}
        for s in data.get("sources", [])
        if isinstance(s, dict)
    ]
    return {
        "answer": answer,
        "sources": sources,
        "ms": ms,
        "http": response.status_code,
        "outcome": "답변 수신",
        "action": data.get("action"),
    }


def failure(error):
    if isinstance(error, httpx.HTTPStatusError):
        return "HTTP " + str(error.response.status_code)
    return type(error).__name__


def error_detail(response):
    """Keep only known public messages. Never save arbitrary error bodies."""
    try:
        data = response.json()
    except ValueError:
        return ""
    text = data.get("detail") if isinstance(data, dict) else None
    if not isinstance(text, str):
        return ""
    if re.fullmatch(
        r"OpenAI 요청이 실패했습니다\(HTTP [1-5][0-9]{2}\)\. 모델 접근 권한과 사용 한도를 확인해 주세요\.",
        text,
    ):
        return text
    if text.endswith("에 대한 판매점 근거가 없는 응답입니다. 다시 시도해 주세요."):
        return "판매점 근거가 없는 응답입니다."
    if text in (
        "검색 근거를 불러오지 못했습니다. 배포 자료와 로컬 모델을 확인해 주세요.",
        "생성 답변이나 인용 근거를 확인하지 못했습니다. 다시 질문해 주세요.",
        "상담 답변 형식을 확인할 수 없습니다.",
        "상담 모델의 답변을 확인할 수 없습니다. 다시 시도해 주세요.",
        "로컬 PC 모델의 연결, 버전 또는 생성 결과를 확인해 주세요.",
        "로컬 PC 의도 모델을 확인해 주세요.",
        "PC 의도 모델과 답변 모델 설정을 확인해 주세요.",
        "GPU 상담 모델이 응답하지 않았습니다. 잠시 후 다시 시도해 주세요.",
        "서버의 RunPod 연결 및 모델 설정을 확인해 주세요.",
        "상담 내용을 줄여 다시 시도해 주세요.",
        "OpenAI 응답이 너무 큽니다. 질문을 줄여 다시 시도해 주세요.",
        "OpenAI 응답을 받지 못했습니다. 연결을 확인하고 다시 시도해 주세요.",
        "상담 모델이 연결되어 있지 않습니다. 서버의 상담 모델 설정을 확인해 주세요.",
        "서버에 OPENAI_API_KEY를 설정해 주세요.",
        "부품 DB를 읽을 수 없습니다. 연결과 카탈로그 설정을 확인해 주세요.",
        "상담 정보가 너무 큽니다. 현재 선택과 설문 항목을 확인해 주세요.",
        "현재 상담이 가득 찼습니다. 잠시 후 다시 시도해 주세요.",
        "고객 계정을 확인할 수 없습니다. 다시 시도해 주세요.",
        "상담 기록을 시작할 수 없습니다. 다시 시도해 주세요.",
        "상담 기록을 저장할 수 없습니다. 다시 시도해 주세요.",
    ):
        return text
    return ""


def record_failure(error, request):
    info = dict(request, outcome=failure(error))
    if isinstance(error, httpx.HTTPStatusError):
        info["detail"] = (
            error_detail(error.response) or "서버 세부 사유 미확인 (미제공 또는 비공개)"
        )
    elif isinstance(error, httpx.TimeoutException):
        info["detail"] = "요청 제한 시간 초과"
    elif isinstance(error, httpx.HTTPError):
        info["detail"] = "HTTP 통신 오류"
    else:
        info["detail"] = "응답 형식 또는 필수 항목 확인 불가"
    return info


def collect(folder, cases, *, retry_messages=False):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "consultations.jsonl"
    history = {}
    if path.exists():
        for line in path.read_text(encoding="utf8").splitlines():
            r = json.loads(line)
            if r["source"] != URL or r["at"][:10] != datetime.now().date().isoformat():
                raise ValueError("다른 환경 또는 날짜의 기록은 합칠 수 없습니다.")
            history[r["id"]] = r
    user = os.environ.get("BUILDWISE_QA_USER") or input("QA ID: ").strip()
    password = os.environ.get("BUILDWISE_QA_PASSWORD") or getpass.getpass("QA password: ")
    if not user or not password:
        raise ValueError("테스트 계정 필요")

    def run(domain):
        selected = [
            c
            for c in cases
            if c["domain"] == domain
            and not (
                (old := history.get(c["id"]))
                and old["question"] == c["question"]
                and old.get("answer")
            )
        ]
        if not selected:
            return
        with httpx.Client(
            base_url=URL, timeout=90, headers={"Origin": URL, "X-Buildwise-Customer-Request": "1"}
        ) as client:
            try:
                auth = client.post(
                    "/api/customers/" + domain + "/session",
                    json={"login_id": user, "password": password},
                )
                auth.raise_for_status()
            except httpx.HTTPError as e:
                print(domain, "인증 불가", failure(e), flush=True)
                return
            consecutive = 0
            for n, c in enumerate(selected):
                if n:
                    time.sleep(90 if domain == "pc" else 5)
                row = {
                    "id": c["id"],
                    "question": c["question"],
                    "domain": domain,
                    "source": URL,
                    "at": datetime.now().isoformat(timespec="seconds"),
                }
                request = {}
                try:
                    row.update(call(client, c, request))
                    consecutive = 0
                except (httpx.HTTPError, KeyError, ValueError, TypeError) as e:
                    row.update(record_failure(e, request))
                    # Only a scoped retry can continue after question-specific 503s.
                    if retry_messages and row.get("step") == "질문 전송" and row.get("http") == 503:
                        consecutive = 0
                    else:
                        consecutive += 1
                with LOCK:
                    with path.open("a", encoding="utf8") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    history[c["id"]] = row
                    print(c["id"], row["outcome"], row.get("ms"), row.get("detail", ""), flush=True)
                if (
                    row.get("detail", "").startswith("현재 상담이 가득")
                    or consecutive >= 5
                    or row["outcome"] in {"HTTP 401", "HTTP 403", "HTTP 429"}
                ):
                    break

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, ["pc", "interior"]))
    return history


def read_saved(folder, cases):
    history = {}
    expected = {c["id"]: c["question"] for c in cases}
    for line in (folder / "consultations.jsonl").read_text(encoding="utf8").splitlines():
        r = json.loads(line)
        if r["id"] not in expected:
            continue
        if r["source"] != URL or expected[r["id"]] != r["question"]:
            raise ValueError("질문 또는 배포 주소가 다릅니다.")
        history[r["id"]] = r
    return history


def save_deployed(folder, cases, history):
    """HTTP/응답 수신만 판정한다. 모델 정확도나 비공개 검색 순위로 해석하지 않는다."""
    import csv
    from math import ceil
    from statistics import mean

    from tests.rag_agent.evaluation.report import write_report

    rows = []
    summary = {}
    for c in cases:
        a = history.get(c["id"], {})
        answer = a.get("answer", "")
        received = bool(answer.strip())
        rows.append(
            c
            | a
            | {
                "status": "Pass" if received else "Blocked" if a else "N/T",
                "mode": "deployed",
                "ms": a.get("ms"),
                "reason": " · ".join(
                    filter(None, [a.get("outcome", "미실행"), a.get("step"), a.get("detail")])
                ),
                "type": "response",
                "rank": None,
                "top5": [],
            }
        )
    for domain in ("pc", "interior"):
        group = [r for r in rows if r["domain"] == domain]
        if not group:
            continue
        times = sorted(r["ms"] for r in group if r["status"] == "Pass" and r["ms"] is not None)
        failed = sorted(r["ms"] for r in group if r["status"] == "Blocked" and r["ms"] is not None)
        summary[domain + "/response"] = {
            "blocked_timed": len(failed),
            "blocked_avg_ms": round(mean(failed), 2) if failed else None,
            "blocked_p95_ms": failed[ceil(len(failed) * 0.95) - 1] if failed else None,
            "total": len(group),
            **{s: sum(r["status"] == s for r in group) for s in ("Pass", "Fail", "Blocked", "N/T")},
            "avg_ms": round(mean(times), 2) if times else None,
            "p95_ms": times[ceil(len(times) * 0.95) - 1] if times else None,
        }
    out = folder / ("report-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    write_report(out, rows, summary)
    with (out / "answers.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "ID",
                "질문",
                "기대 내용",
                "배포 답변",
                "노출 출처",
                "응답 수신",
                "시간(ms)",
                "실행 시각",
            ]
        )
        for r in rows:
            values = [
                r["id"],
                r["question"],
                r["expected_answer"],
                r.get("answer", ""),
                " / ".join(s.get("title", "") for s in r.get("sources", [])),
                r["reason"],
                r["ms"],
                r.get("at", ""),
            ]
            writer.writerow(
                [
                    "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for v in values
                ]
            )
    from tests.rag_agent.evaluation.dashboard import render

    render(out, rows, summary)
    print(out, summary)
    return int(any(r["status"] != "Pass" for r in rows))
