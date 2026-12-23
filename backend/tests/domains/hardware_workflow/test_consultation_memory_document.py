import pytest

from app.domains.hardware.pc_consultation import parts_db, reviewed_documents, service
from tests.domains.hardware_workflow.cpu_example import RYZEN_7600


@pytest.fixture
def default_build():
    # Synthetic shop identifiers. The model numbers are from the reviewed manuals.
    board = dict(
        id=1,
        category="motherboard",
        name="테스트 보드",
        model_number="PRIME B650M-R",
        source_key="verified-motherboard-35d749467cf4dcb9",
        specs=dict(
            socket="AM5", ram_type="DDR5", ram_form_factor="DIMM", ram_max_gb=96, memory_slots=2
        ),
    )
    ram = dict(
        id=2,
        category="ram",
        brand="Kingston",
        name="테스트 RAM",
        model_number="KF552C40BB-16",
        specs=dict(
            ram_type="DDR5",
            ram_form_factor="DIMM",
            modules_per_item=1,
            module_capacity_gb=16,
            capacity_gb=16,
            speed_mtps=5200,
            manufacturer_part_number="KF552C40BB-16",
        ),
    )
    cpu_catalog_id = "amd-ryzen-5-8400f"
    cpu = dict(
        id=3,
        category="cpu",
        name="테스트 CPU",
        model_number="Ryzen 5 8400F",
        source_key=cpu_catalog_id,
        specs=dict(socket="AM5", cpu_family="Ryzen 8000"),
    )
    support = dict(
        compatibility_id=4,
        check_type="CPU_SUPPORT",
        part_a_id=1,
        part_b_id=3,
        support_status="SUPPORTED",
        bios_scope="ALL",
        conditions={"validated_pcb": "ALL", "cpu_family": "Ryzen 8000"},
        source_url="https://www.asus.com/supportonly/prime%20b650m-r/helpdesk_cpu/",
    )
    parts = [board, ram, cpu]
    return parts_db.CatalogSnapshot(parts, [support, *reviewed_documents.memory_records(parts, [])])


def memory_check(build, **changes):
    survey = {"mode": "new", "_design": {"default_memory": True}, **changes}
    rows = {p["category"]: p for p in build.parts}
    checks = service._raw_checks(survey, rows, build)
    return next(c for c in checks if c["check_type"] == "RAM_QVL")


def test_stock_memory_combines_board_kit_cpu_and_bios_evidence(default_build):
    check = memory_check(default_build)
    assert check["result"] == "PASS"
    assert "4800" in check["reason"] and "5200" in check["reason"]
    assert {s["chunk_key"] for s in check["sources"]} == {
        "ASUS:QVL:PRIME-B650M-R:8000",
        "DB-COMPAT-4",
        "KINGSTON:JEDEC:KF552C40BB-16",
        "ASUS:SPD:PRIME-B650M-R",
        "AMD:MEMORY:Ryzen-5-8400F",
    }
    assert service._memory_support(service._result([check])["checks"]) == check["sources"]
    assert memory_check(default_build, mode="replacement")["result"] == "CONDITIONAL"
    assert memory_check(default_build, problemNote="XMP로 5200 적용")["result"] == "CONDITIONAL"
    assert memory_check(default_build, _preferences={"ram": "DDR5-5200"})["result"] == "CONDITIONAL"
    assert (
        memory_check(default_build, _history=[{"role": "user", "content": "램 오버할래"}])["result"]
        == "CONDITIONAL"
    )
    assert memory_check(default_build, problemNote="QHD 게임")["result"] == "PASS"
    assert memory_check(default_build, _preferences={"ram": "16GB"})["result"] == "PASS"
    assert memory_check(default_build, problemNote="RAM 5,200 MT/s 유지")["result"] == "CONDITIONAL"


@pytest.mark.parametrize(
    "change",
    [
        {"bios_scope": "NOT_SPECIFIED"},
        {"bios_scope": "MIN_VERSION", "min_bios_version": "2321"},
        {"support_status": "UNSUPPORTED"},
        {"source_url": ""},
        {"source_url": "https://example.org/other"},
        {"conditions": {"cpu_family": "Ryzen 8000", "validated_pcb": "1.1"}},
    ],
)
def test_generic_or_restricted_cpu_support_cannot_clear_qvl(default_build, change):
    default_build.compatibility[0].update(change)
    assert memory_check(default_build)["result"] == "CONDITIONAL"


