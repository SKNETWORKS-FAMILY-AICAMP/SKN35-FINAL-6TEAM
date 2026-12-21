"""Read a consultation shortlist and its published compatibility records from MySQL."""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC
from functools import cache
from re import sub

import mysql.connector

from app.db.catalog import list_compatibility
from app.db.connection import get_pooled_connection as get_connection
from app.domains.hardware.ingestion.common import read_specs
from app.domains.hardware.ingestion.fit_specs import fit_updates, load_fit_reviews
from app.domains.hardware.power_planning import ESTIMATE_FIELD

from . import cooling, reviewed_documents
from .catalog import CATEGORY_ORDER, SCREEN_FIELDS


class PartsCatalogError(RuntimeError):
    """The configured shop's catalog could not be read."""


@dataclass
class CatalogSnapshot:
    parts: list[dict]
    compatibility: list[dict]
    missing_color_count: int = 0
    platforms: list[dict] | None = None


# This shared import is assigned to a single shop. Other shops have no access.
SHOP_COMPANY_ID = 1
SHOP_SOURCE = "docyx"
CANDIDATE_LIMIT = 64
_PLATFORM_ALIASES = {"cpu": "cpu", "motherboard": "board", "ram": "kit"}
_SCOPED = """
    SELECT p.part_id, p.category, p.brand, p.name, p.model_number, p.specs,
           p.current_price, p.power_draw_w, p.image_url
    FROM parts p JOIN (SELECT %s AS company_id, %s AS source) shop
      ON p.specs->>'$._provenance.source'=shop.source
    WHERE shop.company_id=%s AND p.current_price>0 AND p.stock_quantity>0
      AND p.current_price=FLOOR(p.current_price)
"""


def _display_name(row, specs, source):
    name = source.get("raw_name") or sub(r" \[[0-9a-f]{12}\]$", "", row["name"])
    category = row["category"]
    if category in ("ram", "storage"):
        capacity = specs.get("capacity_gb")
        details = [f"{capacity} GB" if capacity else None]
        if category == "ram":
            details.append(row["model_number"])
        else:
            details.append(specs.get("interface"))
    elif category == "psu":
        watts = specs.get("wattage_w")
        details = [f"{watts} W" if watts else None]
    elif category == "case":
        details = [specs.get("color")]
    elif category == "gpu":
        details = [specs.get("chipset")]
    else:
        details = []
    for detail in details:
        if detail and detail.casefold() not in name.casefold():
            name += " · " + detail
    return name


@cache
def _fit_reviews():
    return load_fit_reviews()


def _part(row, company_id):
    specs = read_specs(row["specs"])
    source = specs["_provenance"]
    for reviews in (_fit_reviews(), reviewed_documents.catalog_fit()):
        if not (review := reviews.get(source["source_key"])):
            continue
        try:
            updates = fit_updates(
                specs, row["category"], row["model_number"], review, include_file_sources=True
            )
        except ValueError:
            # Ambiguous identity or conflicting catalog values cannot supply missing facts.
            updates = {}
        specs = specs | {k: v for k, v in updates.items() if specs.get(k) is None}
    watts = row["power_draw_w"]
    checked_at = row.get("price_checked_at")
    return {
        "id": row["part_id"],
        "company_id": company_id,
        "category": row["category"],
        "brand": row["brand"],
        "name": _display_name(row, specs, source),
        "model_number": row["model_number"],
        "specs": {key: value for key, value in specs.items() if key != "_provenance"},
        "image_url": row.get("image_url"),
        "power_status": (specs.get(ESTIMATE_FIELD) or {}).get("status"),
        "power_draw_w": float(watts) if watts is not None else None,
        "price": int(row["current_price"]),
        "sold_units": int(row.get("sold_units") or 0),
        "currency": "KRW",
        "price_checked_at": checked_at.replace(tzinfo=UTC).isoformat() if checked_at else None,
        "price_basis": source.get("price_basis"),
        "price_status": source.get("price_status", "unconfirmed"),
        "data_status": source.get("data_status", "unverified"),
        "source_key": source["source_key"],
    }


def _evidence_order(category, rows, params):
    """Keep evidenced CPU/board/RAM pairs in the bounded page before sorting by price."""
    lookup = {
        "cpu": ("part_b_id", "CPU_SUPPORT", "motherboard", "part_a_id"),
        "motherboard": ("part_a_id", "CPU_SUPPORT", "cpu", "part_b_id"),
        "ram": ("part_b_id", "MEMORY_QVL", "motherboard", "part_a_id"),
    }.get(category)
    if not lookup:
        return ""
    end, check, other_role, other_end = lookup
    other = next((r for r in rows.values() if r["category"] == other_role), None)
    expression = (
        f"EXISTS (SELECT 1 FROM part_compatibility c JOIN parts peer ON peer.part_id=c.{other_end} "
        "AND peer.specs->>'$._provenance.source'=p.specs->>'$._provenance.source' "
        f"WHERE c.{end}=p.part_id AND c.check_type=%s AND c.support_status<>'UNSUPPORTED'"
    )
    params.append(check)
    if other is not None:
        expression += f" AND c.{other_end}=%s"
        params.append(other["part_id"])
    return expression + ") DESC, "


