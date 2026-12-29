"""Exercise the client-facing consultation using isolated, explicitly marked test records."""

from unittest.mock import Mock, create_autospec

import pytest

from app.domains.hardware.pc_consultation import complete, cooling, designer, intent, service
from app.domains.hardware.pc_consultation.flow import InputError
from app.domains.hardware.pc_consultation.parts_db import CatalogSnapshot
from tests.domains.hardware_workflow.cpu_example import RYZEN_7600

BUILD = dict(cpu=101, motherboard=201, ram=302, gpu=402, storage=502, cooler=601, psu=701, case=801)
SURVEY = dict(
    mode="new",
    budget=1200000,
    purposes=["gaming"],
    resolution="qhd",
    frameRate="60",
    workScale="basic",
    owned={},
    problems=[],
)


@pytest.fixture
def shop(catalog_snapshot, monkeypatch):
    def read(**kwargs):
        ids = kwargs.get("part_ids", ())
        rows = [
            r
            for r in catalog_snapshot.parts
            if r["id"] in ids
            or r["category"] == kwargs.get("category")
            or kwargs.get("include_market")
        ]
        return CatalogSnapshot(rows, catalog_snapshot.compatibility)

    monkeypatch.setattr(service, "_read", read)
    monkeypatch.setattr(
        complete._SelectedBuild,
        "retrieve",
        lambda _, question, filters: [
            {
                "chunk_key": "test-chunk",
                "source_key": "test-source",
                "source_title": "Test source",
                "publisher": "Test",
                "source_url": "https://example.test/evidence",
                "verification_status": "verified",
            }
        ],
    )
    monkeypatch.setitem(SURVEY, "_assessments", {})
    monkeypatch.setitem(SURVEY, "_design", {})
    service.plan(SURVEY)
    return catalog_snapshot


def test_cooling_basket_revalidates_price_power_and_remaining_mounts(shop, monkeypatch):
    rows = {r["id"]: r for r in shop.parts}
    fan = {
        **rows[601],
        "id": 610,
        "name": "가상 케이스 팬",
        "source_key": "test-fan",
        "price": 9000,
        "specs": {
            "cooling_type": "case_fan",
            "fans_per_item": 1,
            "fan_size_mm": 120,
            "thickness_mm": 25,
            "fan_w": 2,
        },
    }
    shop.parts.append(fan)
    rows[801]["specs"]["free_fan_bays"] = [
        {"position": "top", "count": 2, "diameter_mm": 120, "thickness_mm": 25}
    ]
    config = {"mode": "purchase", "fans": [{"part_id": 610, "quantity": 2}]}
    survey = {**SURVEY, "budget": 1218000, "_cooling": config}
    result = service.quote(survey, BUILD)
    assert result["total_amount"] == 1218000
    assert (result["items"][-1]["part_id"], result["items"][-1]["quantity"]) == (610, 2)
    checks = {c["code"]: c for c in result["validation"]["checks"]}
    assert checks["CASE_FANS"]["status"] == "PASS"
    rows[801]["specs"]["max_psu_length_mm"] = 160
    rows[702]["specs"]["length_mm"] = 140
    psus = service.candidates(
        dict(
            survey={**survey, "budget": 1500000},
            category="psu",
            budget=200000,
            selected={k: v for k, v in BUILD.items() if k not in ("psu", "case")},
        )
    )
    assert [option["part"]["part_id"] for option in psus["passed"]] == [702]
    rows[701]["specs"]["length_mm"] = 150
    regular = service.validate(SURVEY, BUILD)

    def get_power(v):
        return next(c["message"] for c in v["checks"] if c["code"] == "PSU_CAPACITY")

    assert get_power(result["validation"]) != get_power(regular)
    with pytest.raises(InputError):
        service.quote({**survey, "budget": 1217999}, BUILD)
    with pytest.raises(InputError):
        service.quote({**survey, "_cooling": {**config, "mode": "bundled"}}, BUILD)
    rows[101]["specs"]["included_cooler_source_key"] = rows[601]["source_key"]
    free = service.quote({**survey, "_cooling": {**config, "mode": "bundled"}}, BUILD)
    assert free["total_amount"] == result["total_amount"] - rows[601]["price"]
    bundled = {**survey, "_cooling": {**config, "mode": "bundled"}}
    monkeypatch.setattr(service.advisor, "advise", lambda q, ctx, hist: ctx["quote_progress"])
    reply = service.chat("현재 견적 얼마예요?", bundled, BUILD, [])
    assert reply["subtotal_krw"] == free["total_amount"]
    assert any(
        i["part_name_snapshot"] == rows[601]["name"] and i["unit_price"] == 0
        for i in reply["items"]
    )
    assert any(i["unit_price"] == 9000 and i["quantity"] == 2 for i in reply["items"])
    assert next(i for i in free["items"] if i["part_id"] == 601)["unit_price"] == 0
    with pytest.raises(InputError):
        service.quote(survey, {**BUILD, "cooler": 610})

    rows[601]["power_draw_w"] = 1.68
    fan["specs"]["fan_w"] = 1.2
    adjusted = cooling.check_rows({"cooler": rows[601]}, {"_fans": [(fan, 2)]})
    assert str(adjusted["cooler"]["power_draw_w"]) == "4.08"
    rows[801]["specs"]["free_fan_bays"][0]["position"] = "front"
    assert (
        cooling.case_fit(
            {"case": rows[801], "cooler": {"specs": {"radiator_size_mm": 360}}}, [(fan, 2)]
        )["result"]
        == "FAIL"
    )
    rows[801]["specs"]["free_fan_bays"][0]["count"] = 1
    with pytest.raises(InputError):
        service.quote(survey, BUILD)
    choices = service.candidates(
        dict(
            survey=survey,
            category="case",
            budget=100000,
            selected={k: v for k, v in BUILD.items() if k != "case"},
        )
    )
    assert not choices["passed"]


def test_reuse_cooler_only_for_the_registered_owned_sku(shop):
    survey = {
        **SURVEY,
        "mode": "replacement",
        "problems": ["heat"],
        "owned": {
            k: {"name": "가상 보유 부품", "part_id": BUILD[k]} for k in ("cpu", "cooler", "case")
        },
    }
    service.plan(survey)
    result = service.candidates(
        {"survey": survey, "category": "cooler", "budget": 0, "selected": {}}
    )
    option = next(x for x in result["passed"] if x["cooling_mode"] == "reuse")
    assert option["part"]["current_price"] == 0
    config = {**survey, "_cooling": {"mode": "reuse", "fans": []}}
    assert service.quote(config, {"cooler": BUILD["cooler"]})["total_amount"] == 0
    with pytest.raises(InputError):
        service.quote(config, {"cooler": BUILD["gpu"]})


def test_initial_survey_uses_explicit_gpu_limit_and_augmented_search(shop, monkeypatch):
    questions = []
    monkeypatch.setattr(designer, "documents", lambda text: questions.append(text) or [])
    hint = intent.Hint(intent="build", ask=None, query="배틀그라운드 QHD 60fps")
    monkeypatch.setattr(intent, "predict", create_autospec(intent.predict, return_value=hint))
    note = "총예산 150만원, GPU 예산 50만으로 확정. 배그용 PC 맞춰줘"
    survey = {**SURVEY, "problemNote": note, "budget": 1500000, "_history": []}
    allocations = service.plan(survey)["allocations"]
    assert allocations["gpu"] == 500000
    assert sum(allocations.values()) == 1500000
    assert hint.query in questions and any(note in query for query in questions)
    history = [{"role": "user", "content": "GPU 예산 45만원으로 변경해 줘"}]
    assert service.plan({**survey, "_history": history})["allocations"]["gpu"] == 450000
    assert "500,000원" in service.chat("처음 GPU 예산 얼마였어요?", survey, {}, history)["text"]
    assert "450,000원" in service.chat("확정한 GPU 예산 알려줘", survey, {}, history)["text"]


@pytest.mark.parametrize(
    "note", ["GPU 예산 50만원이면 어때", "GPU 가격 50만원", "GPU 50만원짜리 샀어"]
)
def test_survey_does_not_lock_gpu_limit_from_a_trial_or_price(shop, note):
    assert (
        service.plan({**SURVEY, "problemNote": note})["allocations"]
        == service.plan(SURVEY)["allocations"]
    )


