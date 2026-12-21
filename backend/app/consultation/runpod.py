"""Optional transport for the two private inference workers on Runpod Serverless."""

import json
import re
from http.client import HTTPException, HTTPSConnection

from app.consultation import llm
from app.recorder.privacy import mask_tree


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
            "policy": {"executionTimeout": 180000, "ttl": 240000},
        },
        ensure_ascii=False,
    ).encode()
    if len(body) > 512_000:
        raise llm.ModelError("상담 내용을 줄여 다시 시도해 주세요.")
    # A timed-out submission can still be billed. Never resubmit or follow a redirect.
    conn = HTTPSConnection("api.runpod.ai", timeout=245)
    try:
        conn.request(
            "POST",
            f"/v2/{endpoint}/runsync?wait=235000",
            body,
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        raw = response.read(512_001)
        if len(raw) > 512_000:
            raise ValueError
        result = json.loads(raw)
        if result["status"] != "COMPLETED" or result.get("error"):
            raise ValueError
        output = result["output"]
        if output["target"] != target or not isinstance(output["body"], str):
            raise ValueError
        data = output["body"].encode()
        if not data or len(data) > limit:
            raise ValueError
        return data
    except OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError:
        raise llm.ModelError(
            "GPU 상담 모델이 응답하지 않았습니다. 잠시 후 다시 시도해 주세요."
        ) from None
    finally:
        conn.close()
