"""판매점 DB와 실제 상담 모델로 신규 조립 추천부터 임시 견적까지 점검한다."""

import argparse
import json
import os
from collections import Counter
from time import monotonic
from unittest.mock import patch
from urllib.parse import urlsplit

from app.domains.hardware.pc_consultation import (
    advisor,
    designer,
    flow,
    intent,
    parts_db,
)
from app.domains.hardware.pc_consultation.catalog import CATEGORY_ORDER
from app.main import create_app
from fastapi.testclient import TestClient

ROOT = "/api/pc-consult/sessions"
# 설문의 용도, 해상도와 작업 규모를 바꾼다. 지정 부품, 브랜드, GPU 한도는 없다.
DEFAULT_CASES = {
    "fhd": (150, ["gaming"], "fhd", "60", "basic"),
    "office": (120, ["other"], "fhd", "60", "basic"),
    "photo": (180, ["image"], "qhd", "60", "basic"),
    "qhd": (250, ["gaming"], "qhd", "144", "basic"),
    "video": (280, ["video"], "4k", "60", "large"),
    "mixed": (350, ["gaming", "video"], "qhd", "144", "large"),
}
CASES = {**DEFAULT_CASES, "low": (75, ["other"], "fhd", "60", "basic")}
DETAILS = {
    "fhd": "스파이더맨 2를 FHD 중간 옵션에서 평균 60프레임으로 하고 싶습니다.",
    "photo": "포토샵으로 사진 보정과 레이어 편집을 합니다. QHD는 작업 화면이고 게임은 하지 않습니다.",
    "qhd": "오버워치 2를 QHD에서 144프레임 목표로 즐기고 싶습니다.",
    "video": "4K 영상 컷 편집과 인코딩이 주 용도입니다. 게임은 하지 않고 4K는 영상 해상도입니다.",
    "mixed": "오버워치 2 QHD 144프레임과 영상 편집을 겸합니다. 인코딩과 멀티태스킹도 중요합니다.",
}


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


class Stopped(Exception):
    pass


def post(client, path, **body):
    response = client.post(path, json=body)
    if not response.is_success:
        detail = response.json().get("detail")
        raise Stopped(
            f"HTTP {response.status_code} · "
            + (detail if isinstance(detail, str) else "요청 실패")
        )
    return response.json()


def require_pass(validation, *, partial=False):
    # 선택 중에는 뒤에 고를 부품이 필요한 검사만 미정으로 남을 수 있다.
    checks = validation["checks"]
    allowed = {"PASS", "PENDING"} if partial else {"PASS"}
    issues = [
        f"{c['code']}={c['status']}" for c in checks if c["status"] not in allowed
    ]
    if (
        validation["basis"] != "api"
        or not checks
        or validation["status"] != "PASS"
        or issues
    ):
        detail = ", ".join(issues) or validation["status"]
        raise Stopped(f"검증 통과 근거 부족 · {detail}")


def evaluate(client, name, result, note, manual):
    amount, purposes, resolution, fps, scale = CASES[name]
    total = amount * 10000
    survey = {
        "mode": "new",
        "budget": total,
        "purposes": purposes,
        "resolution": resolution,
        "frameRate": fps,
        "workScale": scale,
        "problems": [],
        "problemNote": note,
        "owned": {},
    }
    delegation = None
    if result.get("dialogue"):
        if not note:
            goal = flow.purpose(survey)
            target = f" 목표는 {fps}fps입니다." if "gaming" in purposes else ""
            work = " 큰 작업이 많습니다." if scale == "large" else ""
            survey["problemNote"] = (
                f"{goal}용으로 새 PC를 맞춰 주세요. 본체 예산은 {amount}만 원이고 "
                f"화면은 {resolution.upper()}입니다.{target}{work}"
            )
        delegation = "남은 부품 전부 추천대로 선택해 주세요."
    evaluate_survey(client, result, survey, manual=manual, delegation=delegation)