def test_plan_preserves_confirmed_gpu_allowance_and_rejects_infeasible_split(shop):
    history = [
        {"role": "user", "content": "GPU 예산은 50만원으로 확정합니다."},
        {"role": "assistant", "content": "GPU 90만원으로 가능합니다."},
        {"role": "user", "content": "GPU를 65만원으로 올린다고 가정하면요?"},
    ]
    survey = {**SURVEY, "budget": 1_500_000, "_history": history}
    shares = service.plan(survey)["allocations"]
    assert shares["gpu"] == 500_000 and sum(shares.values()) == 1_500_000
    assert service.plan({**survey, "_history": history[-1:]}) == service.plan(
        {**survey, "_history": []}
    )
    for amount in (1, 149):
        history.append({"role": "user", "content": f"GPU 예산은 {amount}만원으로 변경해 주세요."})
        with pytest.raises(InputError, match="총예산을 조정"):
            service.plan(survey)


def test_platform_budget_reserves_matching_board_ram_and_documented_cooling(shop):
    path = {role: BUILD[role] for role in ("cpu", "motherboard", "ram")}
    shop.platforms = [path]
    assert not list(service._platform_budgets(shop))
    for record in shop.compatibility:
        record["source_url"] = "https://example.test/official"
    [(matched, prices)] = service._platform_budgets(shop)
    assert matched == path
    assert all(prices[role] > 0 for role in ("cpu", "motherboard", "ram", "cooler", "psu", "case"))
    shares = {**prices, "motherboard": prices["motherboard"] - 1, "ram": prices["ram"] + 1}
    design = {"platforms": [(path, prices)], "allocations": shares}
    assert not service._affordable_platform(design, {"cpu": path["cpu"]}, 0)
    assert service._affordable_platform(design, {"cpu": path["cpu"]}, 1)
    assert not service._affordable_platform(design, {"cpu": 999}, 1_000_000)
    shop.compatibility.append(
        {
            "check_type": "KNOWN_CONFLICT",
            "support_status": "UNSUPPORTED",
            "compatibility_id": 999,
            "part_a_id": path["ram"],
            "part_b_id": path["cpu"],
        }
    )
    assert not list(service._platform_budgets(shop))
    shop.compatibility.pop()
    for item in shop.parts:
        if item["category"] == "cooler":
            item["specs"].pop("cooling_limit_w", None)
    assert not list(service._platform_budgets(shop))


def test_standard_cpu_uses_combined_price_and_drops_unverified_candidates(shop, monkeypatch):
    cpus = sorted((r for r in shop.parts if r["category"] == "cpu"), key=lambda r: r["price"])
    for r in cpus:
        r["specs"].update(
            cores=6, threads=12, threads_source_url=f"https://example.test/cpu/{r['id']}"
        )
    expensive, cheap = cpus[:2]
    paths = [
        (
            {"cpu": cpu["id"], "motherboard": 201, "ram": 302},
            {"cpu": cpu["price"], "motherboard": board_price, "ram": 50000},
        )
        for cpu, board_price in [(expensive, 500000), (cheap, 50000)]
    ]
    survey = {
        **SURVEY,
        "purposes": ["other"],
        "_design": {
            **SURVEY["_design"],
            "standard": True,
            "platforms": paths,
            "minimum_specs": {"cpu": 4},
        },
    }
    provider = Mock(side_effect=AssertionError("기본 설문 후보 중복 호출"))
    monkeypatch.setattr(designer, "generate", provider)
    request = dict(survey=survey, category="cpu", budget=1100000, selected={})
    for _ in range(2):
        result = service.candidates(request)
        pick = next(o for o in result["passed"] if o["recommended"])
        assert pick["part"]["part_id"] == cheap["id"]
        assert (
            pick["validation"]["checks"][-1]["sources"][0]["url"]
            == cheap["specs"]["threads_source_url"]
        )
        shop.parts.reverse()
    for r in cpus:
        r["specs"].pop("threads_source_url")
    assert not service.candidates(request)["passed"]


def test_unranked_candidates_explain_why_automatic_selection_stopped(shop, monkeypatch):
    monkeypatch.setattr(designer, "recommend", lambda *_: None)
    rows = service.candidates(dict(survey=SURVEY, category="cpu", budget=500000, selected={}))
    assert rows["passed"] and not any(o["recommended"] for o in rows["passed"])
    assert "보류" in rows["criteria"][0] and "게임" in rows["criteria"][1]


def test_new_plan_prices_budgets_and_complete_quote_uses_locked_build(shop):
    draft_plan = service.plan(SURVEY)
    assert set(draft_plan["steps"]) == set(BUILD)
    assert sum(draft_plan["allocations"].values()) == SURVEY["budget"]
    result = service.quote(SURVEY, BUILD)
    assert [i["part_id"] for i in result["items"]] == list(BUILD.values())
    assert result["total_amount"] == 1200000
    assert result["validation"]["basis"] == "api"
    assert result["validation"]["workflow_status"] == "needs_revision"
    assert result["validation"]["citations"][0]["chunk_key"] == "test-chunk"
    # Conditional QVL without a reviewed source cannot complete the official quote graph.
    assert any(c["code"] == "QUOTE_WORKFLOW" for c in result["validation"]["checks"])
    for record in shop.compatibility:
        record["source_url"] = "https://example.test/official"
    improved = service.quote(SURVEY, BUILD)
    assert improved["validation"]["workflow_status"] == "completed"
    assert improved["validation"]["status"] in {"CONDITIONAL", "UNKNOWN"}


def test_shop_build_holds_unresolved_memory_instead_of_issuing_conditional_quote(shop):
    for record in shop.compatibility:
        record["source_url"] = "https://example.test/official"
    path = {role: BUILD[role] for role in ("cpu", "motherboard", "ram")}
    survey = {
        **SURVEY,
        "_design": {**SURVEY["_design"], "platforms": [(path, {})], "default_memory": True},
    }
    with pytest.raises(InputError, match="조립 조건"):
        service.quote(survey, BUILD)
    with pytest.raises(InputError, match="메모리 속도"):
        service.candidates(
            dict(survey=survey, category="ram", budget=200000, selected={}, note="XMP 적용")
        )


def test_quote_reviews_the_selected_system_and_preserves_actual_clearance(shop, monkeypatch):
    model = Mock(wraps=designer.generate)
    monkeypatch.setattr(designer, "generate", model)
    search = Mock(return_value=[])
    monkeypatch.setattr(designer, "documents", search)
    survey = {**SURVEY, "problemNote": "게임용 PC", "_assessments": {}}

    def reviews(role):
        return [
            call.args[2]
            for call in model.call_args_list
            if call.args[0] is designer.Assessments and call.args[2]["role"] == role
        ]

    service.quote(survey, BUILD)
    (cpu,) = reviews("cpu")
    assert cpu["selected_gpu"]["specs"]["vram_gb"] == 12
    assert cpu["selected_ram"]["specs"]["capacity_gb"] == 32
    assert any(
        all(
            name in call.args[0]
            for name in ("모아 코어 C6", "모아 그래픽 G2 12GB", "모아 메모리 32GB")
        )
        for call in search.call_args_list
    )
    (cooler,) = reviews("cooler")
    checks = {c["code"]: c for c in cooler["candidates"][0][1]["assembly_checks"]}
    assert checks["COOLER_CLEARANCE"]["status"] == "PASS"
    assert "165" in checks["COOLER_CLEARANCE"]["message"]
    assert "GPU_CLEARANCE" not in checks

    # 같은 CPU라도 조합이 달라지면 이전 판단을 그대로 사용하지 않는다.
    parts = {row["id"]: row for row in shop.parts}
    parts[BUILD["gpu"]]["specs"]["vram_gb"] = 8
    parts[BUILD["case"]]["specs"]["max_cooler_height_mm"] = 140
    with pytest.raises(InputError, match="호환성"):
        service.quote(survey, BUILD)
    assert reviews("cpu")[-1]["selected_gpu"]["specs"]["vram_gb"] == 8
    assert len(reviews("cpu")) == 2
    assert any(
        c["code"] == "COOLER_CLEARANCE" and c["status"] == "FAIL"
        for c in reviews("cooler")[-1]["candidates"][0][1]["assembly_checks"]
    )


