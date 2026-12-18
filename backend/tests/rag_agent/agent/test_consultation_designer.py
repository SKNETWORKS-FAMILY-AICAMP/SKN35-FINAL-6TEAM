"""Catalog-grounded decisions must survive selection and approval without a SKU allowlist."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from app.domains.hardware.pc_consultation import advisor, designer


@pytest.fixture
def survey(monkeypatch):
    monkeypatch.setattr(designer, "documents", lambda _: [])
    return {
        "mode": "replacement",
        "purposes": ["gaming"],
        "resolution": "qhd",
        "frameRate": "144",
        "workScale": "large",
        "_design": {"documents": [], "reasons": {"gpu": "게임 목표"}},
    }


def card(score):
    return {"name": f"가상 부품 {score}", "specs": {"measured_qhd_fps": score}}


def test_recommendation_distinguishes_limits_and_measurements_from_guarantees():
    assert not designer._supported_reason("TDP/전력(125W)입니다.", {"cpu_power_limit_w": 125})
    assert designer._supported_reason("TDP 125W", {"tdp_w": 125})
    assert not designer._supported_reason("144 FPS 달성 확실", {})
    assert designer._supported_reason("평균 150 FPS이며 실사용 FPS는 보장하지 않습니다.", {})


def verdict(**overrides):
    return designer.Assessments(
        decisions=[
            designer.Assessment(
                **{
                    "index": 0,
                    "suitable": True,
                    "improves": True,
                    "reason": "가상 실측 결과 비교",
                    "spec_fields": ["measured_qhd_fps"],
                    "citations": [],
                    **overrides,
                }
            )
        ]
    )


def test_newly_cataloged_model_and_recheck_after_spec_or_preference_change(survey, monkeypatch):
    provider = Mock(return_value=verdict())
    monkeypatch.setattr(designer, "generate", provider)
    original, candidate = card(65), card(155)
    assert designer.assess(survey, "gpu", [candidate], original)[0][0]
    assert designer.assess(survey, "gpu", [deepcopy(candidate)], original)[0][0]
    assert provider.call_count == 1
    candidate["specs"]["measured_qhd_fps"] = 65
    assert not designer.assess(survey, "gpu", [candidate], original)[0][0]
    survey["_preferences"] = {"gpu": "다른 조건"}
    designer.assess(survey, "gpu", [candidate], original)
    assert provider.call_count == 3


@pytest.mark.parametrize(
    "changes",
    [{"index": 7}, {"citations": ["unreturned-document"]}, {"spec_fields": ["invented_score"]}],
)
def test_invalid_model_evidence_cannot_enter_a_quote(survey, monkeypatch, changes):
    monkeypatch.setattr(designer, "generate", Mock(return_value=verdict(**changes)))
    with pytest.raises(advisor.AdvisorError):
        designer.assess(survey, "gpu", [card(155)], card(65))
    assert not survey["_assessments"]


def test_invalid_row_in_batch_does_not_discard_a_verified_candidate(survey, monkeypatch):
    result = verdict()
    result.decisions.append(
        result.decisions[0].model_copy(update={"index": 1, "spec_fields": ["absent"]})
    )
    monkeypatch.setattr(designer, "generate", Mock(return_value=result))
    valid, invalid = designer.assess(survey, "gpu", [card(155), card(90)], card(65))
    assert valid[0]
    assert not invalid[0] and not invalid[2]
    assert list(survey["_assessments"].values()) == [valid]


def test_unidentified_owned_part_or_absent_evidence_never_recommended(survey, monkeypatch):
    provider = Mock(return_value=verdict(spec_fields=[]))
    monkeypatch.setattr(designer, "generate", provider)
    assert not designer.assess(survey, "gpu", [card(155)], None)[0][0]
    provider.assert_not_called()
    assert not designer.assess(survey, "gpu", [card(155)], card(65))[0][0]


def test_new_build_uses_server_order_and_rejects_duplicate_or_invalid_steps(survey, monkeypatch):
    survey.update(mode="new", problems=[], problemNote="", budget=1_500_000)
    steps = [
        designer.Step(category=role, reason=role, budget_weight=i, minimum_spec=None)
        for i, role in enumerate(designer.CATEGORY_ORDER, 1)
    ]
    design = designer.Design(
        steps=steps[::-1], clarification="", requires_ssd=True, required_gpu_chipset=None
    )
    monkeypatch.setattr(designer, "generate", Mock(return_value=design))
    result = designer.design(survey, {})
    assert tuple(result["reasons"]) == designer.CATEGORY_ORDER
    assert result["weights"] == {step.category: step.budget_weight for step in steps}
    design.steps[0].budget_weight = 10001
    with pytest.raises(advisor.AdvisorError):
        designer.design(survey, {})
    design.steps[0] = design.steps[1]
    with pytest.raises(advisor.AdvisorError):
        designer.design(survey, {})
    design.steps.pop(0)
    with pytest.raises(advisor.AdvisorError):
        designer.design(survey, {})


def test_provider_disabled_has_no_recommendation_fallback(monkeypatch):
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "local")
    provider = Mock()
    monkeypatch.setattr(advisor, "_request_openai", provider)
    with pytest.raises(advisor.AdvisorError, match="연결"):
        designer.generate(designer.Design, "test", {})
    provider.assert_not_called()


@pytest.mark.parametrize(("model", "effort"), [("gpt-5-mini", "minimal"), ("gpt-5.4-nano", "low")])
def test_gpu_provider_schema_limits_references_to_the_supplied_catalog_and_documents(
    monkeypatch, model, effort
):
    monkeypatch.setattr(advisor, "MODEL", model)
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    result = designer.GpuDesign(
        suitable=[designer.GpuFit(index=0, reason="가상 사양 비교", citations=["fixture-source"])]
    )
    provider = Mock(
        return_value={
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": result.model_dump_json()}],
                }
            ],
        }
    )
    monkeypatch.setattr(advisor, "_request_openai", provider)

    assert (
        designer.generate(
            designer.GpuDesign,
            "가상 후보 평가",
            {"families": [(0, ("fixture GPU", 8))], "documents": [{"chunk_key": "fixture-source"}]},
        )
        == result
    )

    payload = provider.call_args.args[1]
    properties = payload["text"]["format"]["schema"]["$defs"]["GpuFit"]["properties"]
    assert payload["model"] == model
    assert payload["reasoning"] == {"effort": effort}
    assert properties["index"]["enum"] == [0]
    assert properties["citations"]["items"]["enum"] == ["fixture-source"]


def test_general_gaming_references_match_target_without_claiming_a_named_game(survey):
    refs = designer._gaming_references(survey)
    assert refs and all("1440p" in r["text"] and "144 FPS" in r["text"] for r in refs)
    survey["problemNote"] = "스파이더맨 2"
    assert designer._gaming_references(survey) == []


def test_model_floor_is_scoped_and_missing_specs_still_get_review(survey):
    survey["_design"]["minimum_specs"] = {"cpu": 6}
    assert designer.below_minimum(survey, {"category": "cpu", "specs": {"cores": 4}})
    assert not designer.below_minimum(survey, {"category": "cpu", "specs": {"cores": 8}})
    assert not designer.below_minimum(survey, {"category": "cpu", "specs": {}})


def test_ai_designed_primary_drive_requirement_applies_before_price_sort(survey):
    disk = {"category": "storage", "specs": {"type": "5400 RPM", "capacity_gb": 1000}}
    assert not designer.below_minimum(survey, disk)
    survey["_design"]["requires_ssd"] = True
    assert designer.below_minimum(survey, disk)
    assert not designer.below_minimum(survey, {**disk, "specs": {"type": "SSD"}})


def test_verified_new_build_ram_cannot_be_vetoed_for_unrequested_channel_count(survey, monkeypatch):
    survey["mode"] = "new"
    survey["_design"]["reasons"]["ram"] = "듀얼 채널 선호"
    survey["_design"]["minimum_specs"] = {"ram": 32}
    row = {"name": "fictional single module", "specs": {"capacity_gb": 32, "modules_per_item": 1}}
    provider = Mock(side_effect=AssertionError("unexpected second model decision"))
    monkeypatch.setattr(designer, "generate", provider)
    assert designer.assess(survey, "ram", [row], None)[0][0]
    provider.assert_not_called()


def test_ram_assessment_carries_the_matching_qvl_and_rechecks_when_it_changes(survey, monkeypatch):
    survey.update(mode="new", problemNote="게임용")
    candidate = {"id": 1, "name": "fixture DIMM", "specs": {"capacity_gb": 32}}
    source = {
        "chunk_key": "fixture-qvl",
        "url": "https://example.test/qvl",
        "title": "시험 보드 QVL",
    }
    provider = Mock(
        return_value=verdict(spec_fields=["capacity_gb"], citations=[source["chunk_key"]])
    )
    monkeypatch.setattr(designer, "generate", provider)
    monkeypatch.setattr(designer, "documents", lambda _: [])
    result = designer.assess(survey, "ram", [candidate], None, memory_support={1: [source]})
    assert result[0][0] and result[0][2] == [source]
    request = provider.call_args.args[2]
    assert request["candidates"][0][1]["memory_qvl"] == [source["chunk_key"]]
    provider.return_value = verdict(suitable=False, spec_fields=["capacity_gb"], citations=[])
    assert not designer.assess(survey, "ram", [candidate], None, memory_support={2: [source]})[0][0]
    assert "memory_qvl" not in provider.call_args.args[2]["candidates"][0][1]


def test_gpu_design_considers_chipsets_across_the_price_order(survey, monkeypatch):
    rows = [{"specs": {"chipset": f"fixture-{i}", "vram_gb": 8}} for i in range(18)]
    generate = Mock(return_value=designer.GpuScreen(plausible_indices=[14, 17]))
    monkeypatch.setattr(designer, "generate", generate)
    for _ in range(2):
        assert designer.screen_gpu_families(survey, rows, None) == {
            ("fixture-14", 8),
            ("fixture-17", 8),
        }
    generate.assert_called_once()


def test_new_gpu_family_decision_is_reused_for_partner_cards(survey, monkeypatch):
    survey["mode"] = "new"
    cards = [
        {"name": name, "specs": {"chipset": "fixture chip", "vram_gb": 16}}
        for name in ("fictional card A", "fictional card B")
    ]
    generate = Mock(
        return_value=designer.GpuDesign(
            suitable=[
                designer.GpuFit(index=0, reason="가상 칩셋 등급 비교", citations=[]),
                designer.GpuFit(index=0, reason="같은 가상 칩셋 판단", citations=[]),
            ]
        )
    )
    monkeypatch.setattr(designer, "generate", generate)
    assert ("fixture chip", 16) in designer.screen_gpu_families(survey, cards, None)
    assert designer.assess(survey, "gpu", cards, None) == [(True, "가상 칩셋 등급 비교", [])] * 2
    generate.assert_called_once()
