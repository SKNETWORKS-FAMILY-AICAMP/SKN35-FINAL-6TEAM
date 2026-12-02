"""Verified hardware RAG sources built from staging releases and reviewed spec tables."""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid5

from app.core.config import REPO_ROOT
from app.rag.points import POINT_NAMESPACE, Point, build_payload

STAGING_GAMING_FIT_DIR = (
    REPO_ROOT / "data" / "rag" / "staging" / "2026-11-19-gaming-fit" / "normalized"
)
HARDWARE_DATA_DIR = REPO_ROOT / "data" / "hardware"

_CATEGORY_KO = {
    "gpu": "그래픽카드",
    "psu": "파워서플라이",
    "case": "케이스",
    "cooler": "CPU 쿨러",
    "motherboard": "메인보드",
    "cpu": "CPU",
    "ram": "메모리",
    "storage": "저장장치",
}

_BRAND_PREFIXES = (
    "be quiet!",
    "Cooler Master",
    "Fractal Design",
    "G.Skill",
    "Lian Li",
    "Western Digital",
    "Silicon Power",
    "Team Group",
    "Super Flower",
    "SilverStone",
    "Thermalright",
    "DeepCool",
    "ASRock",
    "ASUS",
    "Asus",
    "MSI",
    "Gigabyte",
    "GIGABYTE",
    "Corsair",
    "Noctua",
    "NZXT",
    "Montech",
    "Kingston",
    "Crucial",
    "Samsung",
    "Patriot",
    "Intel",
    "AMD",
    "NVIDIA",
    "ARCTIC",
    "Arctic",
    "Seasonic",
    "EVGA",
    "Sapphire",
    "PowerColor",
    "XFX",
    "Zotac",
    "ZOTAC",
    "PNY",
    "Inno3D",
    "Palit",
    "Gainward",
    "Phanteks",
    "Thermaltake",
    "Antec",
    "Hyte",
    "Cougar",
    "ADATA",
    "Lexar",
    "Sabrent",
    "SK Hynix",
    "Solidigm",
    "Kioxia",
    "Seagate",
    "Toshiba",
    "Scythe",
    "ID-COOLING",
    "EK",
)