def _platform_filters(category, rows):
    """Remove known socket or memory conflicts before LIMIT; keep missing values for review."""
    requirements = {
        "motherboard": (("cpu", "socket"), ("ram", "ram_type"), ("ram", "ram_form_factor")),
        "cpu": (("motherboard", "socket"),),
        "ram": (("motherboard", "ram_type"), ("motherboard", "ram_form_factor")),
    }.get(category, ())
    selected = {row["category"]: read_specs(row["specs"]) for row in rows.values()}
    for other, field in requirements:
        value = selected.get(other, {}).get(field)
        if not isinstance(value, str) or not value.strip():
            continue
        column = f"p.specs->>'$.{field}'"
        yield (
            f"(COALESCE({column},'') IN ('','null') OR UPPER(REPLACE({column},' ',''))=%s)",
            value.upper().replace(" ", ""),
        )


def _platform_query(columns, company_id, rows, category, minima, *, budget=None):
    """Limit a new build to saleable CPU/board/kit paths recorded by this shop."""
    query = f"""SELECT {columns}
          FROM part_compatibility c
          JOIN parts cpu ON cpu.part_id=c.part_b_id AND cpu.category='cpu'
          JOIN parts board ON board.part_id=c.part_a_id AND board.category='motherboard'
          JOIN part_compatibility m ON m.part_a_id=board.part_id
          JOIN parts kit ON kit.part_id=m.part_b_id AND kit.category='ram'
          JOIN (SELECT %s AS company_id, %s AS source) shop ON shop.company_id=%s
         WHERE c.check_type='CPU_SUPPORT' AND c.support_status='SUPPORTED'
           AND COALESCE(c.bios_scope,'')<>'MIN_VERSION'
           AND COALESCE(c.conditions->>'$.known_supported_bios','') IN ('','null')
           AND COALESCE(c.conditions->>'$.support_evidence','')<>'official_bundle'
           AND m.check_type='MEMORY_QVL' AND m.support_status='CONDITIONAL'
           AND m.conditions->>'$.kits'='1'
           AND m.conditions->>'$.cpu_family' IN (cpu.specs->>'$.cpu_family',cpu.specs->>'$.cpu_series')
    """
    selected = {r["category"]: r["part_id"] for r in rows.values()}
    params = [SHOP_COMPANY_ID, SHOP_SOURCE, company_id]
    for role, alias in _PLATFORM_ALIASES.items():
        query += (
            f" AND {alias}.specs->>'$._provenance.source'=shop.source AND {alias}.current_price>0"
            f" AND {alias}.current_price=FLOOR({alias}.current_price) AND {alias}.stock_quantity>0"
        )
        if role != category and role in selected:
            query += f" AND {alias}.part_id=%s"
            params.append(selected[role])
    for role, field in (("cpu", "cores"), ("ram", "capacity_gb")):
        if minima.get(role):
            column = f"{_PLATFORM_ALIASES[role]}.specs->>'$.{field}'"
            query += f" AND ({column} IS NULL OR CAST({column} AS DECIMAL(12,2))>=%s)"
            params.append(minima[role])
    if budget is not None:
        query += " AND cpu.current_price + board.current_price + kit.current_price<=%s"
        params.append(budget)
    return query, params


def _reviewed_platforms(parts, evidence, additional, minima):
    indexed = {p["id"]: p for p in parts}
    for qvl in additional:
        board, kit = qvl["part_a_id"], indexed[qvl["part_b_id"]]
        if kit["specs"]["capacity_gb"] < minima.get("ram", 0):
            continue
        for record in evidence:
            if record["check_type"] != "CPU_SUPPORT" or record["part_a_id"] != board:
                continue
            if (
                record["support_status"] != "SUPPORTED"
                or record["bios_scope"] == "MIN_VERSION"
                or record["conditions"].get("known_supported_bios")
                or record["conditions"].get("support_evidence") == "official_bundle"
            ):
                continue
            cpu = indexed[record["part_b_id"]]
            specs = cpu["specs"]
            if qvl["conditions"]["cpu_family"] not in (
                specs.get("cpu_family"),
                specs.get("cpu_series"),
            ):
                continue
            if (specs.get("cores") or 0) >= minima.get("cpu", 0):
                yield {"cpu": cpu["id"], "motherboard": board, "ram": kit["id"]}