def test_new_build_cpu_requires_a_cooler_with_verified_socket_and_capacity(shop):
    rows = {r["id"]: r for r in shop.parts}
    rows[102]["specs"]["cpu_power_limit_w"] = 200
    request = dict(survey=SURVEY, category="cpu", budget=500_000, selected={})
    assert [r["part"]["part_id"] for r in service.candidates(request)["passed"]] == [101]
    rows[602]["specs"].update(cooling_limit_w=200, sockets=["other"])
    assert [r["part"]["part_id"] for r in service.candidates(request)["passed"]] == [101]
    rows[602]["specs"]["sockets"] = ["M1"]
    assert {r["part"]["part_id"] for r in service.candidates(request)["passed"]} == {101, 102}
    result = service.candidates({**request, "survey": {**SURVEY, "budget": 200_000}})
    assert not result["passed"]
    assert any("쿨러" in reason for reason in result["criteria"])


def test_exact_gpu_request_survives_ranking_and_quote_validation(shop, monkeypatch):
    rows = {r["id"]: r for r in shop.parts}
    rows[402]["specs"]["chipset"] = "GeForce RTX 5060"
    rows[405]["specs"]["chipset"] = "GeForce RTX 5060 Ti"
    generate = designer.generate

    def model(schema, instruction, data):
        decision = generate(schema, instruction, data)
        if schema is designer.Design:
            decision.required_gpu_chipset = "rtx5060"
        return decision

    monkeypatch.setattr(designer, "generate", model)
    survey = SURVEY | {"budget": 2_000_000, "problemNote": "RTX 5060으로 조립"}
    service.plan(survey)
    result = service.candidates(dict(survey=survey, category="gpu", budget=500_000, selected={}))
    assert [c["part"]["part_id"] for c in result["passed"]] == [402]
    with pytest.raises(InputError, match="GPU 칩셋"):
        service.quote(survey, BUILD | {"gpu": 405})
    assert not designer.below_minimum(survey | {"_preferences": {"gpu": "Ti로 변경"}}, rows[405])


def test_gpu_after_platform_selection_needs_a_case_that_can_fit_it(shop):
    request = dict(
        survey=SURVEY,
        category="gpu",
        budget=500_000,
        selected={"cpu": 101, "motherboard": 201, "ram": 302},
    )

    def offered():
        return {c["part"]["part_id"] for c in service.candidates(request)["passed"]}

    assert 404 not in offered() and 403 in offered()
    case = next(r for r in shop.parts if r["id"] == 801)
    case["specs"]["max_gpu_length_mm"] = 365
    assert 404 in offered()


def test_case_shortlist_identifies_only_cases_waiting_on_psu_length(shop):
    rows = {r["id"]: r for r in shop.parts}
    rows[701]["specs"].pop("length_mm", None)
    rows[801]["specs"]["max_psu_length_mm"] = 200
    rows[802]["specs"].pop("max_psu_length_mm", None)
    request = dict(
        survey=SURVEY | {"budget": 2000000},
        category="case",
        budget=300000,
        selected={k: v for k, v in BUILD.items() if k != "case"},
    )
    result = service.candidates(request)
    assert not result["passed"]
    assert any("파워 본체 길이" in line and "1개" in line for line in result["criteria"])
    rows[701]["specs"]["length_mm"] = 200
    assert [c["part"]["part_id"] for c in service.candidates(request)["passed"]] == [801]


@pytest.mark.parametrize("height", [None, 210])
def test_cooler_needs_a_fitting_case_before_recommendation_or_bundle(shop, height):
    rows = {r["id"]: r for r in shop.parts}
    unit = rows[601]
    blocked = dict(unit, id=699, name="가상 대형 쿨러", source_key="fixture-699")
    blocked["specs"] = {**unit["specs"], "height_mm": height}
    shop.parts.append(blocked)
    rows[101]["specs"]["included_cooler_source_key"] = blocked["source_key"]
    selected = {k: v for k, v in BUILD.items() if k not in {"cooler", "psu", "case"}}
    request = dict(survey=SURVEY | {"budget": 2_000_000}, budget=300_000, selected=selected)
    coolers = service.candidates(request | {"category": "cooler"})
    offered = {c["part"]["part_id"] for c in coolers["passed"]}
    assert 601 in offered and 699 not in offered

    # Previously selected coolers still explain what prevents completing the build.
    psus = service.candidates(request | {"category": "psu", "selected": selected | {"cooler": 699}})
    assert not psus["passed"]
    assert any("쿨러" in reason and "높이" in reason for reason in psus["criteria"])
    assert service.candidates(
        request | {"category": "psu", "selected": selected | {"cooler": 601}}
    )["passed"]


def test_catalog_psu_threshold_is_rechecked_when_case_is_added(shop):
    rows = {r["id"]: r for r in shop.parts}
    selected = {k: v for k, v in BUILD.items() if k not in {"psu", "case"}}
    gpu = rows[selected["gpu"]]["specs"]
    gpu.pop("recommended_psu_w", None)
    gpu.update(_power_estimate={"status": "unconfirmed"}, required_pcie_8pin=2)
    rows[701]["specs"].pop("pcie_8pin_available", None)
    total = sum(rows[v]["power_draw_w"] for v in selected.values())
    cpu = rows[selected["cpu"]]
    total += cpu["specs"]["cpu_power_limit_w"] - cpu["power_draw_w"]
    rows[701]["specs"]["wattage_w"] = total
    rows[702]["specs"]["wattage_w"] = total - 1
    psu_request = dict(survey=SURVEY, category="psu", budget=300000, selected=selected)
    assert not service.candidates(psu_request)["passed"]
    # A passive case now fits the exact power budget. A later catalog correction
    # to its fan draw must still be checked when choosing the case.
    fan_watts = rows[801]["power_draw_w"]
    rows[801]["power_draw_w"] = 0
    result = service.candidates(psu_request)
    assert [c["part"]["part_id"] for c in result["passed"]] == [701]
    checks = {c["code"]: c["status"] for c in result["passed"][0]["validation"]["checks"]}
    assert checks["PSU_CAPACITY"] == "PASS"
    assert "GPU_POWER_CONNECTORS" not in checks
    selected["psu"] = 701
    rows[801]["power_draw_w"] = fan_watts
    case_request = dict(survey=SURVEY, category="case", budget=300000, selected=selected)
    assert service.candidates(case_request)["passed"] == []
    rows[701]["specs"]["wattage_w"] += rows[801]["power_draw_w"]
    assert 801 in {c["part"]["part_id"] for c in service.candidates(case_request)["passed"]}
    rows[701]["specs"]["pcie_8pin_available"] = 1
    assert 801 in {c["part"]["part_id"] for c in service.candidates(case_request)["passed"]}
    rows[701]["specs"]["pcie_8pin_available"] = 2
    rows[selected["storage"]]["power_draw_w"] = None
    assert service.candidates(case_request)["passed"] == []


def test_cooling_recommends_optional_liquid_and_fan_for_current_build(shop, monkeypatch):
    rows = {r["id"]: r for r in shop.parts}
    air = rows[601]
    liquid = dict(
        air,
        id=690,
        source_key="fixture-liquid",
        name="가상 수냉",
        specs=air["specs"] | {"radiator_size_mm": 240},
    )
    fan = dict(
        air,
        id=691,
        source_key="fixture-fan",
        name="가상 팬",
        price=9000,
        specs=dict(
            cooling_type="case_fan", fans_per_item=1, fan_size_mm=120, thickness_mm=25, fan_w=2
        ),
    )
    shop.parts.extend([liquid, fan])
    generate = designer.generate

    def decide(schema, instruction, data):
        if schema is not designer.CoolingChoice:
            return generate(schema, instruction, data)
        assert set(data["selected"]) == {"cpu", "gpu"}
        air_index = next(
            i for i, o in enumerate(data["options"]) if o["part"]["name"] == air["name"]
        )
        liquid_index = next(i for i, o in enumerate(data["options"]) if o["method"] == 240)
        return schema(
            index=air_index,
            reason="테스트 공랭",
            liquid_alternative=dict(index=liquid_index, reason="테스트 수냉"),
            additional_fan=dict(index=0, reason="테스트 추가 팬")
            if data["options"][air_index]["eligible_fan_indices"]
            else None,
        )

    monkeypatch.setattr(designer, "generate", decide)
    req = dict(survey=SURVEY, category="cooler", budget=300000, selected={"cpu": 101, "gpu": 402})
    result = service.candidates(req)
    assert [c["part"]["part_id"] for c in result["passed"] if c["recommended"]] == [601, 690, 691]
    assert result["passed"][-1]["validation"]["checks"][0]["status"] == "PENDING"
    limited = service.candidates(req | {"budget": air["price"]})
    assert all(c["part"]["part_id"] != 691 for c in limited["passed"])


