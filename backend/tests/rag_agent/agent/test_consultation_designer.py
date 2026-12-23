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


def test_standard_gpu_needs_both_actual_card_and_matching_goal(survey, monkeypatch):
    survey.update(mode="new", resolution="fhd", frameRate="60")
    survey["_design"].update(standard=True, minimum_specs=designer.catalog_minima(survey))
    provider = Mock(side_effect=AssertionError("근거가 없을 때 모델이 추정하지 않아야 합니다."))
    monkeypatch.setattr(designer, "generate", provider)
    specs = dict(
        chipset="GeForce RTX 3060 12GB",
        vram_gb=12,
        chipset_source_url="https://example.test/test-card",
        vram_gb_source_url="https://example.test/test-card",
    )
    row = dict(id=1, category="gpu", name="가상 테스트 카드", specs=specs)

    def evaluate():
        return designer.assess(survey, "gpu", [row], None)[0]

    accepted, _, refs = evaluate()
    assert accepted and {r["chunk_key"] for r in refs} == {
        "CATALOG-1-chipset",
        "PLAYSTATION:SPIDERMAN2:1080P:60",
    }
    specs["chipset"] = "GeForce RTX 3060 Ti"
    assert not evaluate()[0]
    specs["chipset"] = "GeForce RTX 3060 12GB"
    specs.pop("vram_gb_source_url")
    assert not evaluate()[0]
    designer.recommend(survey, "gpu", [{"part": row, "validation": {"checks": []}}], 500000)
    provider.assert_not_called()
    survey["_preferences"] = {"gpu": "다른 제품만"}
    assert not designer.uses_catalog_rules(survey)


def test_game_cpu_must_appear_in_the_reserved_gpu_example(survey):
    survey.update(mode="new")
    gpu = {"category": "gpu", "specs": {"chipset": "Radeon RX 7700 XT"}}
    reference = designer._game_match(survey, gpu)
    assert reference["chunk_key"] == "AMD:RX7000:1440P:OVERWATCH2"
    survey["_design"]["game_reference"] = reference["chunk_key"]
    assert not designer._game_match(survey, {"category": "cpu", "name": "AMD Ryzen 7 7800X3D"})
    assert (
        designer._game_match(survey, {"category": "cpu", "name": "AMD Ryzen 9 7900X"}) == reference
    )


def card(score):
    return {"name": f"가상 부품 {score}", "specs": {"measured_qhd_fps": score}}


def test_recommendation_distinguishes_limits_and_measurements_from_guarantees():
    assert designer._supported_reason("TDP 65W", {"default_tdp_w": 65})
    assert not designer._supported_reason("TDP 65W", {"default_tdp_w": 95})
    assert not designer._supported_reason("TDP/전력(125W)입니다.", {"cpu_power_limit_w": 125})
    assert designer._supported_reason("TDP 125W", {"tdp_w": 125})
    assert not designer._supported_reason("144 FPS 달성 확실", {})
    assert designer._supported_reason("평균 150 FPS이며 실사용 FPS는 보장하지 않습니다.", {})


def test_single_cpu_requires_its_own_reviewed_source(survey):
    survey["mode"] = "new"
    row = {
        "part_id": 42,
        "name": "가상 CPU",
        "specs": {"threads": 12, "threads_source_url": "https://example.test/cpu"},
    }
    source = next(designer._catalog_references(row))
    check = {
        "code": "DESIGN_GOAL",
        "message": "검증한 12스레드",
        "status": "PASS",
        "sources": [{**source, "chunk_key": "CATALOG-101-threads"}],
    }
    options = [{"part": row, "validation": {"checks": [check]}}]
    assert not designer._rank_fit(survey, "cpu", options)
    check["sources"] = [source]
    assert designer._rank_fit(survey, "cpu", options)
    assert options[0]["validation"]["checks"][-1]["sources"] == [source]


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


def test_per_candidate_model_output_restricts_evidence_and_rejects_omissions(monkeypatch):
    import json
    import secrets

    data = {
        "candidates": [
            (0, {"specs": {"cores": 6}, "manufacturer_specs": ["first"]}),
            (1, {"specs": {"threads": 16}, "manufacturer_specs": ["second"]}),
        ],
        "documents": [{"chunk_key": key} for key in ("first", "second", "shared")],
    }
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", secrets.token_hex(8))
    replies = {
        str(i): verdict(index=i, spec_fields=[field], citations=[ref]).decisions[0].model_dump()
        for i, field, ref in ((0, "cores", "first"), (1, "threads", "second"))
    }

    def respond(_key, payload):
        schema = payload["text"]["format"]["schema"]
        assert schema["required"] == ["0", "1"]
        first = schema["properties"]["0"]["properties"]
        assert first["index"]["enum"] == [0]
        assert first["spec_fields"]["items"]["enum"] == ["cores"]
        assert first["citations"]["items"]["enum"] == ["first", "shared"]
        return {
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(replies)}],
                }
            ],
        }

    monkeypatch.setattr(advisor, "_request_openai", respond)
    assert len(designer.generate(designer.Assessments, "가상 평가", data).decisions) == 2
    replies["1"]["index"] = 0
    with pytest.raises(advisor.AdvisorError):
        designer.generate(designer.Assessments, "가상 평가", data)
    del replies["1"]
    with pytest.raises(advisor.AdvisorError):
        designer.generate(designer.Assessments, "가상 평가", data)