def _sourced_products(roles):
    # Apply only necessary source conditions in SQL. The exact identity and
    # value checks (including conflicts) still run when materializing each row.
    fields = {
        "case": "board_sizes",
        "psu": "wattage_w",
        "gpu": "vram_gb",
        "storage": "drive_protocol",
    }
    clauses = []
    params = []
    for role in roles:
        field = fields[role]
        keys = sorted(
            {
                key
                for reviews in (_fit_reviews(), reviewed_documents.catalog_fit())
                for key, review in reviews.items()
                if review["category"] == role and field in review["specs"]
            }
        )
        placeholders = ", ".join("%s" for _ in keys) or "NULL"
        clauses.append(
            f"(p.category=%s AND (p.specs->>'$.{field}_source_url' IS NOT NULL "
            f"OR p.specs->>'$._provenance.source_key' IN ({placeholders})))"
        )
        params.extend([role, *keys])
    return "(" + " OR ".join(clauses) + ")", params


def _market_design_filters(design):
    """Keep known below-minimum products out of the initial budget estimate."""
    for role, field in SCREEN_FIELDS.items():
        if minimum := design.get("minimum_specs", {}).get(role):
            spec = f"JSON_EXTRACT(p.specs,'$.{field}')"
            yield (
                f"(p.category<>%s OR CASE WHEN JSON_TYPE({spec}) IN ('INTEGER','DOUBLE','DECIMAL') "
                f"THEN CAST(JSON_UNQUOTE({spec}) AS DECIMAL(12,2))>=%s ELSE TRUE END)",
                (role, minimum),
            )
    if design.get("requires_ssd"):
        yield "(p.category<>'storage' OR UPPER(COALESCE(p.specs->>'$.type',''))='SSD')", ()