def test_storage_prefers_compatible_m2_before_sales_and_price(shop):
    rows = {r["id"]: r for r in shop.parts}
    board = rows[201]["specs"]
    board.pop("supported_drives")
    board.update(
        storage_ports={"sata_6g_ports": 4}, m2_storage_slots=[{"name": "M2", "pcie": ["2280"]}]
    )
    rows[501]["specs"].update(interface="SATA 6.0 Gb/s", form_factor=2.5)
    rows[501]["sold_units"] = 25
    rows[502]["specs"].update(interface="M.2 PCIe 4.0 X4", form_factor="M.2-2280")
    req = dict(survey=SURVEY, category="storage", selected={"motherboard": 201}, budget=300000)
    options = service.candidates(req)["passed"]
    assert [c["part"]["part_id"] for c in options] == [502, 501]
    assert options[0]["recommended"]
    assert service.candidates(req, lowest_price=True)["passed"][0]["part"]["part_id"] == 501
    board["supported_drives"] = ["SATA 6.0 Gb/s", "M.2 PCIe 4.0 X4"]
    rows[502]["specs"]["form_factor"] = "M.2-2230"
    assert [c["part"]["part_id"] for c in service.candidates(req)["passed"]] == [501]


def test_replacement_only_charges_chosen_parts_and_keeps_unknown_owned_models(shop, monkeypatch):
    survey = {
        **SURVEY,
        "mode": "replacement",
        "problems": ["gaming", "multitasking"],
        "owned": {
            k: {"name": "Test", "part_id": v} for k, v in {**BUILD, "ram": 301, "gpu": 401}.items()
        },
    }
    service.plan(survey)
    result = service.quote(survey, {"gpu": 402, "ram": 302})
    assert result["total_amount"] == 440000
    monkeypatch.setattr(service.advisor, "advise", lambda q, ctx, h: ctx["quote_progress"])
    summary = service.chat("남은 예산 얼마예요?", survey, {"gpu": 402, "ram": 302}, [])
    assert summary["subtotal_krw"] == 440_000 and summary["remaining_krw"] == 760_000
    assert not summary["missing"]
    over = service.chat(
        "남은 예산 얼마예요?", {**survey, "budget": 430_000}, {"gpu": 402, "ram": 302}, []
    )
    assert over["remaining_krw"] == -10_000
    assert [i["category"] for i in result["items"]] == ["ram", "gpu"]
    with pytest.raises(InputError):
        service.quote(survey, {"gpu": 401, "ram": 302})
    with pytest.raises(InputError):
        service.quote({**survey, "budget": 100}, {"gpu": 402, "ram": 302})
    with pytest.raises(InputError):
        service.candidates(
            {"survey": survey, "selected": {"ram": 401}, "category": "gpu", "budget": 100}
        )
    unnamed = {**survey, "owned": {"cpu": {"name": "Unmapped CPU", "part_id": None}}}
    checked = service.validate(unnamed, {"gpu": 402})
    assert any(c["status"] == "UNKNOWN" and c["code"] == "CPU_SUPPORT" for c in checked["checks"])


@pytest.mark.parametrize(
    "question",
    [
        "새 PC 견적 내지 마세요.",
        "만약 게임용 PC를 150만 원에 맞춘다면 4K가 가능해요?",
        "150만 원 게임용 노트북 추천해 줘.",
        "PC에 꽂을 그래픽카드만 30만원 안으로 추천해 주세요.",
        "새 PC에 꽂을 메모리만 추천해 주세요.",
        "QHD 144Hz랑 4K 60Hz 차이가 뭐예요?",
    ],
)
def test_technical_hypothetical_and_negated_messages_do_not_start_a_build(question, monkeypatch):
    consult = Mock(return_value={"text": "모델 답변"})
    monkeypatch.setattr(service.designer, "enabled", lambda: False)
    monkeypatch.setattr(service.advisor, "advise", consult)
    assert service.chat(question, None, {}, []) == {"text": "모델 답변"}
    consult.assert_called_once_with(question, {}, [])


def test_component_allowance_is_distinct_from_new_desktop_budget(monkeypatch):
    consult = Mock(return_value={"text": "모델 확인 질문"})
    monkeypatch.setattr(service.designer, "enabled", lambda: False)
    monkeypatch.setattr(service.advisor, "advise", consult)
    question = "그래픽카드 예산 50만원으로 조립 PC 견적 내줘"
    reply = service.chat(question, None, {}, [])
    history = [
        {"role": "user", "content": question},
        {"role": "assistant", "content": reply["text"]},
    ]
    service.chat("게임용이에요", None, {}, history)
    consult.assert_called_with("게임용이에요", {}, history)


@pytest.mark.parametrize(
    "question",
    [
        "파워서플라이만 바꿔 주세요",
        "PSU만 교체해 주세요",
        "그래픽카드만 변경하고 싶어요",
        "램만 업그레이드해줘",
    ],
)
@pytest.mark.parametrize("survey", [None, {**SURVEY, "_preview": True}])
def test_single_part_change_points_to_the_replacement_consultation(question, survey, monkeypatch):
    for module, name in ((service.intent, "predict"), (service.advisor, "advise")):
        monkeypatch.setattr(module, name, Mock(side_effect=AssertionError("모델을 부르면 안 된다")))
    reply = service.chat(question, survey, {}, [])
    assert "기존 PC 부품 교체" in reply["text"]
    assert reply["text"].startswith(question.split("만")[0])
    assert "_conditions" not in reply


@pytest.mark.parametrize(
    ("question", "survey", "selected"),
    [
        # 교체 상담은 그대로 이어진다. 설문을 쓰는 중이어도 같다.
        ("파워서플라이만 바꿔 주세요", {**SURVEY, "mode": "replacement"}, {}),
        ("파워서플라이만 바꿔 주세요", {**SURVEY, "mode": "replacement", "_preview": True}, {}),
        # 설문을 제출해 상담이 시작된 뒤에는 제안한 구성을 바꾸는 말이라 기존 흐름이다.
        ("그래픽카드만 바꿔 주세요", SURVEY, {}),
        # 부품을 고르는 중이면 기존 흐름이다.
        ("그래픽카드만 바꿔 주세요", SURVEY, {"gpu": 402}),
        # 묻는 말과 다른 요청은 건드리지 않는다.
        ("CPU만 바꾸면 성능이 얼마나 올라요?", SURVEY, {}),
        ("PC에 꽂을 그래픽카드만 30만원 안으로 추천해 주세요.", SURVEY, {}),
        ("예산을 100만 원으로 바꿔 주세요", SURVEY, {}),
    ],
)
def test_single_part_guide_leaves_other_messages_alone(question, survey, selected):
    assert service._single_part_guide(question, survey, selected, None) is None


def test_single_part_guide_yields_to_store_policy_questions():
    assert service._single_part_guide("케이스만 교체해 주세요", SURVEY, {}, {"topic": "x"}) is None


def test_absent_ids_incomplete_quotes_and_out_of_scope_roles_are_rejected(shop):
    with pytest.raises(InputError):
        service.validate(SURVEY, {"cpu": 123456})
    with pytest.raises(InputError, match="메인보드, RAM, GPU, 저장소, 쿨러, 파워, 케이스"):
        service.quote(SURVEY, {"cpu": 101})
    with pytest.raises(InputError):
        service.quote({**SURVEY, "mode": "replacement", "problems": ["heat"]}, {"cpu": 101})
    with pytest.raises(InputError):
        service.plan({**SURVEY, "budget": -1})