def evaluate_survey(client, result, survey, *, manual=None, delegation=None):
    name, total = result["case"], survey["budget"]
    result.update(stage="session", budget=total)
    path = ROOT + "/" + post(client, ROOT)["session_id"]
    result["stage"] = "plan"
    plan = post(client, path + "/plan", survey=survey)
    steps = plan["steps"]
    shares = plan["allocations"]
    if tuple(steps) != CATEGORY_ORDER or sum(shares.values()) != total:
        raise Stopped("설계 분류 또는 예산 합계 불일치")
    result["allocations"] = shares
    emit(case=name, stage="plan", allocations=shares)
    selected = {}
    lines = result["lines"]
    if manual:
        # 추천이 막혔을 때 별도로 고른 실상품의 견적 API를 대조한다.
        result["stage"] = "manual"
        snapshot = parts_db.load_catalog(parts_db.SHOP_COMPANY_ID, part_ids=manual)
        by_id = {row["id"]: row for row in snapshot.parts}
        for role, pid in zip(steps, manual, strict=True):
            row = by_id.get(pid)
            if not row or row["category"] != role:
                raise Stopped("대조군의 판매점 상품 번호 또는 분류가 달라졌습니다.")
            selected[role] = pid
            lines.append(
                {
                    "role": role,
                    "id": pid,
                    "key": row["source_key"],
                    "name": row["name"],
                    "price": row["price"],
                    "price_status": row["price_status"],
                }
            )
        if sum(p["price"] for p in lines) > total:
            raise Stopped("대조군 총예산 초과")
        check = post(client, path + "/validations", survey=survey, selected=selected)
        result["blockers"] = [
            (c["code"], c["message"]) for c in check["checks"] if c["status"] != "PASS"
        ]
        require_pass(check)
        return check_quote(client, path, survey, selected, None, result)
    cooling = None
    for i, role in enumerate(steps):
        result["stage"] = role
        # 프런트 categoryBudget과 같이 절약액을 이월하고 나머지 미선택 부품 예산은 남긴다.
        limit = (
            total
            - sum(p["price"] for p in lines)
            - sum(shares[k] for k in steps[i + 1 :])
        )
        rows = post(
            client,
            path + "/candidates",
            survey=survey,
            selected=selected,
            cooling=cooling,
            category=role,
            budget=limit,
        )
        if i == 0 and delegation:
            reply = post(client, path + "/messages", survey=survey, text=delegation)
            result["action"] = reply.get("action")
            if result["action"] != "apply_recommended_build":
                raise Stopped("추천 구성 자동 선택 위임을 인식하지 못했습니다.")
        choices = [r for r in rows["passed"] if r["recommended"]]
        pick = next(
            (
                r
                for r in choices
                if r["part"]["specs"].get("cooling_type") != "case_fan"
            ),
            None,
        )
        if not pick:
            result.update(
                limit=limit, passed=len(rows["passed"]), rejected=rows["rejectedCount"]
            )
            raise Stopped(" / ".join(rows["criteria"][:3]) or "근거가 있는 추천 없음")
        checks = pick["validation"]
        require_pass(checks, partial=True)
        rank = next(
            (
                c
                for c in checks["checks"]
                if c["code"] == "DESIGN_RANK" and c["status"] == "PASS" and c["sources"]
            ),
            None,
        )
        references = [
            {"title": s["title"], "url": s["url"]}
            for s in (rank or {}).get("sources", [])
            if s["title"].strip()
            and (url := urlsplit(s["url"])).scheme == "https"
            and url.hostname
            and not url.username
            and not url.password
        ]
        if rows["basis"] != "api" or not references or not pick["reason"].strip():
            raise Stopped("자동 선택용 검증 또는 추천 출처 없음")
        parts = [pick["part"]]
        if role == "cooler":
            fan = next(
                (
                    r
                    for r in choices
                    if r["part"]["specs"].get("cooling_type") == "case_fan"
                ),
                None,
            )
            if fan:
                require_pass(fan["validation"], partial=True)
                parts.append(fan["part"])
            cooling = {
                "mode": pick["cooling_mode"],
                "fans": [{"part_id": fan["part"]["part_id"], "quantity": 1}]
                if fan
                else [],
            }
        if (
            any(p["current_price"] is None for p in parts)
            or sum(p["current_price"] for p in parts) > limit
        ):
            raise Stopped("추천가 미확인 또는 부품 예산 초과")
        selected[role] = parts[0]["part_id"]
        for p in parts:
            lines.append(
                {
                    "role": role,
                    "id": p["part_id"],
                    "key": p["source_key"],
                    "name": p["name"],
                    "price": p["current_price"],
                    "price_status": p["price_status"],
                }
            )
        emit(
            case=name,
            stage=role,
            limit=limit,
            picked=[p["name"] for p in parts],
            reason=pick["reason"],
            sources=len(references),
            references=references,
        )

    check_quote(client, path, survey, selected, cooling, result)