def load_catalog(
    company_id: int,
    *,
    part_ids=(),
    category=None,
    query="",
    budget=None,
    color="",
    limit=CANDIDATE_LIMIT,
    include_market=False,
    survey=None,
    all_candidates=False,
) -> CatalogSnapshot:
    """Read explicitly selected parts and a bounded candidate page in one SQL snapshot."""
    if type(company_id) is not int or company_id != SHOP_COMPANY_ID:
        return CatalogSnapshot([], [])
    if category is not None and category not in CATEGORY_ORDER:
        raise ValueError("알 수 없는 부품 분류입니다.")
    if not 1 <= limit <= CANDIDATE_LIMIT:
        raise ValueError("잘못된 조회 개수입니다.")
    scoped = (SHOP_COMPANY_ID, SHOP_SOURCE, company_id)
    rows = {}
    platforms = None
    design = (survey or {}).get("_design", {})
    minima = design.get("minimum_specs", {})
    missing_color_count = 0
    ids = tuple(dict.fromkeys(part_ids))
    try:
        with closing(get_connection()) as connection:
            with connection.cursor(dictionary=True) as cursor:
                if ids:
                    placeholders = ", ".join("%s" for _ in ids)
                    cursor.execute(_SCOPED + f" AND p.part_id IN ({placeholders})", (*scoped, *ids))
                    rows.update((r["part_id"], r) for r in cursor.fetchall())
                if category or include_market:
                    where = []
                    params = list(scoped)
                    if category:
                        where.append("p.category=%s")
                        params.append(category)
                        if design.get("standard") and category in {"case", "psu", "gpu", "storage"}:
                            clause, args = _sourced_products([category])
                            where.append(clause)
                            params.extend(args)
                    if all_candidates and category in _PLATFORM_ALIASES and design.get("platforms"):
                        # The plan also includes reviewed QVL records outside the SQL table.
                        # Re-read current prices and support records for every selected product.
                        candidates = sorted({path[category] for path, _ in design["platforms"]})
                        where.append("p.part_id IN (" + ", ".join("%s" for _ in candidates) + ")")
                        params.extend(candidates)
                    elif (
                        all_candidates
                        and survey
                        and survey["mode"] == "new"
                        and category in _PLATFORM_ALIASES
                    ):
                        # A part must leave room in the total budget for at least one compatible
                        # platform and the expected cost of the other categories.
                        prices = design.get("minimum_prices", {}) | {
                            row["category"]: 0
                            if row["part_id"] == survey.get("_free_cooler")
                            else int(row["current_price"])
                            for row in rows.values()
                        }
                        reserve = cooling.fan_cost(survey) + sum(
                            prices.get(role, 0)
                            for role in CATEGORY_ORDER
                            if role not in _PLATFORM_ALIASES
                        )
                        clause, platform_params = _platform_query(
                            f"{_PLATFORM_ALIASES[category]}.part_id",
                            company_id,
                            rows,
                            category,
                            minima,
                            budget=survey["budget"] - reserve,
                        )
                        where.append("p.part_id IN (" + clause + ")")
                        params.extend(platform_params)
                    if include_market or (category == "cooler" and not all_candidates):
                        where.append("COALESCE(p.specs->>'$.cooling_type','') <> 'case_fan'")
                    if include_market:
                        for clause, args in _market_design_filters(design):
                            where.append(clause)
                            params.extend(args)
                    if query:
                        # The name, model number and JSON key have different MySQL collations.
                        where.append(
                            "LOCATE(LOWER(%s), LOWER(CONCAT_WS(' ', p.brand, p.name, "
                            "p.model_number, p.specs->>'$.chipset', p.specs->>'$._provenance.source_key')) "
                            "COLLATE utf8mb4_bin)>0"
                        )
                        params.append(query)
                    if budget is not None:
                        where.append("p.current_price<=%s")
                        params.append(budget)
                        for clause, required in _platform_filters(category, rows):
                            where.append(clause)
                            params.append(required)
                    statement = _SCOPED + "".join(" AND " + clause for clause in where)
                    if color:
                        cursor.execute(
                            "SELECT COUNT(*) AS missing FROM ("
                            + statement
                            + " AND COALESCE(p.specs->>'$.color','') IN ('','null')) uncolored",
                            tuple(params),
                        )
                        missing_color_count = cursor.fetchone()["missing"]
                        statement += " AND LOCATE(LOWER(%s), LOWER(p.specs->>'$.color'))>0"
                        params.append(color)
                    if include_market:
                        # Transfer one actual priced SKU per category to calculate its budget share.
                        statement = (
                            "SELECT * FROM (SELECT priced.*, ROW_NUMBER() OVER "
                            "(PARTITION BY category ORDER BY current_price, part_id) AS pos "
                            f"FROM ({statement}) priced) ranked WHERE pos=1"
                        )
                    elif all_candidates:
                        # Filters that require the assembled parts run in Python. Applying a
                        # price/evidence LIMIT first could discard every compatible option.
                        if survey and survey["mode"] == "new" and not design.get("standard"):
                            statement = (
                                "SELECT eligible.*, COALESCE((SELECT SUM(i.quantity) FROM quote_items i "
                                "JOIN quotes q ON q.quote_id=i.quote_id AND q.paid_at IS NOT NULL "
                                "WHERE i.part_id=eligible.part_id),0) AS sold_units "
                                f"FROM ({statement}) eligible"
                            )
                    else:
                        priority = (
                            _evidence_order(category, rows, params) if budget is not None else ""
                        )
                        statement += " ORDER BY " + priority + "p.current_price, p.part_id LIMIT %s"
                        params.append(limit)
                    cursor.execute(statement, tuple(params))
                    rows.update((r["part_id"], r) for r in cursor.fetchall())
                if include_market and survey and survey["mode"] == "new":
                    sql, args = _platform_query(
                        "DISTINCT cpu.part_id cpu, board.part_id motherboard, kit.part_id ram",
                        company_id,
                        {},
                        None,
                        minima,
                    )
                    cursor.execute(sql, tuple(args))
                    platforms = cursor.fetchall()
                    # Read the supported triples and their mounting options at the same prices.
                    keys = sorted({part_id for path in platforms for part_id in path.values()})
                    models = sorted(
                        {
                            model
                            for table in reviewed_documents.memory_tables()
                            for model in (
                                table["model"],
                                *(k["model_number"] for k in table["kits"]),
                            )
                        }
                    )
                    placeholders = ", ".join("%s" for _ in keys) or "NULL"
                    names = ", ".join("%s" for _ in models) or "NULL"
                    sources, source_args = ("p.category IN ('psu','case')", [])
                    if design.get("standard"):
                        sources, source_args = _sourced_products(["case", "psu", "gpu", "storage"])
                    cursor.execute(
                        _SCOPED
                        + f" AND (p.part_id IN ({placeholders}) OR p.category='cpu' OR {sources}"
                        f" OR p.model_number IN ({names})"
                        " OR (p.category='cooler' AND "
                        "COALESCE(p.specs->>'$.cooling_type','') <> 'case_fan'))",
                        (*scoped, *keys, *source_args, *models),
                    )
                    rows.update((r["part_id"], r) for r in cursor.fetchall())
            parts = [_part(row, company_id) for row in rows.values()]
            evidence = list_compatibility(connection, part_ids=list(rows)) if rows else []
            additional = list(reviewed_documents.memory_records(parts, evidence))
            if platforms is not None:
                platforms.extend(_reviewed_platforms(parts, evidence, additional, minima))
            evidence.extend(additional)
    except (mysql.connector.Error, ValueError, KeyError, TypeError, OSError) as error:
        raise PartsCatalogError(
            "부품 DB를 읽을 수 없습니다. 연결과 카탈로그 설정을 확인해 주세요."
        ) from error
    return CatalogSnapshot(parts, evidence, missing_color_count, platforms)
