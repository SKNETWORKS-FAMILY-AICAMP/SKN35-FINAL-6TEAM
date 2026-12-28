"""Manufacturer passages shared by the consultation search index and fit checks."""

import json
import re
from functools import cache
from urllib.parse import urlsplit
from uuid import uuid5

from app.core.config import REPO_ROOT
from app.rag.points import POINT_NAMESPACE, Point, build_payload

_FOLDER = REPO_ROOT / "data" / "rag" / "consultation"
_FILES = (
    "assembly_power.json",
    "assembly_cooling.json",
    "assembly_memory.json",
    "board_memory.json",
    "cpu_platforms.json",
    "catalog_support.json",
)
_FIELDS = ("chunk_key", "title", "url", "text", "model", "publisher", "topic")
ORIGIN = "제조사 규격·지원 문서"


@cache
def _documents():
    rows = {}
    for filename in _FILES:
        for row in json.loads((_FOLDER / filename).read_text(encoding="utf-8-sig")):
            if "source_url" in row:
                row["url"] = row["source_url"]
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in _FIELDS):
                raise ValueError(f"{filename}: 제조사 문단의 식별 정보와 출처를 확인해 주세요.")
            key = row["chunk_key"]
            if key in rows or not row["url"].startswith("https://"):
                raise ValueError(f"{filename}: 중복된 문단 키 또는 잘못된 출처 URL: {key}")
            rows[key] = row
    return rows


def document(key: str) -> dict:
    row = _documents()[key]
    return {k: row[k] for k in ("chunk_key", "title", "url", "text")} | {"origin": ORIGIN}


@cache
def catalog_fit():
    return {
        row["fit"]["source_key"]: {**row["fit"], "source_url": row["source_url"]}
        for row in _documents().values()
        if "fit" in row
    }


@cache
def memory_tables():
    return tuple(row for row in _documents().values() if "kits" in row)


def memory_records(parts, existing):
    """Resolve only the exact board and kit in this shop. Never override a DB verdict."""
    boards = {p["source_key"]: p for p in parts if p["category"] == "motherboard"}
    memory = {(p["brand"], p["model_number"]): p for p in parts if p["category"] == "ram"}
    if not boards or not memory:
        return
    recorded = {
        (c["part_a_id"], c["part_b_id"], c["conditions"].get("cpu_family") or None)
        for c in existing
        if c["check_type"] == "MEMORY_QVL"
    }
    # Negative IDs are local to this snapshot and never represent database rows.
    record_id = 0
    for table in memory_tables():
        board = boards.get(table["board_key"])
        if not board or board["model_number"] != table["model"]:
            continue
        for kit in table["kits"]:
            module = _memory_specs().get(kit["model_number"])
            if not module or "jedec_mtps" not in module:
                continue
            ram = memory.get((module["publisher"], kit["model_number"]))
            if not ram:
                continue
            family = table["cpu_family"]
            if (board["id"], ram["id"], family) in recorded or (
                board["id"],
                ram["id"],
                None,
            ) in recorded:
                continue
            expected = {
                "manufacturer_part_number": kit["model_number"],
                "ram_type": "DDR5",
                "ram_form_factor": "DIMM",
                "capacity_gb": kit["module_capacity_gb"] * kit["modules_per_item"],
                **{k: kit[k] for k in ("modules_per_item", "module_capacity_gb", "speed_mtps")},
            }
            if not expected.items() <= ram["specs"].items():
                continue
            record_id -= 1
            yield {
                "compatibility_id": record_id,
                "check_type": "MEMORY_QVL",
                "part_a_id": board["id"],
                "part_b_id": ram["id"],
                "support_status": "CONDITIONAL",
                "conditions": {"cpu_family": family, "kits": 1},
                "source_url": table["source_url"],
                "chunk_key": table["chunk_key"],
            }


@cache
def _memory_specs():
    return {
        row["model"]: row
        for row in _documents().values()
        if "jedec_mtps" in row or "spd_slots" in row or "max_2x1r_mtps" in row
    }