def test_a_selected_part_below_the_design_floor_is_flagged_before_the_next_step(shop):
    survey = {
        **SURVEY,
        "_design": {**SURVEY["_design"], "minimum_specs": {"ram": 16}},
    }
    ram = next(row for row in shop.parts if row["id"] == BUILD["ram"])
    original_capacity = ram["specs"]["capacity_gb"]
    ram["specs"]["capacity_gb"] = 4
    request = dict(survey=survey, category="gpu", budget=500_000)
    selected = {role: BUILD[role] for role in ("cpu", "motherboard", "ram")}

    with pytest.raises(InputError, match=r"RAM.*capacity_gb 16.*4"):
        service.candidates({**request, "selected": selected})
    with pytest.raises(InputError, match=r"capacity_gb 16.*4"):
        service.quote(survey, BUILD)

    ram["specs"]["capacity_gb"] = original_capacity
    assert service.candidates({**request, "selected": selected})["passed"]
    assert len(service.quote(survey, BUILD)["items"]) == 8


def test_candidates_are_server_validated_and_rebalancing_does_not_change_selection(shop):
    request = {
        "survey": SURVEY,
        "category": "gpu",
        "budget": 410000,
        "selected": {"cpu": 101, "ram": 302, "motherboard": 201},
    }
    result = service.candidates(request)
    rows = result["passed"] + result["needsReview"]
    assert rows and all(r["part"]["current_price"] <= request["budget"] for r in rows)
    assert all(r["validation"]["basis"] == "api" for r in rows)
    before = dict(request["selected"])
    proposal = service.rebalance(request, 350000)
    assert proposal["allocations"]["gpu"] == 350000 and request["selected"] == before


def test_future_checks_remain_pending_and_explicit_database_conflicts_fail(shop):
    first = service.candidates(
        {"survey": SURVEY, "category": "cpu", "selected": {}, "budget": 250000}
    )
    assert first["passed"]
    checks = first["passed"][0]["validation"]["checks"]
    assert any(c["code"] == "CPU_SUPPORT" and c["status"] == "PENDING" for c in checks)
    selected = service.validate(SURVEY, {"cpu": 101})
    assert selected["status"] == "PASS"
    assert any(c["code"] == "CPU_SUPPORT" and c["status"] == "PENDING" for c in selected["checks"])
    shop.compatibility.append(
        {
            "compatibility_id": 999,
            "check_type": "KNOWN_CONFLICT",
            "part_a_id": 101,
            "part_b_id": 801,
            "support_status": "UNSUPPORTED",
        }
    )
    validation = service.validate(SURVEY, {"cpu": 101, "case": 801})
    assert validation["status"] == "FAIL"
    assert any(
        c["code"] == "KNOWN_CONFLICT" and c["status"] == "FAIL" for c in validation["checks"]
    )


def test_local_answer_never_calls_external_provider_by_default(monkeypatch):
    monkeypatch.delenv("BUILDWISE_CONSULTATION_PROVIDER", raising=False)
    monkeypatch.setattr(service.advisor.llm, "dotenv_values", lambda *a, **k: {})
    passage = {
        "chunk_key": "doc-1",
        "title": "검토 문서",
        "text": "확인한 사양",
        "origin": "제조사",
        "url": "https://example.test/evidence",
    }
    monkeypatch.setattr(service.advisor, "_retrieve", lambda *a: ("keyword", [passage]))
    provider = Mock(side_effect=AssertionError("unexpected external provider"))
    monkeypatch.setattr(service.advisor, "_request_openai", provider)
    with pytest.raises(service.advisor.AdvisorError, match="상담 모델"):
        service.chat("어떤 규격인가요?", None, {}, [])
    provider.assert_not_called()


def test_new_build_ranks_only_target_meeting_candidates_with_retrieved_evidence(shop):
    indexed = {r["id"]: r for r in shop.parts}
    for number, units in [(401, 900), (402, 2), (403, 7), (404, 7)]:
        indexed[number]["sold_units"] = units
    request = dict(
        survey=SURVEY, category="gpu", budget=500_000, selected={"cpu": 101, "motherboard": 201}
    )
    result = service.candidates(request)
    assert [r["part"]["part_id"] for r in result["passed"]] == [404, 403, 402, 405]
    assert result["passed"][0]["recommended"]
    assert result["passed"][0]["validation"]["status"] == "PASS"
    assert any(c["status"] == "PENDING" for c in result["passed"][0]["validation"]["checks"])
    indexed[404]["specs"].pop("recommended_psu_w")
    selection = service.candidates(request)["passed"]
    no_psu_yet = next(r for r in selection if r["part"]["part_id"] == 404)
    assert any(
        c["code"] == "PSU_CAPACITY" and c["status"] == "PENDING"
        for c in no_psu_yet["validation"]["checks"]
    )
    request["survey"] = {**SURVEY, "frameRate": "144"}
    assert service.candidates(request)["passed"] == []
    indexed[201]["specs"]["pcie_x16_slots"] = 0
    assert service.candidates({**request, "survey": SURVEY})["passed"] == []


@pytest.mark.parametrize("first_page_passes", [False, True])
def test_slow_shortlist_preserves_ranking_and_reuses_decisions(
    shop, monkeypatch, first_page_passes
):
    sample = next(r for r in shop.parts if r["category"] == "cpu")
    shop.parts[:] = [r for r in shop.parts if r["category"] == "cooler"] + [
        {**sample, "id": 1000 + i, "name": f"fixture CPU {i}", "sold_units": 30 - i}
        for i in range(20)
    ]
    elapsed = 0
    batches = []
    generate = service.designer.generate

    def slow_model(schema, instruction, data):
        nonlocal elapsed
        output = generate(schema, instruction, data)
        if schema is not service.designer.Assessments:
            return output
        batches.append([row["name"] for _, row in data["candidates"]])
        if len(batches) == 1 and not first_page_passes:
            for decision in output.decisions:
                decision.suitable = False
        elapsed += 20
        return output

    monkeypatch.setattr(service, "monotonic", lambda: elapsed)
    monkeypatch.setattr(service.designer, "generate", slow_model)
    request = dict(survey=SURVEY, category="cpu", budget=500_000, selected={})
    if first_page_passes:
        result = service.candidates(request)
        assert [r["part"]["part_id"] for r in result["passed"]] == list(range(1000, 1010))
    else:
        result = service.candidates(request)
        assert [r["part"]["part_id"] for r in result["passed"]] == list(range(1010, 1020))
        assert set(batches[0]).isdisjoint(batches[1])
    assert len(batches) == (1 if first_page_passes else 2)


def test_new_cpu_lookup_assesses_one_page_then_ranks_it_once(shop, monkeypatch):
    example = next(row for row in shop.parts if row["category"] == "cpu")
    shop.parts[:] = [r for r in shop.parts if r["category"] == "cooler"] + [
        {**example, "id": 1000 + i, "name": f"fixture CPU {i}", "sold_units": 30 - i}
        for i in range(20)
    ]
    generate = Mock(wraps=designer.generate)
    monkeypatch.setattr(designer, "generate", generate)
    monkeypatch.setattr(service, "monotonic", lambda: 0)

    result = service.candidates(dict(survey=SURVEY, category="cpu", budget=500_000, selected={}))

    assert [row["part"]["part_id"] for row in result["passed"]] == list(range(1000, 1010))
    assert [call.args[0] for call in generate.call_args_list] == [
        service.designer.Assessments,
        service.designer.GoalPick,
    ]


def test_unranked_first_page_searches_remaining_candidates_for_a_grounded_pick(shop, monkeypatch):
    example = next(row for row in shop.parts if row["category"] == "cpu")
    shop.parts[:] = [r for r in shop.parts if r["category"] == "cooler"] + [
        {**example, "id": 1000 + i, "name": f"fixture CPU {i}", "sold_units": 30 - i}
        for i in range(18)
    ]
    rank = designer.recommend
    pages = []

    def rank_page(survey, role, options, available):
        pages.append({item["part"]["part_id"] for item in options})
        if len(pages) > 1:
            rank(survey, role, options, available)

    monkeypatch.setattr(designer, "recommend", rank_page)
    result = service.candidates(dict(survey=SURVEY, category="cpu", budget=500_000, selected={}))
    assert len(pages) == 2 and pages[0].isdisjoint(pages[1])
    assert len(result["passed"]) == 18
    first = result["passed"][0]
    assert first["recommended"] and first["part"]["part_id"] in pages[1]
    assert any(c["code"] == "DESIGN_RANK" and c["sources"] for c in first["validation"]["checks"])