def check_quote(client, path, survey, selected, cooling, result):
    lines = result["lines"]
    result["stage"] = "quote"
    quote = post(
        client,
        path + "/quotes",
        survey=survey,
        selected=selected,
        cooling=cooling,
        version=1,
    )
    validation = quote["validation"]
    result.update(
        amount=quote["total_amount"],
        status=validation["status"],
        workflow=validation["workflow_status"],
        conditions=[c["code"] for c in validation["checks"] if c["status"] != "PASS"],
    )
    expected = sorted((p["role"], p["id"], p["key"], 1, p["price"]) for p in lines)
    actual = sorted(
        (p["category"], p["part_id"], p["source_key"], p["quantity"], p["unit_price"])
        for p in quote["items"]
    )
    if (
        quote["status"] != "DRAFT"
        or quote["currency"] != "KRW"
        or expected != actual
        or not sum(p["price"] for p in lines)
        == quote["total_amount"]
        <= survey["budget"]
    ):
        raise Stopped("견적 상태, 금액 또는 추천 품목 불일치")
    require_pass(validation)
    if validation["workflow_status"] != "completed":
        raise Stopped(validation["workflow_reason"] or "최종 검증 미완료")
    result["stage"] = "completed"


def main():
    summary = benchmark()
    if summary["completed"] != summary["requested"]:
        raise SystemExit(1)


def benchmark(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="판매점 DB와 실제 모델 사용. openai·hybrid 모드는 유료 API 호출",
    )
    parser.add_argument(
        "--mode",
        choices=("openai", "hybrid", "local"),
        help="동일한 설문·선택 위임으로 생성기와 의도 모델을 비교",
    )
    parser.add_argument("--expected-run", help="실행할 의도 모델의 버전/이름")
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument(
        "--detail",
        action="store_true",
        help="저예산 두 건을 제외하고 구체적인 작업 내용을 추가",
    )
    parser.add_argument("--call-limit", type=int, default=210)
    parser.add_argument(
        "--manual",
        action="append",
        nargs=8,
        type=int,
        help="추천과 별도로 --case마다 CPU, 보드, RAM, GPU, 저장장치, 쿨러, 파워, 케이스 번호를 입력",
    )
    args = parser.parse_args(argv)
    cases = args.case or (DETAILS if args.detail else DEFAULT_CASES)
    if args.manual and (not args.case or len(args.manual) != len(cases)):
        parser.error("각 --case에 대응하는 --manual 조합을 하나씩 지정하세요.")
    if not 1 <= args.call_limit <= 210 or (args.detail and set(cases) - DETAILS.keys()):
        parser.error("호출 한도(1~210)와 상세 조건 대상 사례를 확인하세요.")
    if not args.mode and not designer.enabled():
        parser.error("상담 모델을 활성화하거나 --mode local을 지정하세요.")
    mode = args.mode or ("local" if advisor.provider() == intent.LOCAL else "openai")
    if args.expected_run and mode == "openai":
        parser.error("로컬 의도 모델이 필요한 모드를 선택하세요.")
    if args.mode in {"openai", "hybrid"} and advisor.provider() != "openai":
        parser.error("외부 모델은 상담 서버에서 명시적으로 활성화해야 합니다.")
    env = {
        "BUILDWISE_RECORDER": "off",
        "BUILDWISE_PC_INTENT": "off" if mode == "openai" else intent.LOCAL,
        "BUILDWISE_PC_PROVIDER": intent.LOCAL if mode == "local" else "openai",
    }
    if args.expected_run:
        env["BUILDWISE_PC_EXPECTED_RUN"] = args.expected_run
    with patch.dict(os.environ, env):
        return run_cases(args, cases, mode)