def default_memory_evidence(selected, support, qvl):
    """Document stock DDR5 operation separately from the QVL's tested OC speed."""
    cpu, board, ram = (selected[role] for role in ("cpu", "motherboard", "ram"))
    limit, manual, spd = (_memory_specs().get(p.get("model_number"), {}) for p in (cpu, board, ram))
    family = qvl["conditions"].get("cpu_family")
    board_slots = manual.get("fit", {}).get("specs", {}).get("memory_slots")
    source = urlsplit(support.get("source_url") or "")
    if (
        support.get("bios_scope") != "ALL"
        or support.get("min_bios_version")
        or support["support_status"] != "SUPPORTED"
        or support["conditions"].get("validated_pcb") != "ALL"
        or support["conditions"].get("cpu_family") != family
        or source.scheme != "https"
        or not source.hostname
        or source.hostname != urlsplit(qvl.get("source_url") or "").hostname
        or qvl.get("compatibility_id", 0) >= 0
        or not all((limit, manual, spd))
        or not limit.get("cpu_catalog_id")
        or limit["cpu_catalog_id"] != cpu.get("source_key")
        or "max_2x1r_mtps" not in limit
        or "spd_slots" not in manual
        or "jedec_mtps" not in spd
        or family != limit["cpu_family"]
        or manual["board_key"] != board.get("source_key")
        or not manual.get("socket")
        or cpu["specs"].get("socket") != manual["socket"]
        or board["specs"].get("socket") != manual["socket"]
        or (board_slots is not None and board["specs"].get("memory_slots") != board_slots)
    ):
        return None
    # Recheck the current module and board, even when a cached selection is replayed.
    if not any(
        row["chunk_key"] == qvl.get("chunk_key")
        and row["source_url"] == qvl.get("source_url")
        and row["conditions"] == qvl["conditions"]
        for row in memory_records(selected.values(), [])
    ):
        return None
    specs = ram["specs"]
    count = spd["modules_per_item"]
    speed = spd["jedec_mtps"]
    if (
        any(
            specs.get(field) != spd[field]
            for field in ("modules_per_item", "module_capacity_gb", "speed_mtps")
        )
        or count not in (1, 2)
        or len(set(manual["spd_slots"][:count])) != count
        or spd["ranks"] != 1
        or not 0 < speed <= limit["max_2x1r_mtps"]
        or specs.get("jedec_mtps", speed) != speed
    ):
        return None
    slots = "·".join(manual["spd_slots"][:count])
    reason = (
        f"기본 설정으로 호환 확인 · DDR5 {speed} MT/s, {slots} 슬롯에 {count}개 장착. "
        f"제품 표기 {spd['speed_mtps']} MT/s는 별도 성능 프로필 적용 시의 속도입니다."
    )
    return reason, [document(row["chunk_key"]) for row in (spd, manual, limit)]


@cache
def _display_documents():
    return {
        (r.get("cpu_catalog_id") or r["board_key"], r["model"]): r
        for r in _documents().values()
        if r.get("graphics") or r.get("hdmi_4k60")
    }


def integrated_display(cpu, board):
    """Match both sale items to their reviewed specifications, including the CPU variant."""
    docs = _display_documents()
    processor, output = (
        docs.get((row.get("source_key"), row.get("model_number"))) for row in (cpu, board)
    )
    if (
        not processor
        or not output
        or not output.get("hdmi_4k60")
        or not processor.get("graphics")
        or cpu["specs"].get("graphics") != processor["graphics"]
    ):
        return []
    return [document(r["chunk_key"]) for r in (processor, output)]


def cpu_board_reference(text: str) -> dict | None:
    """Only use the named board's CPU passage, never a chipset or nearby variant."""
    text = re.sub(r"[\s-]+", " ", text.casefold())
    for key, row in _documents().items():
        if row["topic"] != "CPU 소켓 호환" or "메인보드" not in row["text"]:
            continue
        model = re.sub(r"[\s-]+", " ", row["model"].casefold())
        if re.search(
            r"(?<![a-z0-9])" + re.escape(model) + r"(?![a-z0-9]| (?:max|wifi|plus|pro|v\d))", text
        ):
            return document(key)
    return None


@cache
def _cooler_pairs():
    return {
        (row["model"].casefold(), row["socket"], cooler.casefold()): key
        for key, row in _documents().items()
        for cooler in row.get("compatible_coolers", ())
    }


def cooling_evidence(cpu, cooler):
    key = _cooler_pairs().get(
        (cpu["name"].casefold(), cpu["specs"].get("socket"), cooler["name"].casefold())
    )
    return document(key) if key else None


def manufacturer_points() -> list[Point]:
    points = []
    for key, row in _documents().items():
        source = {
            "source_key": row["url"],
            "정규 URL": row["url"],
            "문서명": row["title"],
            "발행처": row["publisher"],
        }
        chunk = {
            "chunk_key": key,
            "chunk_text": row["text"],
            "source_key": row["url"],
            "검증 상태": "verified",
            "주제": row["topic"],
            "대상": row["model"],
            "document_type": "consultation_manufacturer_spec",
            "metadata": {
                "model": row["model"],
                "vendor": row["publisher"],
                **({"source_sha256": row["document_hash"]} if "document_hash" in row else {}),
            },
        }
        points.append(Point(uuid5(POINT_NAMESPACE, key), build_payload(chunk, source), None))
    return points