def _is_https(url: object) -> bool:
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        return False
    parsed = urlsplit(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and parsed.username is None


def _publisher_from_url(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.") or "official"


def _infer_brand(raw_name: str, explicit: str | None = None) -> str | None:
    if explicit and explicit.strip():
        return explicit.strip()
    lowered = raw_name.casefold()
    for brand in _BRAND_PREFIXES:
        if lowered.startswith(brand.casefold() + " ") or lowered == brand.casefold():
            return brand
    first = raw_name.strip().split(" ", 1)[0]
    return first if first and first[0].isalpha() else None


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: JSON 객체가 필요합니다.")
            rows.append(row)
    return rows


def load_staging_points(staging_dir: Path | None = None) -> list[Point]:
    """Load the normalized 2026-11-19 gaming/fit staging chunks with full provenance checks."""
    root = STAGING_GAMING_FIT_DIR if staging_dir is None else Path(staging_dir)
    sources = {row["source_key"]: row for row in _read_jsonl(root / "source_master.jsonl")}
    crawls = {row["crawl_id"]: row for row in _read_jsonl(root / "crawl_records_normalized.jsonl")}
    chunks = {row["chunk_key"]: row for row in _read_jsonl(root / "rag_chunks_normalized.jsonl")}
    links = _read_jsonl(root / "crawl_chunk_map.jsonl")

    citation_urls: dict[str, str] = {}
    for link in links:
        chunk_key = link["chunk_key"]
        crawl_id = link["crawl_id"]
        if chunk_key not in chunks or crawl_id not in crawls:
            raise ValueError(f"스테이징 매핑 불일치: {chunk_key} <-> {crawl_id}")
        crawl = crawls[crawl_id]
        if crawl["source_key"] != chunks[chunk_key]["source_key"]:
            raise ValueError(f"스테이징 출처 불일치: {chunk_key}")
        url = crawl.get("공식 URL")
        if _is_https(url):
            citation_urls[chunk_key] = url

    points: list[Point] = []
    for chunk_key, chunk in chunks.items():
        source_key = chunk["source_key"]
        if source_key not in sources:
            raise ValueError(f"알 수 없는 스테이징 source_key: {source_key}")
        if chunk.get("source_mapping_status") != "MAPPED":
            raise ValueError(f"미매핑 스테이징 청크: {chunk_key}")
        payload = build_payload(
            chunk,
            sources[source_key],
            citation_url=citation_urls.get(chunk_key),
        )
        payload["domain"] = "hardware"
        payload["visibility"] = "public"
        points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return points


def _format_fit_spec_text(
    category: str, name: str, model: str | None, specs: dict[str, Any]
) -> str:
    label = _CATEGORY_KO.get(category, category)
    head = f"{name} ({model})" if model and model.casefold() not in name.casefold() else name
    parts: list[str] = []

    if category == "gpu":
        if specs.get("chipset"):
            parts.append(f"칩셋 {specs['chipset']}")
        if specs.get("vram_gb") is not None:
            parts.append(f"VRAM {specs['vram_gb']}GB")
        if specs.get("boost_clock_mhz") is not None:
            parts.append(f"부스트 클럭 {specs['boost_clock_mhz']}MHz")
        if specs.get("installation_length_mm") is not None:
            parts.append(f"장착 길이 {specs['installation_length_mm']}mm")
        if specs.get("recommended_psu_w") is not None:
            parts.append(f"권장 파워 {specs['recommended_psu_w']}W")
        if specs.get("required_pcie_8pin") is not None:
            parts.append(f"PCIe 8핀 {specs['required_pcie_8pin']}개")
        if specs.get("required_12vhpwr") is not None:
            parts.append(f"12VHPWR {specs['required_12vhpwr']}개")
    elif category == "case":
        if specs.get("board_sizes"):
            parts.append(f"지원 메인보드 {', '.join(map(str, specs['board_sizes']))}")
        if specs.get("psu_sizes"):
            parts.append(f"지원 파워 {', '.join(map(str, specs['psu_sizes']))}")
        if specs.get("max_gpu_length_mm") is not None:
            parts.append(f"최대 GPU 길이 {specs['max_gpu_length_mm']}mm")
        if specs.get("max_cpu_cooler_mm") is not None:
            parts.append(f"최대 쿨러 높이 {specs['max_cpu_cooler_mm']}mm")
        if specs.get("max_psu_length_mm") is not None:
            parts.append(f"최대 파워 길이 {specs['max_psu_length_mm']}mm")
        if specs.get("front_radiator_sizes_mm"):
            sizes = "/".join(str(v) for v in specs["front_radiator_sizes_mm"])
            parts.append(f"전면 라디에이터 {sizes}mm")
    elif category == "cpu":
        if specs.get("socket"):
            parts.append(f"소켓 {specs['socket']}")
        if specs.get("performance_cores") is not None:
            ecores = specs.get("efficiency_cores")
            core_str = (
                f"P코어 {specs['performance_cores']}+E코어 {ecores}"
                if ecores is not None
                else f"코어 {specs['performance_cores']}"
            )
            parts.append(core_str)
        if specs.get("threads") is not None:
            parts.append(f"{specs['threads']}스레드")
        if specs.get("processor_base_power_w") is not None:
            parts.append(f"기본 전력 {specs['processor_base_power_w']}W")
        if specs.get("cpu_power_limit_w") is not None:
            parts.append(f"최대 전력 {specs['cpu_power_limit_w']}W")
        if specs.get("supported_memory_types"):
            parts.append(f"지원 메모리 {'/'.join(map(str, specs['supported_memory_types']))}")
        if specs.get("ram_max_gb") is not None:
            parts.append(f"최대 메모리 {specs['ram_max_gb']}GB")
    elif category == "cooler":
        if specs.get("height_mm") is not None:
            parts.append(f"높이 {specs['height_mm']}mm")
        if specs.get("radiator_mm") is not None:
            parts.append(f"라디에이터 {specs['radiator_mm']}mm")
        if specs.get("sockets"):
            parts.append(f"지원 소켓 {', '.join(map(str, specs['sockets'][:6]))}")
        if specs.get("nspr") is not None:
            parts.append(f"NSPR {specs['nspr']}")
    elif category == "psu":
        if specs.get("wattage_w") is not None:
            parts.append(f"정격 출력 {specs['wattage_w']}W")
        if specs.get("form_factor"):
            parts.append(f"규격 {specs['form_factor']}")
        if specs.get("length_mm") is not None:
            parts.append(f"길이 {specs['length_mm']}mm")
        if specs.get("pcie_8pin_available") is not None:
            parts.append(f"PCIe 8핀 {specs['pcie_8pin_available']}개")
        if specs.get("pcie_12vhpwr_available") is not None:
            parts.append(f"12VHPWR {specs['pcie_12vhpwr_available']}개")
    elif category == "ram":
        if specs.get("ram_type"):
            parts.append(str(specs["ram_type"]))
        if specs.get("capacity_gb") is not None:
            parts.append(f"총 {specs['capacity_gb']}GB")
        if specs.get("modules_per_item") and specs.get("module_capacity_gb"):
            parts.append(f"{specs['module_capacity_gb']}GBx{specs['modules_per_item']}")
        if specs.get("speed_mtps") is not None:
            parts.append(f"{specs['speed_mtps']}MT/s")
        if specs.get("height_mm") is not None:
            parts.append(f"높이 {specs['height_mm']}mm")
    elif category == "motherboard":
        if specs.get("form_factor"):
            parts.append(f"폼팩터 {specs['form_factor']}")
        if specs.get("socket"):
            parts.append(f"소켓 {specs['socket']}")
        if specs.get("memory_type"):
            parts.append(f"메모리 {specs['memory_type']}")
        m2_slots = specs.get("m2_storage_slots")
        if isinstance(m2_slots, list) and m2_slots:
            names = ", ".join(str(slot.get("name", "M.2")) for slot in m2_slots[:4])
            parts.append(f"M.2 슬롯 {len(m2_slots)}개({names})")
        storage_ports = specs.get("storage_ports")
        if isinstance(storage_ports, dict) and storage_ports.get("sata_6g_ports") is not None:
            parts.append(f"SATA {storage_ports['sata_6g_ports']}포트")
        if specs.get("pcie_x16_slot_present"):
            parts.append("PCIe x16 지원")
    elif category == "storage":
        if specs.get("drive_protocol"):
            parts.append(f"인터페이스 {specs['drive_protocol']}")
        if specs.get("form_factor"):
            parts.append(f"규격 {specs['form_factor']}")
        if specs.get("capacity_gb") is not None:
            parts.append(f"용량 {specs['capacity_gb']}GB")

    if not parts:
        for key, value in list(specs.items())[:5]:
            if value is not None and not isinstance(value, (dict, list)):
                parts.append(f"{key} {value}")
    body = ", ".join(parts)
    return f"{head} ({label} 공식 규격): {body}." if body else f"{head} ({label} 공식 규격)."


def load_fit_spec_points(path: Path | None = None) -> list[Point]:
    """Convert reviewed_fit_specs.json records into verified hardware RAG points."""
    target = HARDWARE_DATA_DIR / "reviewed_fit_specs.json" if path is None else Path(path)
    records = json.loads(target.read_text(encoding="utf-8-sig"))
    points: list[Point] = []
    for row in records:
        url = row.get("source_url", "")
        if not _is_https(url):
            continue
        category = str(row["category"]).strip()
        raw_name = str(row["raw_name"]).strip()
        match_model = row.get("match_model")
        model = (
            str(match_model).strip()
            if isinstance(match_model, str) and match_model.strip()
            else None
        )
        specs = row.get("specs") if isinstance(row.get("specs"), dict) else {}
        brand = _infer_brand(raw_name)
        category_ko = _CATEGORY_KO.get(category, category)
        chunk_key = f"HWFIT:{row['source_key']}"
        text = _format_fit_spec_text(category, raw_name, model, specs)

        part_numbers = [model] if model else []
        source = {
            "source_key": chunk_key,
            "문서명": f"{raw_name} 제조사 공식 규격",
            "정규 URL": url,
            "발행처": brand or _publisher_from_url(url),
        }
        chunk = {
            "chunk_key": chunk_key,
            "source_key": chunk_key,
            "chunk_text": text,
            "document_type": "hardware_reviewed_fit_spec",
            "대상": model or raw_name,
            "주제": f"{category_ko} 규격·장착 호환",
            "검증 상태": "verified",
            "metadata": {
                "vendor": brand,
                "category": category_ko,
                "component": category,
                "topic": f"{category}_fit_spec",
                "model": model or raw_name,
                "part_numbers": part_numbers,
                "catalog_source_key": row["source_key"],
            },
        }
        payload = build_payload(chunk, source)
        payload["domain"] = "hardware"
        payload["visibility"] = "public"
        points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return points


def load_power_spec_points(path: Path | None = None) -> list[Point]:
    """Convert reviewed_power_specs.json records into verified hardware power RAG points."""
    target = HARDWARE_DATA_DIR / "reviewed_power_specs.json" if path is None else Path(path)
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    records = data.get("records", [])
    reviewed_on = data.get("reviewed_on", "")
    points: list[Point] = []
    for row in records:
        url = row.get("source_url", "")
        if not _is_https(url):
            continue
        category = str(row["category"]).strip()
        raw_name = str(row["raw_name"]).strip()
        brand = _infer_brand(raw_name, row.get("manufacturer") or row.get("catalog_brand"))
        model = row.get("manufacturer_model") or row.get("catalog_model_number")
        model_str = str(model).strip() if isinstance(model, str) and model.strip() else None
        category_ko = _CATEGORY_KO.get(category, category)
        watt = row.get("power_draw_w")
        watt_label = "소비전력"
        if watt is None:
            watt = row.get("cpu_power_limit_w")
            watt_label = "최대 전력 한도"
        if watt is None:
            continue
        metric = str(row.get("metric") or "").strip()
        head = (
            f"{raw_name} ({model_str})"
            if model_str and model_str.casefold() not in raw_name.casefold()
            else raw_name
        )
        text = f"{head} ({category_ko} 공식 전력 규격): {watt_label} {watt}W."
        if metric:
            text += f" 측정 기준: {metric}."

        chunk_key = f"HWPWR:{row['source_key']}"
        source = {
            "source_key": chunk_key,
            "문서명": f"{raw_name} 공식 소비전력 자료",
            "정규 URL": url,
            "발행처": brand or _publisher_from_url(url),
        }
        chunk = {
            "chunk_key": chunk_key,
            "source_key": chunk_key,
            "chunk_text": text,
            "document_type": "hardware_reviewed_power_spec",
            "대상": model_str or raw_name,
            "주제": f"{category_ko} 소비전력",
            "검증 상태": "verified",
            "metadata": {
                "vendor": brand,
                "category": category_ko,
                "component": category,
                "topic": f"{category}_power_spec",
                "model": model_str or raw_name,
                "part_numbers": [model_str] if model_str else [],
                "catalog_source_key": row["source_key"],
                "reviewed_on": reviewed_on,
            },
        }
        payload = build_payload(chunk, source)
        payload["domain"] = "hardware"
        payload["visibility"] = "public"
        points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return points


def load_gpu_power_points(path: Path | None = None) -> list[Point]:
    """Convert gpu_power_references.json chipset entries into verified RAG points."""
    target = HARDWARE_DATA_DIR / "gpu_power_references.json" if path is None else Path(path)
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    points: list[Point] = []
    for chipset, info in data.items():
        url = info.get("source_url", "")
        watt = info.get("power_draw_w")
        if not _is_https(url) or watt is None:
            continue
        metric = str(info.get("metric") or "").strip()
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", chipset).strip("-").lower()
        chunk_key = f"HWGPUPWR:{slug}"
        brand = (
            "NVIDIA"
            if any(tok in chipset for tok in ("GeForce", "RTX", "GTX", "Quadro", "Titan"))
            else "AMD"
            if any(tok in chipset for tok in ("Radeon", "FirePro", "RX "))
            else "Intel"
            if "Arc" in chipset
            else None
        )
        text = f"{chipset} 그래픽카드 공식 기준 소비전력은 {watt}W다."
        if metric:
            text += f" 기준: {metric}."
        source = {
            "source_key": chunk_key,
            "문서명": f"{chipset} 공식 전력 사양",
            "정규 URL": url,
            "발행처": brand or _publisher_from_url(url),
        }
        chunk = {
            "chunk_key": chunk_key,
            "source_key": chunk_key,
            "chunk_text": text,
            "document_type": "hardware_gpu_power_reference",
            "대상": chipset,
            "주제": "그래픽카드 소비전력",
            "검증 상태": "verified",
            "metadata": {
                "vendor": brand,
                "category": "그래픽카드",
                "component": "gpu",
                "topic": "gpu_power_reference",
                "model": chipset,
            },
        }
        payload = build_payload(chunk, source)
        payload["domain"] = "hardware"
        payload["visibility"] = "public"
        points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return points


@cache
def load_extended_hardware_points(*, include_catalog_specs: bool = True) -> tuple[Point, ...]:
    """Load verified staging chunks and optionally all reviewed hardware spec tables."""
    points = list(load_staging_points())
    if include_catalog_specs:
        points.extend(load_fit_spec_points())
        points.extend(load_power_spec_points())
        points.extend(load_gpu_power_points())
    return tuple(points)


def hardware_corpus_summary() -> dict[str, int]:
    """Summarize counts of each extended hardware RAG source family."""
    staging = load_staging_points()
    fit = load_fit_spec_points()
    power = load_power_spec_points()
    gpu_power = load_gpu_power_points()
    all_points = [*staging, *fit, *power, *gpu_power]
    return {
        "staging_total": len(staging),
        "staging_verified": sum(
            1 for p in staging if p.payload["verification_status"] == "verified"
        ),
        "fit_specs": len(fit),
        "power_specs": len(power),
        "gpu_power_references": len(gpu_power),
        "extended_total": len(all_points),
        "extended_verified": sum(
            1 for p in all_points if p.payload["verification_status"] == "verified"
        ),
    }
