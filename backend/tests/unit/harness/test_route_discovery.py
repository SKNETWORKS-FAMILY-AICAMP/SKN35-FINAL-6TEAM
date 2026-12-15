"""API 계약 수집기의 라우트·OpenAPI 병합 규칙을 검증합니다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.discover import (
    discover_api_contract,
    discover_declared_routes,
    discover_environment_contract,
    discover_openapi_contract,
    load_baseline,
)


def write_json(path: Path, document: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def test_module_string_constant_prefix_is_resolved(tmp_path: Path) -> None:
    source_path = tmp_path / "backend" / "app" / "api.py"
    source_path.parent.mkdir(parents=True)
    source_path.write_text(
        "\n".join(
            [
                "from fastapi import APIRouter",
                "",
                'PREFIX = "/api/example"',
                "router = APIRouter(prefix=PREFIX)",
                "",
                '@router.post("/sessions")',
                "def create_session() -> None:",
                "    return None",
            ]
        ),
        encoding="utf-8",
    )

    routes = discover_declared_routes(tmp_path, [source_path])

    assert [route["key"] for route in routes] == ["POST /api/example/sessions"]


def test_pc_consult_openapi_is_merged_with_primary_contract(tmp_path: Path) -> None:
    write_json(
        tmp_path / "contracts" / "openapi.json",
        {
            "paths": {"/health": {"get": {"responses": {"200": {}}}}},
            "components": {"schemas": {"Shared": {"type": "string"}}},
        },
    )
    write_json(
        tmp_path / "contracts" / "pc-consult.openapi.json",
        {
            "paths": {"/api/pc-consult/sessions": {"post": {"responses": {"200": {}}}}},
            "components": {"schemas": {"Shared": {"type": "object"}}},
        },
    )

    contract = discover_openapi_contract(tmp_path)

    assert [item["key"] for item in contract["operations"]] == [
        "GET /health",
        "POST /api/pc-consult/sessions",
    ]
    assert [item["key"] for item in contract["schemas"]] == [
        "Shared",
        "pc-consult::Shared",
    ]
    assert contract["error"] is None


@pytest.mark.parametrize(
    "prefix,alias",
    [
        ("/api/pc-admin", "PREFIX"),
        ("/api/interior-admin", "PREFIX"),
        ("/api/pc-admin", "ADMIN_PREFIX"),
    ],
)
def test_imported_literal_prefix_is_resolved_without_executing_module(tmp_path, prefix, alias):
    api = tmp_path / "backend/app/api"
    api.mkdir(parents=True)
    (api / "base.py").write_text(
        f'PREFIX = "{prefix}"\nraise RuntimeError("must never execute imported source")\n',
        encoding="utf-8",
    )
    route = api / "ops.py"
    route.write_text(
        f"from app.api.base import PREFIX as {alias}\n"
        f"router = APIRouter(prefix={alias})\n"
        '@router.get("/catalog/health")\ndef health(): pass\n',
        encoding="utf-8",
    )
    routes = discover_declared_routes(tmp_path, [route])
    assert [item["key"] for item in routes] == [f"GET {prefix}/catalog/health"]


def test_imported_prefix_matches_spec_and_a_changed_route_is_still_detected(tmp_path: Path) -> None:
    api = tmp_path / "backend/app/api"
    api.mkdir(parents=True)
    shared, ops = api / "admin.py", api / "ops.py"
    shared.write_text('PREFIX = "/api/admin"\n', encoding="utf-8")
    ops.write_text(
        "from app.api.admin import PREFIX as ADMIN_PREFIX\n"
        "router = APIRouter(prefix=ADMIN_PREFIX)\n"
        '@router.get("/health")\ndef health(): pass\n',
        encoding="utf-8",
    )
    write_json(tmp_path / "contracts/openapi.json", {"paths": {"/api/admin/health": {"get": {}}}})
    files = [ops, shared]
    assert discover_api_contract(tmp_path, files)["synchronization"] == {
        "missingFromOpenApi": [],
        "missingFromSource": [],
    }
    shared.write_text('PREFIX = "/api/other"\n', encoding="utf-8")
    assert discover_api_contract(tmp_path, files)["synchronization"] == {
        "missingFromOpenApi": ["GET /api/other/health"],
        "missingFromSource": ["GET /api/admin/health"],
    }


def test_environment_assignment_does_not_require_external_input(tmp_path: Path) -> None:
    script = tmp_path / "scripts/example.py"
    script.parent.mkdir()
    script.write_text(
        'import os\nos.environ["ASSIGNED"] = "localhost"\nvalue = os.environ["REQUIRED"]\n'
        'os.environ["APPENDED"] += "extra"\n',
        encoding="utf-8",
    )
    report = discover_environment_contract(tmp_path, [script])
    assert [(v["name"], v["required"]) for v in report["variables"]] == [
        ("APPENDED", True),
        ("REQUIRED", True),
    ]


def test_bundled_inventory_baseline_is_portable_and_not_rewritten(tmp_path: Path) -> None:
    root = tmp_path / "another-checkout"
    path = root / "backend/tests/unit/inventory_baseline.json"
    baseline = {"schemaVersion": 2, "projectRoot": "other-checkout", "items": []}
    write_json(path, baseline)
    before = path.read_bytes()

    assert load_baseline(path, root) == baseline
    assert path.read_bytes() == before