def test_local_quote_totals_use_catalog_and_skip_model(shop, monkeypatch):
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
    monkeypatch.setattr(intent, "_worker", lambda *a, **kw: pytest.fail("GPU 호출"))
    monkeypatch.setattr(service.advisor, "advise", lambda *a: pytest.fail("생성 모델 호출"))
    survey = {**SURVEY, "budget": 2_000_000}
    history = [{"role": "user", "text": "90만 원 남았죠?"}]
    result = service.chat("남은 예산 얼마예요?", survey, BUILD, history)
    assert result == {
        "text": "현재 견적 합계는 1,200,000원이에요. 800,000원이 남아요.",
        "sources": [],
    }
    assert "딱 맞아요" in service.chat("현재 견적 얼마예요?", SURVEY, BUILD, [])["text"]
    over = service.chat("예산 얼마 남았어?", {**SURVEY, "budget": 1_199_999}, BUILD, [])
    assert "1원이 부족해요" in over["text"]
    partial = service.chat("선택한 부품 합계 알려줘", survey, {"gpu": 402}, [])
    assert "소계는 350,000원" in partial["text"] and "1,650,000원이 남아요" in partial["text"]
    assert "아직 선택한" in service.chat("잔액은 얼마야?", survey, {}, [])["text"]
    with pytest.raises(InputError):
        service.chat("합계 알려줘", survey, {"gpu": 101}, [])


@pytest.mark.parametrize(
    "question",
    [
        "총예산 얼마야?",
        "GPU 바꾸면 얼마 남아?",
        "견적 합계 알려줘 그리고 CPU 바꿔 줘",
        "남은 예산으로 GPU 추천해 줘",
    ],
)
def test_local_total_does_not_intercept_other_requests(question):
    assert not service.quote_answers.only_progress(question)


def test_v12_replacement_uses_current_prices_and_cap(shop, monkeypatch):
    monkeypatch.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
    monkeypatch.setenv("BUILDWISE_PC_EXPECTED_RUN", "v5/pc-v5")
    monkeypatch.setenv("BUILDWISE_PC_REPLY_RUN", intent.REPLY_V12)
    monkeypatch.setattr(intent, "predict", Mock(side_effect=AssertionError))
    survey = {**SURVEY, "budget": 2_000_000}
    data = service.chat("GPU를 90만 원짜리로 교체하면 얼마 남아요?", survey, BUILD, [])
    assert "550,000원" in data["text"] and "250,000원" in data["text"]
    assert "1,750,000원" in data["text"]
    data = service.chat("GPU를 120만원으로 바꾸면 얼마 부족해요?", survey, BUILD, [])
    assert "2,050,000원" in data["text"] and "50,000원이 부족" in data["text"]
    data = service.chat("현재 견적 합계랑 남은 예산을 알려줘", survey, BUILD, [])
    assert "1,200,000원" in data["text"] and "800,000원" in data["text"]
    data = service.chat("GPU 교체 한도는 얼마야?", survey, {"gpu": 402}, [])
    assert "아직 선택하지 않은" in data["text"]
    data = service.chat("GPU나 CPU 교체 예산 한도는 얼마예요?", survey, BUILD, [])
    assert "1,150,000원" in data["text"] and "CPU" in data["text"]
    capped = {**survey, "_conditions": {"gpu_krw": 440_000}}
    data = service.chat("그래픽카드 교체 한도는 얼마야?", capped, BUILD, [])
    assert "440,000원" in data["text"] and "1,150,000원" not in data["text"]
    assert "action" not in data and "_conditions" not in data


def test_quoted_gpu_upgrade_keeps_configuration_and_checks_remaining_budget(shop):
    survey = {**SURVEY, "budget": 2_000_000}
    selected = dict(BUILD)
    request = dict(
        survey=survey,
        category="gpu",
        selected=selected,
        budget=1_250_000,
        note="현재 선택 부품보다 성능이 높은 후보",
    )
    result = service.candidates(request, gpu_target=1)
    assert [r["part"]["part_id"] for r in result["passed"]] == [403]
    assert result["passed"][0]["recommended"]
    assert selected == BUILD and survey["budget"] == 2_000_000
    # 현재 카드 35만 원보다 비싼 동급 카드와 케이스에 맞지 않는 카드도 제외한다.
    result = service.candidates({**request, "budget": 440_000})
    assert not result["passed"] and "기존 견적을 유지" in result["criteria"][0]
    assert not service.candidates({**request, "survey": SURVEY})["passed"]
    limited = {**survey, "_conditions": {"gpu_krw": 440_000}}
    assert not service.candidates({**request, "survey": limited})["passed"]
    with pytest.raises(InputError, match="비교할"):
        service.candidates({**request, "selected": {}})


