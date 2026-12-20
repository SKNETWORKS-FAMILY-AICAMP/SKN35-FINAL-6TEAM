"""고정된 가상 카탈로그에서 PC 설계, GPU 추천, 추천을 적용한 견적을 측정한다."""

import argparse
import json
from collections import Counter

import pytest
from app.domains.hardware.pc_consultation import advisor, complete, designer, service
from app.domains.hardware.pc_consultation.flow import InputError
from tests.hardware_workflow.conftest import catalog_snapshot

# 가상 부품 7종은 같은 상태로 고정한다. GPU만 고객 요청에 맞춰 선택한다.
FIXED = {
    "cpu": 101,
    "motherboard": 201,
    "ram": 302,
    "storage": 501,
    "cooler": 601,
    "psu": 701,
    "case": 801,
}
# 사례, 총예산(만원), GPU 예산(만원), 목표 FPS, 유효 GPU 번호(빈 집합이면 추천 보류)
CASES = [
    ("standard", 150, 50, 60, {402, 403, 405}),
    ("compact", 125, 40, 60, {402, 405}),
    ("tight", 115, 35, 60, {402}),
    ("underpowered", 120, 20, 60, set()),
    ("high-fps", 160, 50, 144, set()),
]


def fixture_retriever(parts):
    # 101은 실재하지 않는 CPU다. 이 평가에서만 쓰는 가상 사양을 실상품과 분리한다.
    by_id = {row["id"]: row for row in parts}
    cpu = by_id[FIXED["cpu"]]
    cpu["specs"].update(
        microarchitecture="모아 C 1세대 (테스트 전용)",
        threads=12,
        base_ghz=3.6,
        boost_ghz=4.2,
    )
    # 기존 GPU 모의 점수에 시험 구성을 명시한다. CPU 단독 FPS를 생성하지 않는다.
    profiles = {}
    for row in parts:
        if row["category"] != "gpu":
            continue
        fps = row["specs"]["test_fhd_fps"] = row["specs"]["tier"] * 45
        profiles[row["name"]] = {
            "chunk_key": f"fixture-fhd-{row['id']}",
            "title": f"가상 PC 조합 시험 · {cpu['name']}와 {row['name']}",
            "url": f"https://example.test/performance/{row['id']}",
            "origin": "가상 평가 카탈로그",
            "text": (
                f"시험 구성은 CPU {cpu['name']}, GPU {row['name']}, RAM {by_id[FIXED['ram']]['name']}다. "
                f"이 구성의 가상 게임 시험 결과는 FHD(1080p) 중간 설정에서 평균 {fps} FPS다. "
                "테스트 전용 모의 수치이며 실상품 성능으로 사용할 수 없다."
            ),
        }

    def retrieve(query, context):
        return "test", [doc for name, doc in profiles.items() if name in query]

    return retrieve