def test_memory_evidence_follows_the_reviewed_manufacturer_and_socket(default_build, monkeypatch):
    board, kit, cpu = default_build.parts
    support, qvl, *_ = default_build.compatibility
    # 가상 제조사의 자료로 바꿔도 해당 출처와 상품 사양이 함께 일치해야 한다.
    fixture = next(
        t for t in reviewed_documents.memory_tables() if t["chunk_key"] == qvl["chunk_key"]
    )
    table = dict(fixture, chunk_key="fixture-qvl", source_url="https://example.org/ram")
    monkeypatch.setattr(reviewed_documents, "memory_tables", lambda: [table])
    specs = reviewed_documents._memory_specs()
    monkeypatch.setitem(specs[kit["model_number"]], "publisher", "테스트 제조사")
    assert not list(reviewed_documents.memory_records(default_build.parts, []))
    kit["brand"] = "테스트 제조사"
    default_build.compatibility = [
        support,
        *reviewed_documents.memory_records(default_build.parts, []),
    ]
    assert memory_check(default_build)["result"] != "PASS"
    support["source_url"] = "https://example.org/cpu"
    monkeypatch.setitem(specs[board["model_number"]], "socket", "fixture-socket")
    assert memory_check(default_build)["result"] != "PASS"
    board["specs"]["socket"] = cpu["specs"]["socket"] = "fixture-socket"
    assert memory_check(default_build)["result"] == "PASS"


def test_reviewed_kit_matches_board_manual_and_module_datasheet():
    specs = reviewed_documents._memory_specs()
    for table in reviewed_documents.memory_tables():
        manual = specs[table["model"]]
        assert table["board_key"] == manual["board_key"]
        if fit := manual.get("fit"):
            assert fit["source_key"] == manual["board_key"]
            assert fit["match_model"] == manual["model"]
            assert fit["specs"]["socket"] == manual["socket"]
        for kit in table["kits"]:
            module = specs[kit["model_number"]]
            for field in ("modules_per_item", "module_capacity_gb", "speed_mtps"):
                assert kit[field] == module[field]
            count = kit["modules_per_item"]
            assert len(set(manual["spd_slots"][:count])) == count


def test_manual_requires_matching_slot_count_and_position(default_build, monkeypatch):
    board, *_ = default_build.parts
    manual = reviewed_documents._memory_specs()[board["model_number"]]
    monkeypatch.setitem(manual, "fit", {"specs": {"memory_slots": 4}})
    assert memory_check(default_build)["result"] == "CONDITIONAL"
    board["specs"]["memory_slots"] = 4
    assert memory_check(default_build)["result"] == "PASS"
    monkeypatch.setitem(manual, "spd_slots", [])
    assert memory_check(default_build)["result"] == "CONDITIONAL"


def test_cached_qvl_cannot_cover_another_kit_cpu_or_board(default_build):
    board, kit, cpu = default_build.parts
    for p, field, value in (
        (board, "source_key", "other"),
        (cpu, "source_key", "other"),
        (cpu, "model_number", "Ryzen 5 8400F V2"),
        (kit["specs"], "manufacturer_part_number", "KF552C40BB-16-V2"),
        (kit["specs"], "speed_mtps", 5600),
        (kit["specs"], "modules_per_item", 2),
    ):
        original = p[field]
        p[field] = value
        assert memory_check(default_build)["result"] != "PASS"
        p[field] = original
    kit["specs"]["jedec_mtps"] = 5200
    assert memory_check(default_build)["result"] == "CONDITIONAL"
    default_build.compatibility = default_build.compatibility[:1]
    assert memory_check(default_build)["result"] == "UNKNOWN"


@pytest.fixture
def selected():
    return {
        "motherboard": {"specs": {"ram_form_factor": "DIMM"}},
        "ram": {
            "brand": "Crucial",
            "name": "Crucial CT32G48C40U5 32 GB",
            "model_number": None,
            "specs": {
                "capacity_gb": 32,
                "modules_per_item": 1,
                "speed_mtps": 4800,
                "ram_type": "DDR5",
            },
        },
    }


@pytest.mark.parametrize(
    ("slot", "result"), [("DIMM", "PASS"), ("SO-DIMM", "FAIL"), (None, "UNKNOWN")]
)
def test_compares_only_module_shape_with_known_board_slot(selected, slot, result, validate_parts):
    selected["motherboard"]["specs"]["ram_form_factor"] = slot
    selected["ram"]["specs"]["ram_form_factor"] = "DIMM"
    checks = validate_parts(selected)
    assert checks["RAM_FORM_FACTOR"]["result"] == result
    assert not checks["RAM_FORM_FACTOR"].get("sources")
    qvl = checks["RAM_QVL"]
    assert (qvl["check_type"], qvl["result"]) == ("RAM_QVL", "UNKNOWN")
    assert qvl["compatibility_ids"] == qvl["sources"] == []