def run_cases(args, cases, mode):
    if not designer.enabled():
        raise SystemExit("기존 상담 모델 설정을 확인하세요.")
    calls, models, local, workers = Counter(), Counter(), Counter(), Counter()
    completed = 0
    request, generate, predict = (
        advisor._request_openai,
        intent.generate,
        intent.predict,
    )

    def counted(key, payload):
        if mode == "local":
            raise AssertionError("로컬 모드에서 외부 모델 호출을 시도했습니다.")
        if calls.total() >= args.call_limit or calls.total() - start >= 45:
            raise advisor.AdvisorError("평가 호출 상한 도달")
        calls[payload["text"]["format"]["name"]] += 1
        response = request(key, payload)
        models[response.get("model", "unknown")] += 1
        return response

    def generated(payload):
        reply = generate(payload)
        local["structured"] += 1
        workers[reply.model] += 1
        return reply

    def predicted(question, history, **options):
        hint = predict(question, history, **options)
        if question and mode != "openai":
            if not hint or not hint.plan or not hint.model:
                raise advisor.AdvisorError("로컬 의도 모델 응답 누락 또는 검색 대체")
            local["plan"] += 1
            workers[hint.model] += 1
        return hint

    points, encoder, _ = advisor._start_index()[1].result()
    emit(mode=mode, documents=len(points), dense=encoder is not None)
    with (
        TestClient(
            create_app(), headers={"X-Buildwise-Customer-Session": "guest"}
        ) as client,
        patch.object(advisor, "_request_openai", counted),
        patch.object(intent, "generate", generated),
        patch.object(intent, "predict", predicted),
    ):
        for index, name in enumerate(cases):
            start, before = calls.total(), monotonic()
            prior = local.copy()
            result = {
                "case": name,
                "detail": args.detail,
                "manual": bool(args.manual),
                "dialogue": bool(args.mode) or mode == "local",
                "lines": [],
            }
            try:
                evaluate(
                    client,
                    name,
                    result,
                    DETAILS[name] if args.detail else "",
                    args.manual[index] if args.manual else None,
                )
                if mode != "openai" and (
                    local["plan"] == prior["plan"] or len(workers) != 1
                ):
                    raise Stopped("의도 모델 미사용 또는 실행 중 버전 변경")
                if mode == "local" and local["structured"] == prior["structured"]:
                    raise Stopped("로컬 생성 미실행")
                if (
                    args.mode in {"openai", "hybrid"}
                    and not args.manual
                    and calls.total() == start
                ):
                    raise Stopped("OpenAI 생성 미실행")
            except Stopped as exc:
                result["error"] = str(exc)
            if result.get("stage") == "completed" and not result.get("error"):
                completed += 1
            emit(
                result=result,
                local_calls=local - prior,
                calls=calls.total() - start,
                seconds=round(monotonic() - before, 1),
            )
            if calls.total() >= args.call_limit or calls.total() != models.total():
                break
    summary = {
        "mode": mode,
        "local_calls": local,
        "runs": workers,
        "calls": calls,
        "models": models,
        "completed": completed,
        "requested": len(cases),
    }
    emit(**summary)
    return summary


if __name__ == "__main__":
    main()