def test_upgrade_lookup_preserves_api_draft_until_selection(shop, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    for record in shop.compatibility:
        record["source_url"] = "https://example.test/fixture-qvl"
    client = TestClient(create_app())
    url = "/api/pc-consult/sessions"
    url += "/" + client.post(url).json()["session_id"]
    survey = {k: v for k, v in SURVEY.items() if not k.startswith("_")}
    survey.update(budget=2_000_000, problemNote="")
    assert client.post(url + "/plan", json={"survey": survey}).status_code == 200
    first = dict(survey=survey, selected=BUILD, version=1)
    draft = client.post(url + "/quotes", json=first).json()
    assert draft["total_amount"] == 1_200_000
    with monkeypatch.context() as local:
        local.setenv("BUILDWISE_PC_PROVIDER", intent.LOCAL)
        local.setattr(intent, "_worker", lambda *a, **kw: pytest.fail("GPU 호출"))
        reply = client.post(
            url + "/messages", json={"text": "예산 얼마 남았어?", "selected": BUILD}
        )
        assert reply.status_code == 200, reply.text
        assert "800,000원이 남아요" in reply.json()["messages"][-1]["content"]
        assert not reply.json().get("action")
        assert client.post(url + "/quotes", json=first).json() == draft
    query = dict(
        survey=survey,
        selected=BUILD,
        category="gpu",
        budget=1_150_000,
        note="현재 선택 부품보다 성능이 높은 후보",
    )
    response = client.post(url + "/candidates", json=query)
    assert response.status_code == 200, response.text
    offered = response.json()["passed"]
    assert [c["part"]["part_id"] for c in offered] == [403]
    assert client.post(url + "/quotes", json=first).json() == draft
    updated = dict(survey=survey, selected={**BUILD, "gpu": 403}, version=2)
    revised = client.post(url + "/quotes", json=updated).json()
    assert revised["version"] == 2 and revised["status"] == "DRAFT"
    assert revised["total_amount"] == 850_000 + offered[0]["part"]["current_price"]


def test_quoted_cpu_upgrade_requires_improvement_against_current_cpu(shop, monkeypatch):
    generate = designer.generate

    def compare(schema, instruction, data):
        if schema is not designer.Assessments:
            return generate(schema, instruction, data)
        assert data["replacement"] and data["role"] == "cpu"
        original = data["original"]["specs"]["tier"]
        assert original == 1
        return schema(
            decisions=[
                designer.Assessment(
                    index=i,
                    suitable=True,
                    improves=row["specs"]["tier"] > original,
                    reason="가상 CPU 측정 등급 비교",
                    spec_fields=["tier"],
                    citations=[],
                )
                for i, row in data["candidates"]
            ]
        )

    monkeypatch.setattr(designer, "generate", compare)
    request = dict(
        survey={**SURVEY, "budget": 2_000_000},
        category="cpu",
        selected=dict(BUILD),
        budget=980_000,
        note="현재 선택 부품보다 성능이 높은 후보",
    )
    # CPU를 바꾸면 기존 메모리의 제조사 호환 목록도 다시 확인해야 한다.
    assert not service.candidates(request)["passed"]
    for record in shop.compatibility:
        record["source_url"] = "https://example.test/fixture-qvl"
    result = service.candidates(request)
    assert [r["part"]["part_id"] for r in result["passed"]] == [102], result["criteria"]
    assert not service.candidates({**request, "budget": 244_999})["passed"]


def test_upgrade_requires_measured_improvement_and_compatible_fit(shop):
    owned = {k: {"part_id": v} for k, v in {**BUILD, "gpu": 402}.items()}
    survey = {**SURVEY, "mode": "replacement", "owned": owned, "problems": ["gaming"]}
    service.plan(survey)
    request = dict(survey=survey, category="gpu", budget=500_000, selected={})
    result = service.candidates(request)
    # 405 performs the same as the owned GPU. Cheaper 404 does not fit the case.
    assert [r["part"]["part_id"] for r in result["passed"]] == [403]
    assert result["needsReview"] == []
    with pytest.raises(InputError, match="기존 부품"):
        service.quote(survey, {"gpu": 405})
    owned["gpu"] = {"part_id": None, "name": "사용자 입력 모델"}
    assert service.candidates(request)["passed"] == []


def test_identified_qvl_requires_source_and_case_includes_radiator(shop):
    request = dict(
        survey=SURVEY, category="ram", budget=180_000, selected={"cpu": 101, "motherboard": 201}
    )
    assert service.candidates(request)["passed"] == []
    for record in shop.compatibility:
        record["source_url"] = "https://example.test/fixture-qvl"
    assert service.candidates(request)["passed"][0]["validation"]["status"] == "CONDITIONAL"
    indexed = {r["id"]: r for r in shop.parts}
    indexed[601]["specs"]["radiator_size_mm"] = 360
    indexed[801]["specs"]["gpu_clearance_by_front_radiator_mm"] = {"360": 240}
    indexed[802]["specs"]["gpu_clearance_by_front_radiator_mm"] = {"360": 290}
    selected = {k: v for k, v in BUILD.items() if k != "case"}
    result = service.candidates(
        dict(
            survey={**SURVEY, "budget": 1_500_000},
            category="case",
            budget=100_000,
            selected=selected,
        )
    )
    assert [r["part"]["part_id"] for r in result["passed"]] == [802]


def test_recommendation_needs_retrieved_evidence_and_prefers_verified_performance(
    shop, monkeypatch
):
    request = dict(survey=SURVEY, category="gpu", budget=500000, selected={})
    choices = service.candidates(request)["passed"]
    best = next(c for c in choices if c["recommended"])
    assert best["part"]["specs"]["tier"] == max(c["part"]["specs"]["tier"] for c in choices)
    assert best["part"]["current_price"] > min(c["part"]["current_price"] for c in choices)
    assert any(c["code"] == "DESIGN_RANK" and c["sources"] for c in best["validation"]["checks"])
    monkeypatch.setattr(service.designer, "documents", lambda _: [])
    stand_alone = [{"part": best["part"], "recommended": False, "validation": {"checks": []}}]
    service.designer.recommend({**SURVEY, "_design": {"documents": []}}, "gpu", stand_alone, 500000)
    assert not stand_alone[0]["recommended"]


def test_goal_ranking_exposes_each_verified_spec_source_and_constrains_model_keys(monkeypatch):
    import json
    import secrets

    public_url = "https://example.test/manufacturer/spec"
    row = {
        "part_id": 42,
        "name": "가상 보드",
        "current_price": 300000,
        "specs": {"memory_slots": 4, "memory_slots_source_url": public_url},
    }
    source = {"chunk_key": "test-goal", "url": public_url}
    assessment = {
        "code": "DESIGN_GOAL",
        "message": "목표 구성에 필요한 슬롯 확인",
        "sources": [source],
    }
    options = [{"part": row, "recommended": False, "validation": {"checks": [assessment]}}]
    monkeypatch.setattr(designer, "documents", lambda _: [])
    monkeypatch.setenv("BUILDWISE_CONSULTATION_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", secrets.token_hex(8))

    def respond(_key, payload):
        request = json.loads(payload["input"])
        opt = request["options"][0]
        assert opt["index"] == 0
        assert opt["specs"] == {"memory_slots": 4}
        key, goal_key = opt["evidence_keys"]
        assert goal_key == source["chunk_key"]
        assert opt["verified_goal"] == assessment["message"]
        assert request["documents"][0]["url"] == public_url
        props = payload["text"]["format"]["schema"]["properties"]
        assert props["index"]["anyOf"][0]["enum"] == [0]
        assert set(props["citations"]["items"]["enum"]) == {key, goal_key}
        assert props["spec_fields"]["items"]["enum"] == ["memory_slots"]
        answer = {
            "index": 0,
            "reason": "제조사 자료에서 슬롯 네 개 확인",
            "citations": [key],
            "spec_fields": ["memory_slots"],
        }
        return {
            "status": "completed",
            "output": [
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(answer)}],
                }
            ],
        }

    monkeypatch.setattr(designer.advisor, "_request_openai", respond)
    designer.recommend({**SURVEY, "_design": {"documents": []}}, "motherboard", options, 350000)
    assert options[0]["validation"]["checks"][-1]["sources"][0]["url"] == public_url


@pytest.mark.parametrize("verified", [True, False])
def test_winner_with_another_cards_spec_is_rechecked_before_selection(verified, monkeypatch):
    doc = {"chunk_key": "game-profile", "url": "https://example.test/profile"}
    monkeypatch.setattr(designer, "documents", lambda _: [doc])
    options = [
        {
            "part": {"part_id": i, "name": f"가상 GPU {i}", "current_price": 100, "specs": specs},
            "validation": {"checks": []},
            "recommended": False,
        }
        for i, specs in enumerate(({"memory_type": "GDDR6"}, {"vram_gb": 16}))
    ]
    turns = []

    def pick(schema, _, data):
        turns.append([o["index"] for o in data["options"]])
        return schema(
            index=1 if len(turns) == 1 or verified else None,
            citations=[doc["chunk_key"]],
            spec_fields=["memory_type" if len(turns) == 1 else "vram_gb"],
            reason="가상 게임 사양과 대조",
        )

    monkeypatch.setattr(designer, "generate", pick)
    designer.recommend(SURVEY | {"_design": {}}, "gpu", options, 300)
    assert turns == [[0, 1], [1]]
    assert [o["part"]["part_id"] for o in options if o["recommended"]] == ([1] if verified else [])


def test_requested_intel_build_and_shortlist_replies(shop, monkeypatch):
    note = "예산은 400만원정도 있는데 고성능게음을 하고 싶어. 컴퓨터 알맞게 추천해줘. 그리고 난 인텔을 쓰고싶어"
    survey = {**SURVEY, "budget": 4000000, "problemNote": note}
    cpus = [p for p in shop.parts if p["category"] == "cpu"]
    cpus[0]["brand"] = "Intel"
    service.plan(survey)
    assert survey["_design"]["cpu_brand"] == "Intel"
    details = {}
    result = service.candidates(
        dict(survey=survey, selected={}, category="cpu", budget=550440), explanation=details
    )
    assert [r["part"]["brand"] for r in result["passed"]] == ["Intel"]
    assert designer.below_minimum(survey, cpus[1])
    repeated = service.chat("난 인텔만 하고싶다고 했잖아", survey, {}, [], {"cpu": details})
    assert "_conditions" not in repeated and "Intel" in repeated["text"]
    reply = service.chat("왜 후보를 안보여줘", survey, {}, [], {"cpu": details})
    assert cpus[0]["name"] in reply["text"] and "한도" in reply["text"]
    assert "총" not in reply["text"] and not reply["sources"]
    monkeypatch.setattr(
        service,
        "_chat",
        lambda *args: {
            "text": "인텔 CPU와 Radeon 외장 그래픽카드가 들어가고 총 550440원이에요.",
            "sources": [{"title": "가상 무관 자료"}],
        },
    )
    reply = service.chat("지금 구성은?", survey, {}, [], {"cpu": details})
    assert "선택한 구매 부품이 없" in reply["text"] and not reply["sources"]
    assert "4,000,000" in reply["text"] and "Radeon" not in reply["text"]
    preview = {"mode": "replacement", "budget": 500000, "_preview": True}
    reply = service.chat("아직 설문 중인데 지금 구성은?", preview, {}, [])
    assert "선택한 구매 부품이 없" in reply["text"] and "500,000" in reply["text"]
    assert not reply["sources"]