@pytest.mark.parametrize(
    "changes",
    [
        {"model_number": "CT32G48C40S5"},
        {"name": "Crucial CT32G48C40U5T 32 GB"},
        {"name": "Crucial CB16GU4800"},
        {"brand": "Another"},
        {"specs": {"capacity_gb": 16}},
    ],
)
def test_different_or_conflicting_product_keeps_unknown(selected, changes, validate_parts):
    selected["ram"].update(changes)
    shape = validate_parts(selected)["RAM_FORM_FACTOR"]
    assert (shape["check_type"], shape["result"]) == ("RAM_FORM_FACTOR", "UNKNOWN")
    assert shape["compatibility_ids"] == shape["sources"] == []


@pytest.fixture
def qvl_selection(selected):
    selected["motherboard"].update(
        source_key="mb-asus-tuf-gaming-b850-plus-wifi",
        brand="ASUS",
        model_number="TUF GAMING B850-PLUS WIFI",
    )
    selected["cpu"] = {
        **RYZEN_7600,
        "specs": {"cpu_family": "Ryzen 7000"},
    }
    return selected


@pytest.fixture
def qvl_evidence():
    return {
        "compatibility_id": 3,
        "check_type": "MEMORY_QVL",
        "part_a_id": 1,
        "part_b_id": 2,
        "conditions": {"kits": 1, "cpu_family": "Ryzen 7000"},
        "support_status": "CONDITIONAL",
        "source_url": "https://example.test/tested-kit",
    }


def test_qvl_evidence_requires_the_catalog_pair_and_processor_family(
    qvl_selection, qvl_evidence, validate_parts
):
    check = validate_parts(qvl_selection, [qvl_evidence])["RAM_QVL"]
    assert check["result"] == "CONDITIONAL"
    assert check["sources"][0]["url"] == qvl_evidence["source_url"]
    for changed in ({"part_b_id": 99}, {"conditions": {"kits": 1, "cpu_family": "other"}}):
        qvl = validate_parts(qvl_selection, [qvl_evidence | changed])["RAM_QVL"]
        assert qvl["result"] == "UNKNOWN"
        assert qvl["compatibility_ids"] == qvl["sources"] == []


@pytest.mark.parametrize(
    ("role", "change"),
    [
        ("ram", {"model_number": "CT32G48C40U5.M16B1"}),
        ("ram", {"name": "Crucial CT32G48C40U5.M16B1 32 GB"}),
        (
            "ram",
            {
                "specs": {
                    "ram_type": "DDR5",
                    "capacity_gb": 32,
                    "modules_per_item": 2,
                    "speed_mtps": 4800,
                }
            },
        ),
        ("motherboard", {"model_number": "TUF GAMING B850M-PLUS WIFI"}),
        ("cpu", {"model_number": "Ryzen 5 8600G", "specs": {"cpu_family": "Ryzen 8000"}}),
    ],
)
def test_qvl_scope_does_not_transfer_to_other_parts(
    qvl_selection, role, change, qvl_evidence, validate_parts
):
    original = validate_parts(qvl_selection, [qvl_evidence])["RAM_QVL"]
    assert original["result"] == "CONDITIONAL"
    assert original["compatibility_ids"] == [qvl_evidence["compatibility_id"]]

    qvl_selection[role].update(change)
    # The alternate RAM kit or board is a different catalog entry, not an alias.
    if role != "cpu":
        qvl_selection[role]["id"] = 99
    qvl = validate_parts(qvl_selection, [qvl_evidence])["RAM_QVL"]
    assert (qvl["check_type"], qvl["result"]) == ("RAM_QVL", "UNKNOWN")
    assert qvl["compatibility_ids"] == qvl["sources"] == []


def test_qvl_cannot_override_an_explicit_other_verdict(qvl_selection, validate_parts):
    conflict = {
        "compatibility_id": 4,
        "check_type": "KNOWN_CONFLICT",
        "support_status": "UNSUPPORTED",
        "part_a_id": 1,
        "part_b_id": 2,
    }
    assert validate_parts(qvl_selection, [conflict])["KNOWN_CONFLICT"]["result"] == "FAIL"


@pytest.mark.parametrize("model", [None, "CT32G48C40U5.M16A1"], ids=["base", "revision"])
def test_kit_source_and_family(qvl_selection, qvl_evidence, validate_parts, model):
    qvl_selection["ram"]["model_number"] = model
    check = validate_parts(qvl_selection, [qvl_evidence])["RAM_QVL"]
    assert check["result"] == "CONDITIONAL"
    assert check["compatibility_ids"] == [3]
    assert check["sources"][0]["url"] == qvl_evidence["source_url"]
    qvl_selection["cpu"]["specs"]["cpu_family"] = "Ryzen 8000"
    other = validate_parts(qvl_selection, [qvl_evidence])["RAM_QVL"]
    assert other["result"] == "UNKNOWN" and not other["sources"]
