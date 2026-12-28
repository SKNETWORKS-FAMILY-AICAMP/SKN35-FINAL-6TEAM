"""Optional transport for the two private inference workers on Runpod Serverless."""

import json
import logging
import re
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from time import monotonic, sleep

from app.consultation import llm
from app.recorder.privacy import mask_tree

# EC2의 300초 제한 안에 같은 상담 턴의 후속 호출 시간도 남긴다.
WAIT_MS = 260_000
EXECUTION_MS = 180_000
MARGIN_MS = 10_000
PENDING = ("IN_QUEUE", "IN_PROGRESS")
KNOWN_STATUSES = (*PENDING, "COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT")
LOG = logging.getLogger(__name__)


def infer(target, payload, *, limit):
    settings = llm.settings()
    endpoint = settings.get("BUILDWISE_RUNPOD_ENDPOINT_ID") or ""
    key = settings.get("BUILDWISE_RUNPOD_INFERENCE_KEY") or ""
    if not endpoint and not key:
        return None
    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", endpoint)
        or not key.isascii()
        or not key.isprintable()
        or not key
        or " " in key
        or settings.get("BUILDWISE_PC_PROVIDER") != "local-qlora"
        or settings.get("BUILDWISE_PC_EXPECTED_RUN") != "v5/pc-v5"
        or settings.get("BUILDWISE_INTERIOR_GENERATOR") != "local-base"
        or settings.get("BUILDWISE_INTERIOR_MODEL") != "Qwen3.5-9B"
    ):
        raise llm.ModelError("서버의 RunPod 연결 및 모델 설정을 확인해 주세요.")

    body = json.dumps(
        {
            "input": {"target": target, "payload": mask_tree(payload)},
            # TTL은 제출 시점부터 흐른다. 대기 끝에 시작해도 실행과 결과 전송을 보장할 여유를 둔다.
            "policy": {
                "executionTimeout": EXECUTION_MS,
                "ttl": WAIT_MS + EXECUTION_MS + MARGIN_MS,
            },
        },
        ensure_ascii=False,
    ).encode()
    if len(body) > 512_000:
        raise llm.ModelError("상담 내용을 줄여 다시 시도해 주세요.")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    started = monotonic()
    deadline = started + WAIT_MS / 1000
    job_id = None
    status = None
    http_status = None
    phase = "connect"
    failures = 0
    try:
        while True:
            if job_id or failures:
                sleep(min(1, max(0, deadline - monotonic())))
                if monotonic() >= deadline:
                    raise TimeoutError
            http_status = None
            phase = "poll" if job_id else "connect"
            timeout = MARGIN_MS / 1000 if job_id or failures else (WAIT_MS + MARGIN_MS) / 1000
            try:
                with closing(HTTPSConnection("api.runpod.ai", timeout=timeout)) as conn:
                    if job_id:
                        conn.request("GET", f"/v2/{endpoint}/status/{job_id}", None, headers)
                    else:
                        # 전송 전 연결 실패만 재시도한다. POST 이후에는 과금 여부가 불확실하다.
                        conn.connect()
                        phase = "submit"
                        if monotonic() >= deadline:
                            raise TimeoutError
                        conn.request("POST", f"/v2/{endpoint}/run", body, headers)
                    response = conn.getresponse()
                    http_status = response.status
                    if job_id and http_status in (408, 429, 500, 502, 503, 504):
                        raise HTTPException
                    if http_status not in (200, 202):
                        raise ValueError
                    raw = response.read(512_001)
            except OSError, HTTPException:
                if phase == "submit" or failures >= 3:
                    raise
                failures += 1
                continue
            failures = 0
            if len(raw) > 512_000:
                raise ValueError
            result = json.loads(raw)
            if job_id and result["id"] != job_id:
                raise ValueError
            status = result["status"]
            if result.get("error"):
                raise ValueError
            if status == "COMPLETED" and http_status == 200:
                break
            if status not in PENDING:
                raise ValueError
            job_id = result["id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
                raise ValueError

        phase = "output"
        output = result["output"]
        if output["target"] != target or not isinstance(output["body"], str):
            raise ValueError
        data = output["body"].encode()
        if not data or len(data) > limit:
            raise ValueError
        return data
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
        # 응답 본문과 예외 문자열에는 고객 입력이나 인증 정보가 들어갈 수 있다.
        LOG.warning(
            "RunPod target=%s phase=%s http=%s status=%s error=%s elapsed_ms=%d",
            target,
            phase,
            http_status,
            status if status in KNOWN_STATUSES else "-",
            type(exc).__name__,
            (monotonic() - started) * 1000,
        )
        raise llm.ModelError(
            "GPU 상담 모델이 응답하지 않았습니다. 잠시 후 다시 시도해 주세요."
        ) from None