def test_office_integrated_build_rechecks_display_and_issues_seven_items(shop):
    # 가상 가격·재고에 제조사 자료의 상품 식별자와 규격을 연결한다.
    rows = {r["id"]: r for r in shop.parts}
    cpu, board, ram = (rows[BUILD[role]] for role in ("cpu", "motherboard", "ram"))
    cpu.update(RYZEN_7600)
    cpu["specs"].update(graphics="Radeon", socket="AM5", cpu_family="Ryzen 7000")
    board.update(
        source_key="verified-motherboard-d8cfb60d9f7e8efd", model_number="PRIME B840-PLUS WIFI"
    )
    board["specs"].update(
        socket="AM5", pcie_x16_slots=1, pcie_x16_slots_source_url="https://example.test/pcie"
    )
    rows[601]["specs"]["sockets"] = ["AM5"]
    ram.update(brand="Kingston", model_number="KF552C40BBK2-32")
    ram["specs"].update(module_capacity_gb=16, manufacturer_part_number=ram["model_number"])
    support = next(c for c in shop.compatibility if c["part_a_id"] == 201 and c["part_b_id"] == 101)
    support.update(
        conditions={"cpu_family": "Ryzen 7000", "validated_pcb": "ALL"},
        source_url="https://www.asus.com/supportonly/prime%20b840-plus%20wifi/helpdesk_cpu/",
    )
    shop.compatibility.extend(
        service.reviewed_documents.memory_records([cpu, board, ram], shop.compatibility)
    )
    survey = {**SURVEY, "purposes": ["other"], "problemNote": "내장 그래픽만 사용"}
    plan = service.plan(survey)
    assert "gpu" not in plan["steps"] and plan["allocations"]["gpu"] == 0
    assert sum(plan["allocations"].values()) == survey["budget"]
    selected = {k: v for k, v in BUILD.items() if k != "gpu"}
    draft = service.quote(survey, selected)
    assert len(draft["items"]) == 7
    assert draft["total_amount"] == sum(rows[i]["price"] for i in selected.values())
    assert draft["validation"]["workflow_status"] == "completed"
    checks = {c["code"]: c for c in draft["validation"]["checks"]}
    assert checks["PSU_CAPACITY"]["status"] == "PASS"
    assert len(checks["GPU_BOARD"]["sources"]) >= 2
    assert all(s["url"] != "https://example.test/pcie" for s in checks["GPU_BOARD"]["sources"])
    with pytest.raises(InputError, match="이번 상담"):
        service.quote(survey, BUILD)
    for row, key in ((cpu, "source_key"), (board, "model_number"), (cpu["specs"], "graphics")):
        saved = row.pop(key)
        with pytest.raises(InputError):
            service.quote(survey, selected)
        row[key] = saved
    with pytest.raises(InputError, match="사무용"):
        service.plan({**survey, "purposes": ["gaming"]})
    ordinary = {**survey, "problemNote": ""}
    assert "gpu" in service.plan(ordinary)["steps"]
    with pytest.raises(InputError, match="GPU"):
        service.quote(ordinary, selected)


def test_read_only_prices_and_allocation_without_inference(shop, monkeypatch):
    monkeypatch.setattr(intent, "v12_enabled", lambda: True)
    monkeypatch.setattr(intent, "predict", Mock(side_effect=AssertionError))
    parts = {"cpu": 101, "gpu": 402}
    for q in ["담은 것 소계와 예산 차이를 알려 줘", "견적 총액이랑 남은 예산을 계산해줘"]:
        result = service.chat(q, SURVEY, parts, [])
        assert result["text"] == service.quote_answers.progress_answer(
            service._quote_progress(SURVEY, parts)
        )
    answer = service.chat("CPU랑 GPU 중 더 비싼 건 뭐야? 단가도 알려줘.", SURVEY, parts, [])
    assert "350,000원" in answer["text"] and "그래픽" in answer["text"]
    assert (
        "180,000원"
        in service.chat("GPU와 CPU에 각각 77만원과 25만원을 쓸 때 얼마가 남아?", SURVEY, {}, [])[
            "text"
        ]
    )
    assert (
        "50,000원 초과"
        in service.chat(
            "프로세서 35만원, GPU 90만원, 본체 한도는 120만원. 차액은?", SURVEY, {}, []
        )["text"]
    )
    change = service.chat(
        "전체 예산 197만원으로 수정해줘",
        None,
        {},
        [],
        previous={"budget_krw": 1000000, "uses": ["게임"]},
    )
    assert change["_conditions"] == {"budget_krw": 1970000, "uses": ["게임"]}


@pytest.mark.parametrize(
    "q",
    [
        "잔액은 얼마나 돼? 견적에서 GPU 성능을 올리고 싶어.",
        "CPU와 GPU 중 저렴한 후보를 추천해 줘",
        "지금 견적 잔액으로 더 비싼 GPU로 바꿔줘",
        "CPU를 교체하면 견적 잔액은?",
        "총예산 120만원으로 바꿔줄 수 있나요?",
        "원래 전체 예산은 200만원이었어.",
    ],
)
def test_read_only_price_guard(q):
    assert not service.quote_answers.current_balance_request(q)
    assert not service.quote_answers.selected_price_order(q, {"gpu": 402, "cpu": 101})
    assert not service.quote_answers.changed_total(q)


def test_current_budget_recall_after_excluding_old_value(monkeypatch):
    monkeypatch.setattr(intent, "predict", Mock(return_value=Mock(intent="recall", plan=None)))
    monkeypatch.setattr(service, "_chat", Mock(side_effect=AssertionError))
    for question in (
        "처음 말고 바뀐 본체 예산이 궁금해요.",
        "이전 예산 말고 현재 전체 예산을 알려줘",
    ):
        answer = service.chat(question, None, {}, [], previous={"budget_krw": 1460000})
        assert "1,460,000원" in answer["text"]
    for q in (
        "본체 예산 말고 GPU 예산이 얼마야?",
        "처음 말고 바뀐 예산이 130만원이면?",
        "이전 말고 지금 예산을 바꾸지 마",
    ):
        assert not service.quote_answers.asks_total_budget(q)


def test_cpu_support_uses_specific_check_without_board_name():
    checks = [
        {"check_type": "MISSING", "result": "UNKNOWN", "reason": "RAM 필요"},
        {"check_type": "CPU_SUPPORT", "result": "CONDITIONAL", "reason": "BIOS 확인 필요"},
    ]
    parts = {"cpu": {}, "motherboard": {}}
    for question in ("이 조합에서 CPU 지원이 확인됐나요?", "현재 구성의 프로세서 지원 여부는?"):
        answer = service._compatibility_answer(question, checks, parts)
        assert "조건부 지원" in answer["text"] and "RAM" not in answer["text"]
    assert not service._asks_cpu_support("이 조합에서 CPU 쿨러와 메모리 지원 여부는?")
    assert not service._asks_cpu_support("이 CPU의 가상화 지원이 확인됐나요?")


def test_board_change_question_does_not_apply_a_change(shop, monkeypatch):
    monkeypatch.setattr(intent, "v12_enabled", lambda: True)
    monkeypatch.setattr(intent, "predict", Mock(side_effect=AssertionError))
    parts = {"cpu": 101, "motherboard": 201}
    monkeypatch.setattr(
        service,
        "_raw_checks",
        lambda *_: [
            {"check_type": "CPU_SUPPORT", "result": "CONDITIONAL", "reason": "BIOS 확인 필요"}
        ],
    )
    q = "이 프로세서를 쓰려면 보드를 바꿔야 하나요?"
    answer = service.chat(q, SURVEY, parts, [])
    assert "조건부 지원" in answer["text"] and not answer.get("action")
    assert "_conditions" not in answer
    for q in ("CPU에 맞는 메인보드로 바꿔 줘", "이 CPU를 쓰려면 보드를 교체해야 하나요? 교체해줘"):
        assert service._selected_answer(q, SURVEY, parts) is None