def test_final_cpu_review_uses_only_selected_gpu_family_evidence(survey, monkeypatch):
    survey.update(mode="new")
    source = {"chunk_key": "fixture-game", "text": "가상 게임의 특정 설정 측정치"}
    survey["_design"]["gpu_family_decisions"] = {("fixture", 12): (True, "가상 비교", [source])}
    provider = Mock(return_value=verdict(spec_fields=["cores"], citations=[]))
    monkeypatch.setattr(designer, "generate", provider)
    cpu = {"name": "가상 CPU", "specs": {"cores": 8}}
    gpu = {"name": "가상 GPU", "specs": {"chipset": "fixture", "vram_gb": 12}}
    designer.assess(survey, "cpu", [cpu], None, selected={"gpu": gpu})
    assert provider.call_args.args[2]["selected_gpu_goal"]["citations"] == ["fixture-game"]
    gpu["specs"]["vram_gb"] = 8
    designer.assess(survey, "cpu", [cpu], None, selected={"gpu": gpu})
    assert provider.call_count == 2
    assert "selected_gpu_goal" not in provider.call_args.args[2]


def test_general_photo_card_review_reuses_only_unchanged_performance(survey, monkeypatch):
    survey.update(mode="new", purposes=["image"], problemNote="")
    row = {"id": 4, "name": "가상 GPU", "specs": {"vram_gb": 8}}
    provider = Mock(return_value=verdict(spec_fields=["vram_gb"], citations=[]))
    monkeypatch.setattr(designer, "generate", provider)
    for status in ("PENDING", "PASS"):
        checks = {4: [{"code": "GPU_CLEARANCE", "status": status}]}
        assert designer.assess(survey, "gpu", [row], None, fit_checks=checks)[0][0]
    provider.assert_called_once()
    assert "4K 이상 전용" in provider.call_args.args[2]["criteria"]
    row["specs"]["vram_gb"] = 4
    designer.assess(survey, "gpu", [row], None)
    assert provider.call_count == 2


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


@pytest.mark.parametrize(
    ("goal", "reference"), [("image", "PHOTOSHOP"), ("video", "PREMIERE"), ("other", None)]
)
def test_non_gaming_surveys_exclude_game_targets_and_use_workload_evidence(
    survey, monkeypatch, goal, reference
):
    survey.update(mode="new", purposes=[goal], problems=[], budget=1_800_000)
    search = Mock(return_value=[{"chunk_key": "game", "text": "배틀필드 6 144 FPS"}])
    monkeypatch.setattr(designer, "documents", search)
    plan = designer.Design(
        steps=[
            designer.Step(category=r, reason=r, budget_weight=1, minimum_spec=None)
            for r in designer.CATEGORY_ORDER
        ],
        clarification="",
        requires_ssd=True,
        required_gpu_chipset=None,
    )
    model = Mock(side_effect=[plan, verdict(spec_fields=["cores"], citations=[])])
    monkeypatch.setattr(designer, "generate", model)
    survey["_design"] = designer.design(survey, {})
    designer.assess(survey, "cpu", [{"name": "가상 CPU", "specs": {"cores": 8}}], None)
    assert "144" not in search.call_args_list[0].args[0]
    assessment = model.call_args.args[2]
    assert "target_fps" not in assessment
    keys = [d["chunk_key"] for d in assessment["documents"]]
    assert "game" not in keys
    if reference:
        assert any(reference in key for key in keys)
    else:
        assert keys == []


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


def test_catalog_rules_only_apply_to_the_reviewed_general_request(survey, monkeypatch):
    note = "사진을 고르고 밝기를 보정할 컴퓨터가 필요해요."
    survey.update(mode="new", purposes=["image"], problemNote=note, problems=[], budget=1_800_000)
    steps = [
        designer.Step(category=role, reason=role, budget_weight=1, minimum_spec=None)
        for role in designer.CATEGORY_ORDER
    ]
    plan = designer.Design(
        steps=steps,
        clarification="",
        requires_ssd=True,
        required_gpu_chipset=None,
        extra_requirements=[],
    )
    monkeypatch.setattr(designer, "generate", Mock(return_value=plan))
    survey["_design"] = designer.design(survey, {}) | {"standard": True}
    assert designer.uses_catalog_rules(survey)
    assert not designer.uses_catalog_rules(
        survey | {"problemNote": note + " 저소음으로 해 주세요."}
    )
    assert not designer.uses_catalog_rules(survey | {"_preferences": {"ram": "용량 우선"}})
    assert not designer.uses_catalog_rules(
        survey | {"_history": [{"role": "user", "content": "변경"}]}
    )
    plan.extra_requirements = ["특정 프로그램 지원"]
    survey["_design"] = designer.design(survey, {}) | {"standard": True}
    assert not designer.uses_catalog_rules(survey)


def test_general_gaming_references_match_target_without_claiming_a_named_game(survey):
    refs = designer._gaming_references(survey)
    assert refs and all("1440p" in r["text"] and "144 FPS" in r["text"] for r in refs)
    survey["problemNote"] = "스파이더맨 2"
    assert designer._gaming_references(survey) == []


def test_fhd_cpu_references_follow_the_game_and_frame_target(survey):
    survey.update(resolution="fhd", frameRate="60")
    refs = designer._gaming_references(survey)
    assert {"PLAYSTATION:SPIDERMAN2:1080P:60", "PLAYSTATION:HORIZONFW:1080P:60"} <= {
        row["chunk_key"] for row in refs
    }
    for game, cpu in [("스파이더맨 2", "i5-8400"), ("호라이즌 포비든 웨스트", "i5-8600")]:
        survey["problemNote"] = game
        (ref,) = designer._gaming_references(survey)
        assert cpu in ref["text"] and "1080p" in ref["text"] and "60 FPS" in ref["text"]
    survey["frameRate"] = "144"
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