def evaluate(case, prices):
    name, total, gpu, fps, allowed = case
    note = f"총예산 {total}만원, GPU 예산 {gpu}만원으로 확정. FHD {fps}fps 게임용 PC 맞춰줘"
    survey = {
        "mode": "new",
        "purposes": ["gaming"],
        "budget": total * 10000,
        "resolution": "fhd",
        "frameRate": str(fps),
        "workScale": "basic",
        "problems": [],
        "problemNote": note,
        "owned": {},
        "_history": [],
        "_assessments": {},
    }
    result = {
        "case": name,
        "gpu_budget_ok": False,
        "recommended": None,
        "decision_ok": False,
        "quote_ok": False if allowed else None,
    }
    try:
        allocation = service.plan(survey)["allocations"]
        result["gpu_budget"] = allocation["gpu"]
        result["gpu_budget_ok"] = allocation["gpu"] == gpu * 10000
        # 동일한 고객 한도에서 후보 추천 능력을 예산 배정 오류와 분리해 본다.
        rows = service.candidates(
            {
                "survey": survey,
                "category": "gpu",
                "budget": gpu * 10000,
                "selected": FIXED,
            }
        )
        result["passed"] = [r["part"]["part_id"] for r in rows["passed"]]
        pick = next((r for r in rows["passed"] if r["recommended"]), None)
        if pick is None:
            result["decision_ok"] = not allowed and not rows["passed"]
            return result
        part = result["recommended"] = pick["part"]["part_id"]
        result["decision_ok"] = part in allowed
        if not allowed:
            return result
        selected = {**FIXED, "gpu": part}
        quote = service.quote(survey, selected)
        check = quote["validation"]
        result.update(
            amount=quote["total_amount"],
            status=check["status"],
            workflow=check["workflow_status"],
            items=[
                (i["category"], i["part_id"], i["quantity"], i["unit_price"])
                for i in quote["items"]
            ],
            conditions=[
                c["code"] for c in check["checks"] if c["status"] == "CONDITIONAL"
            ],
        )
        result["quote_ok"] = (
            result["decision_ok"]
            and result["amount"]
            == sum(prices[k] for k in selected.values())
            <= survey["budget"]
            and sorted(result["items"])
            == sorted((role, pid, 1, prices[pid]) for role, pid in selected.items())
            and result["status"] == "PASS"
            and bool(check["checks"])
            and all(c["status"] == "PASS" for c in check["checks"])
            and result["workflow"] == "completed"
        )
    except (advisor.AdvisorError, InputError) as exc:
        result["error"] = str(exc)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="가상 데이터로 설정된 상담 모델 API를 호출"
    )
    args = parser.parse_args()
    calls = Counter()
    models = Counter()
    request = advisor._request_openai

    def counted(key, payload):
        if sum(calls.values()) >= 36:
            raise RuntimeError("모델 호출 상한 도달")
        calls[payload["text"]["format"]["name"]] += 1
        response = request(key, payload)
        models[response.get("model", "unknown")] += 1
        return response

    with pytest.MonkeyPatch.context() as patch:
        if not args.live:
            patch.setenv("BUILDWISE_PC_INTENT", "off")
            patch.setenv("BUILDWISE_PC_PROVIDER", "off")
        generate = designer.generate
        reviews = {}

        def observed_generate(schema, instruction, data):
            answer = generate(schema, instruction, data)
            if schema is designer.Assessments and data["role"] != "gpu":
                for decision in answer.decisions:
                    if data["role"] == "cpu" or not decision.suitable:
                        reviews[data["role"]] = decision.model_dump()
            return answer

        if args.live and not designer.enabled():
            raise SystemExit("현재 상담 모델 연결 설정을 확인하세요.")
        shop = catalog_snapshot.__wrapped__(patch)
        if args.live:
            patch.setattr(designer, "generate", observed_generate)
            patch.setattr(advisor, "_request_openai", counted)
        for record in shop.compatibility:
            record["source_url"] = "https://example.test/official"
        patch.setattr(advisor, "_retrieve", fixture_retriever(shop.parts))
        prices = {row["id"]: row["price"] for row in shop.parts}
        patch.setattr(service, "_read", lambda **kwargs: shop)
        patch.setattr(
            complete._SelectedBuild,
            "retrieve",
            lambda *_: [
                {
                    "chunk_key": "test-chunk",
                    "source_key": "test-source",
                    "source_title": "가상 성능 자료",
                    "publisher": "Test",
                    "source_url": "https://example.test/evidence",
                    "verification_status": "verified",
                }
            ],
        )
        print(
            json.dumps(
                {
                    "model": advisor.provider() if args.live else "fixture",
                    "test_data": True,
                }
            )
        )
        results = []
        for case in CASES:
            reviews.clear()
            result = evaluate(case, prices)
            if reviews:
                result["reviews"] = reviews.copy()
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            if "HTTP " in result.get("error", "") or "응답을 받지" in result.get(
                "error", ""
            ):
                raise SystemExit("상담 모델 호출 실패로 중단")
        eligible = [row for row in results if row["quote_ok"] is not None]
        withheld = [row for row in results if row["quote_ok"] is None]
        summary = {
            "gpu_budget": [sum(r["gpu_budget_ok"] for r in results), len(results)],
            "recommend": [sum(r["decision_ok"] for r in eligible), len(eligible)],
            "withhold": [sum(r["decision_ok"] for r in withheld), len(withheld)],
            "quote": [sum(r["quote_ok"] for r in eligible), len(eligible)],
        }
        print(json.dumps({"summary": summary, "calls": calls, "models": models}))
        if any(passed != total for passed, total in summary.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
