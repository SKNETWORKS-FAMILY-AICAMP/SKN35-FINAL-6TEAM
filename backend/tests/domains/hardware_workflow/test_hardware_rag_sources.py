"""Verify extended hardware RAG sources (staging + reviewed fit/power/GPU tables)."""

import json

from app.core.config import REPO_ROOT
from app.domains.hardware.pc_consultation import advisor
from app.domains.hardware.rag_sources import (
    hardware_corpus_summary,
    load_extended_hardware_points,
    load_fit_spec_points,
    load_gpu_power_points,
    load_power_spec_points,
    load_staging_points,
)
from app.rag.chunker import estimate_tokens
from app.rag.search import search


def test_extended_hardware_corpus_counts_provenance_and_token_limits():
    summary = hardware_corpus_summary()
    assert summary["staging_total"] == 38
    assert summary["staging_verified"] == 34
    assert summary["fit_specs"] == 2033
    assert summary["power_specs"] == 940
    assert summary["gpu_power_references"] == 130
    assert summary["extended_total"] == 3141
    assert summary["extended_verified"] == 3137

    points = load_extended_hardware_points()
    assert len({p.id for p in points}) == len(points) == 3141
    assert len({p.payload["chunk_key"] for p in points}) == 3141
    assert all(p.payload["source_url"].startswith("https://") for p in points)
    assert all(p.payload["domain"] == "hardware" for p in points)
    assert all(p.payload["visibility"] == "public" for p in points)
    assert all(estimate_tokens(p.payload["chunk_text"]) <= 128 for p in points)


def test_staging_preserves_unverified_derived_fit_status():
    staging = load_staging_points()
    unverified = [p for p in staging if p.payload["verification_status"] != "verified"]
    assert len(unverified) == 4
    assert all(p.payload["verification_status"] == "unverified" for p in unverified)
    assert all(p.payload["document_type"] == "derived_fit" for p in unverified)


def test_reviewed_fit_power_and_gpu_specs_are_searchable():
    fit_hits = search(
        load_fit_spec_points(),
        "NZXT H5 Flow (2024) 최대 GPU 길이 쿨러 높이",
        filters={"verification_status": "verified"},
        limit=3,
    )
    assert fit_hits
    assert "410mm" in fit_hits[0].point.payload["chunk_text"]
    assert "170mm" in fit_hits[0].point.payload["chunk_text"]

    power_hits = search(
        load_power_spec_points(),
        "Intel Core i3-12100 최대 전력",
        filters={"verification_status": "verified"},
        limit=3,
    )
    assert power_hits
    assert "89W" in power_hits[0].point.payload["chunk_text"]

    gpu_hits = search(
        load_gpu_power_points(),
        "Arc A770 소비전력",
        filters={"verification_status": "verified"},
        limit=3,
    )
    assert gpu_hits
    assert "Arc A770" in gpu_hits[0].point.payload["chunk_text"]


def test_advisor_retrieves_extended_verified_specs_and_blocks_unverified(monkeypatch):
    advisor._start_index.cache_clear()
    # Keep dense builder idle so this test exercises the full verified corpus deterministically.
    monkeypatch.setattr(advisor, "_build_index", lambda points: (points, None, None))
    try:
        points, _, _ = advisor._index()
        platforms = {
            p.payload["chunk_key"]
            for p in points
            if p.payload["chunk_key"].startswith("PCREF:PLATFORM:")
        }
        assert platforms == {
            f"PCREF:PLATFORM:{key}" for key in ("AM5", "AM4", "LGA1700", "RADEON_INTEL")
        }
        cooling_keys = {
            f"NOCTUA:CPU:amd-ryzen-{model}"
            for model in (
                "5-8400f",
                "5-8500g",
                "5-9600x",
                "7-9700x",
                "9-9900x",
                "7-9800x3d",
                "5-7600",
                "5-7600x",
                "7-7800x3d",
            )
        }
        cooling_keys.update(
            {"NOCTUA:CPU:intel-core-ultra-5-225f", "NOCTUA:CPU:intel-core-ultra-7-265k"}
        )
        cooling = [p.payload for p in points if p.payload["chunk_key"] in cooling_keys]
        assert {p["chunk_key"] for p in cooling} == cooling_keys
        assert len(cooling) == len(cooling_keys)
        for p in cooling:
            assert p["source_url"].endswith("/cpus/" + p["chunk_key"].split(":")[-1])
            assert len(bytes.fromhex(p["metadata"]["source_sha256"])) == 32
        support_keys = {
            "ASUS:PRIME-B650M-R:SLOTS",
            "MONTECH:APX-650W:ATX",
            "ZOTAC:ZT-A30600E-10M:FIT",
            "MSI:GT1030-4GD4-LP-OC:DISPLAY",
            "ASUS:SPD:PRIME-B650M-R",
            "ASUS:SPD:TUF-GAMING-B850-PLUS-WIFI",
            *(
                f"KINGSTON:JEDEC:{part}"
                for part in (
                    "KF552C40BB-16",
                    "KF552C40BBK2-32",
                    "KF556C36BBE-16",
                    "KF556C36BBEK2-32",
                )
            ),
            *(
                f"AMD:MEMORY:Ryzen-{cpu}"
                for cpu in (
                    "5-7600",
                    "5-7600X",
                    "7-7700X",
                    "7-7800X3D",
                    "9-7900X",
                    "5-8400F",
                    "5-8500G",
                    "5-9600X",
                    "7-9700X",
                    "7-9800X3D",
                    "9-9900X",
                )
            ),
            *(f"ASUS:QVL:PRIME-B650M-R:{series}" for series in (8000, 9000)),
            *(f"ASUS:QVL:TUF-GAMING-B850-PLUS-WIFI:{series}" for series in (7000, 8000, 9000)),
        }
        boards = json.loads(
            (REPO_ROOT / "data/rag/consultation/board_memory.json").read_text(encoding="utf-8")
        )
        board_keys = {row["chunk_key"] for row in boards}
        assert len(board_keys) == len(boards) > 0
        assert board_keys.isdisjoint(support_keys)
        support_keys.update(board_keys)
        support = [p.payload for p in points if p.payload["chunk_key"] in support_keys]
        assert {p["chunk_key"] for p in support} == support_keys
        assert len(support) == len(support_keys)
        for p in support:
            assert p["source_url"].startswith("https://")
            assert len(bytes.fromhex(p["metadata"]["source_sha256"])) == 32
        assert len(points) - len(cooling) - len(support) == 85 + 14 + 3141 + len(platforms)

        _, nzxt_sources = advisor._retrieve("NZXT H5 Flow (2024) 최대 GPU 길이가 몇 mm인가요?", {})
        assert any(
            s["chunk_key"].startswith("HWFIT:")
            and "NZXT H5 Flow" in s["text"]
            and "410mm" in s["text"]
            for s in nzxt_sources
        )
        assert all(s["url"].startswith("https://") for s in nzxt_sources)

        _, gn_sources = advisor._retrieve("RTX 5070 FE 사이버펑크 2077 1440p Ultra 실측", {})
        assert any(s["chunk_key"] == "BW20261119FIT:CHK-FIT-007" for s in gn_sources)

        # Unverified derived_fit staging chunks must never surface under _VERIFIED filter.
        _, fit_sources = advisor._retrieve(
            "North Mesh RTX 4080 SUPER VENTUS Liquid Freezer III 240", {}
        )
        assert all(s["chunk_key"] != "BW20261119FIT:CHK-FIT-021" for s in fit_sources)
    finally:
        advisor._start_index.cache_clear()
