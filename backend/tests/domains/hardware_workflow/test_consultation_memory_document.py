import pytest

from tests.domains.hardware_workflow.cpu_example import RYZEN_7600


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
