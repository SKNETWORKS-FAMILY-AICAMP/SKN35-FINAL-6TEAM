"""Opt-in regression for missing storage_ports with a source URL (ALL-0654, ALL-0657)."""

import pytest

from tests.domains.hardware_workflow.test_consultation_fit_documents import assembly


@pytest.mark.parametrize("key", ["mb-b650-tomahawk", "mb-asus-tuf-gaming-b850-plus-wifi"])
def test_source_url_without_port_data(key, validate_parts):
    parts = assembly(board_key=key)
    spec = parts["motherboard"]["specs"]
    spec["storage_ports_source_url"] = "https://example.test/" + key
    assert validate_parts(parts)["STORAGE_INTERFACE"]["result"] == "UNKNOWN"
