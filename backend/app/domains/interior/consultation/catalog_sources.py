"""Searchable RAG points built from the repository's 3,322 IKEA UK catalog source records."""

import json
import re
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid5

from app.core.config import REPO_ROOT
from app.rag.points import POINT_NAMESPACE, Point, build_payload
from app.rag.reranker import LexicalProximityReranker, Reranker
from app.rag.search import search as keyword_search

CATALOG_SOURCES_PATH = REPO_ROOT / "docs" / "database" / "interior-catalog-sources.jsonl"
# Documented in docs/database/interior-catalog.md (2026-11-30 ECB reference rate).
_GBP_PER_EUR = Decimal("0.83490")
_KRW_PER_EUR = Decimal("1449.87")

_TYPE_KO_HINTS: tuple[tuple[str, str], ...] = (
    ("bed-frame", "침대 프레임"),
    ("sofa-bed", "소파베드"),
    ("bunk-bed", "이층침대"),
    ("loft-bed", "벙커침대"),
    ("day-bed", "데이베드"),
    ("desk", "책상"),
    ("wardrobe", "옷장"),
    ("chest-of-drawers", "서랍장"),
    ("bookcase", "책장"),
    ("shelving-unit", "선반유닛"),
    ("coffee-table", "커피테이블"),
    ("dining-table", "식탁"),
    ("side-table", "사이드테이블"),
    ("table", "테이블"),
    ("office-chair", "사무용 의자"),
    ("swivel-chair", "회전 의자"),
    ("chair", "의자"),
    ("sofa", "소파"),
    ("curtain", "커튼"),
    ("rug", "러그"),
    ("lamp", "조명"),
    ("cabinet", "수납장"),
    ("mirror", "거울"),
    ("mattress", "매트리스"),
)


def _gbp_to_krw(price_gbp: str) -> int:
    value = Decimal(price_gbp) * _KRW_PER_EUR / _GBP_PER_EUR
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _slug_info(url: str, sku: str) -> tuple[str, str]:
    path = urlsplit(url).path.strip("/")
    segment = path.rsplit("/", 1)[-1] if path else sku
    # Remove trailing -<sku> or -s<sku> from IKEA product URL slugs.
    cleaned = re.sub(rf"-s?{re.escape(sku)}$", "", segment, flags=re.IGNORECASE)
    words = [part for part in cleaned.split("-") if part]
    if not words:
        return f"IKEA {sku}", "가구"
    series = words[0].upper()
    rest = " ".join(words[1:])
    display_name = f"{series} {rest}".strip() if rest else series
    lowered = cleaned.casefold()
    category_ko = next((ko for key, ko in _TYPE_KO_HINTS if key in lowered), "가구")
    return display_name, category_ko


@cache
def load_interior_catalog_points(path: Path | None = None) -> tuple[Point, ...]:
    """Build catalog-reference points from docs/database/interior-catalog-sources.jsonl."""
    source_file = CATALOG_SOURCES_PATH if path is None else Path(path)
    points: list[Point] = []
    seen: set[str] = set()
    with source_file.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            sku = str(row.get("sku") or "").strip()
            url = str(row.get("source_url") or "").strip()
            price_gbp = str(row.get("price_gbp") or "").strip()
            if not sku or sku in seen or not url.startswith("https://"):
                continue
            seen.add(sku)
            name, category_ko = _slug_info(url, sku)
            price_note = ""
            if price_gbp:
                try:
                    krw = _gbp_to_krw(price_gbp)
                    price_note = (
                        f" 영국 스냅샷 표시가 £{price_gbp} (2026-11-30 환율 참고가 약 {krw:,}원)."
                    )
                except Exception:
                    price_note = f" 영국 스냅샷 표시가 £{price_gbp}."
            text = (
                f"IKEA {name} (SKU {sku}, {category_ko}).{price_note} "
                "개별 치수와 국내 판매·재고 여부는 공식 상품 페이지와 판매처 카탈로그에서 확인한다."
            )
            chunk_key = f"INTCAT:IKEA:{sku}"
            source = {
                "source_key": chunk_key,
                "문서명": f"IKEA {name} ({sku})",
                "정규 URL": url,
                "발행처": "www.ikea.com",
            }
            chunk = {
                "chunk_key": chunk_key,
                "source_key": chunk_key,
                "chunk_text": text,
                "document_type": "interior_catalog_reference",
                "대상": f"{name} ({sku})",
                "주제": category_ko,
                "검증 상태": "catalog_reference",
                "metadata": {
                    "vendor": "IKEA",
                    "category": category_ko,
                    "model": name,
                    "part_numbers": [sku],
                    "price_gbp": price_gbp,
                    "price_status": "gbp_fx_reference",
                    "snapshot_date": "2026-11-30",
                },
            }
            payload = build_payload(chunk, source)
            payload["domain"] = "interior"
            payload["visibility"] = "public"
            points.append(Point(uuid5(POINT_NAMESPACE, chunk_key), payload, None))
    return tuple(points)


def search_catalog_references(
    query: str,
    *,
    limit: int = 5,
    reranker: Reranker | None = None,
    path: Path | None = None,
) -> list[dict]:
    """Search the 3,322 IKEA UK catalog source records by SKU, series name, or Korean category."""
    if not query or not query.strip() or limit <= 0:
        return []
    points = load_interior_catalog_points(path)
    active_reranker = reranker if reranker is not None else LexicalProximityReranker()
    fetch_limit = max(limit * 4, 15) if active_reranker is not None else limit
    hits = keyword_search(
        points,
        query,
        filters={"verification_status": "catalog_reference"},
        limit=fetch_limit,
    )
    payloads = [hit.point.payload for hit in hits]
    if active_reranker is not None and payloads:
        payloads = active_reranker.rerank(query, payloads, limit=limit)
    return payloads[:limit]
