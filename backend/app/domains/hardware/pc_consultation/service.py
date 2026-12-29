"""Shop-scoped consultation operations. Prices, identity and evidence come from the server."""

import re
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from itertools import batched, zip_longest
from time import monotonic
from urllib.parse import urlsplit

from app.domains.hardware.reviewed_fit import m2_drive

from . import (
    advisor,
    candidate_answers,
    conditions,
    cooling,
    designer,
    flow,
    intent,
    official_references,
    parts_db,
    quote_answers,
    reviewed_documents,
)
from .catalog import CATEGORY_ORDER, LABELS, cooler_checks, validate_selection
from .flow import InputError

# A slow model call may finish after this interval. Return its verified results
# before starting more calls. Completed decisions stay in the guest session.
_SHORTLIST_WORK_SECONDS = 15
_FIRST_PAGE_SIZE = 10

_CHECK_PARTS = {
    "CPU_SUPPORT": {"cpu", "motherboard"},
    "RAM_TYPE": {"ram", "motherboard"},
    "RAM_SLOTS": {"ram", "motherboard"},
    "RAM_CAPACITY": {"ram", "motherboard"},
    "RAM_FORM_FACTOR": {"ram", "motherboard"},
    "RAM_QVL": {"cpu", "ram", "motherboard"},
    "GPU_CLEARANCE": {"case", "gpu"},
    "GPU_BOARD": {"motherboard", "gpu"},
    "BOARD_CASE": {"motherboard", "case"},
    "COOLER_SOCKET": {"cooler", "cpu"},
    "COOLER_CLEARANCE": {"cooler", "case"},
    "COOLER_POWER": {"cooler", "cpu"},
    "CASE_FANS": {"case", "cooler"},
    "STORAGE_INTERFACE": {"storage", "motherboard"},
    "PSU_CASE": {"psu", "case"},
    "PSU_CAPACITY": {"cpu", "gpu", "psu"},
    "PSU_CLEARANCE": {"psu", "case"},
    "GPU_POWER_CONNECTORS": {"psu", "gpu"},
}


def _read(**options):
    return parts_db.load_catalog(parts_db.SHOP_COMPANY_ID, **options)


def _public(row):
    return {
        k: row[k]
        for k in (
            "source_key",
            "category",
            "brand",
            "name",
            "specs",
            "currency",
            "price_status",
            "price_basis",
            "data_status",
            "price_checked_at",
            "power_draw_w",
            "power_status",
            "image_url",
        )
    } | {"part_id": row["id"], "current_price": row["price"]}


def _memory_request(survey):
    """Do not use a stock profile to answer a request for a particular speed or tuning."""
    requests = [
        survey.get("problemNote", ""),
        "RAM " + survey.get("_preferences", {}).get("ram", ""),
        *(
            turn.get("content", "")
            for turn in survey.get("_history", [])
            if turn.get("role") == "user"
        ),
    ]
    return any(
        re.search(
            r"(?<![a-z])(?:xmp|expo|aemp|oc)(?![a-z])|오버\s*클럭|램\s*오버|overclock|"
            r"(?:ddr[45]|램|메모리|ram)\s*(?:은|는|을|를)?\s*(?:속도|클럭|타이밍|오버|[ -]*[3-9]\d{3})|"
            r"[3-9]\d{3}\s*(?:mt|mhz|메가|램|메모리|ram|클럭)|(?<![a-z])cl\s*\d{2}(?!\d)",
            text.replace(",", ""),
            re.I,
        )
        for text in requests
    )


def _default_memory(survey):
    return (
        survey.get("_design", {}).get("default_memory", False)
        and survey["mode"] == "new"
        and not _memory_request(survey)
    )


def _platform_budgets(market, survey=None):
    """Price a supported platform with documented cooling and room to mount it."""
    parts = {p["id"]: p for p in market.parts}
    config = survey or {"mode": "new", "budget": 0}
    default_memory = _default_memory(config)
    ordered = sorted(market.parts, key=lambda p: (p["price"], p["id"]))
    coolers = [p for p in ordered if p["category"] == "cooler" and not cooling.is_fan(p)]
    supplies = [p for p in ordered if p["category"] == "psu" and p["specs"].get("length_mm")]
    cases = [p for p in ordered if p["category"] == "case" and p["specs"].get("max_psu_length_mm")]
    by_cpu = {}
    mounting = {}
    # CPU support and QVL are board-specific. Keep all other evidence, including
    # conflicts between two parts neither of which is the motherboard.
    by_board = {}
    shared = []
    for record in market.compatibility:
        if record["check_type"] in {"CPU_SUPPORT", "MEMORY_QVL"}:
            by_board.setdefault(record["part_a_id"], []).append(record)
        else:
            shared.append(record)
    snapshots = {}
    for path in market.platforms:
        rows = {role: parts[pid] for role, pid in path.items()}
        cpu = rows["cpu"]
        if cpu["id"] not in by_cpu:
            by_cpu[cpu["id"]] = [
                unit
                for unit in coolers
                if all(check["result"] == "PASS" for check in cooler_checks(cpu, unit))
            ]
        if not by_cpu[cpu["id"]]:
            continue
        board = path["motherboard"]
        if board not in snapshots:
            snapshots[board] = parts_db.CatalogSnapshot(
                market.parts, [*shared, *by_board.get(board, ())]
            )
        snapshot = snapshots[board]
        checks = _evaluate(config, rows, set(), snapshot, run_graph=False)["checks"]
        if (
            any(_blocking(c) for c in checks)
            or not _memory_support(checks)
            or (
                default_memory
                and any(c["code"] == "RAM_QVL" and c["status"] != "PASS" for c in checks)
            )
            or not any(
                c["code"] == "CPU_SUPPORT" and c["status"] == "PASS" and c["sources"]
                for c in checks
            )
        ):
            continue
        prices = {role: row["price"] for role, row in rows.items()}
        best = None
        for unit in by_cpu[cpu["id"]]:
            cost = 0 if cooling.free_mode(cpu, unit, None) else unit["price"]
            key = path["motherboard"], unit["id"]
            if key not in mounting:
                mounting[key] = _mounting_prices(
                    snapshot, rows["motherboard"], unit, supplies, cases
                )
            if fit := mounting[key]:
                proposal = {**prices, "cooler": cost, **fit}
                if best is None or sum(proposal.values()) < sum(best.values()):
                    best = proposal
        if best:
            yield path, best


def _mounting_prices(market, board, unit, supplies, cases):
    best = None
    base = {"motherboard": board, "cooler": unit}
    # A front radiator shares clearance with the GPU.
    if unit["specs"].get("radiator_size_mm") and (
        card := next((p for p in market.parts if p["category"] == "gpu"), None)
    ):
        base["gpu"] = card

    def fits(rows):
        fit = _evaluate(
            {"mode": "new", "budget": 0}, rows, set(), market, run_graph=False, scope="case"
        )
        return not any(_blocking(c) for c in fit["checks"])

    for case in cases:
        if not supplies or (best and supplies[0]["price"] + case["price"] >= sum(best.values())):
            break
        rows = {**base, "case": case}
        if not fits(rows):
            continue
        for supply in supplies:
            if best and supply["price"] + case["price"] >= sum(best.values()):
                break
            if fits({**rows, "psu": supply}):
                best = {"psu": supply["price"], "case": case["price"]}
                break
    return best


def _affordable_platform(design, ids, available):
    # The UI carries savings forward. Future shares cannot pay for an earlier step.
    for path, prices in design["platforms"]:
        if any(ids.get(role, pid) != pid for role, pid in path.items()):
            continue
        spare = available
        for role in CATEGORY_ORDER:
            if role in prices and role not in ids:
                spare += design["allocations"][role] - prices[role]
                if spare < 0:
                    break
        else:
            return True
    return False


def _gpu_limit(survey):
    if "_conditions" in survey:
        return survey["_conditions"].get("gpu_krw")
    return quote_answers.budget_plan(
        "", survey.get("_history", []), survey["budget"], note=survey.get("problemNote", "")
    ).get("confirmed_gpu_krw")


def plan(survey):
    flow.money(survey.get("budget"))
    owned = flow.owned(survey)
    rows = _resolve(_read(part_ids=owned.values()), owned) if owned else {}
    brand, integrated, note = conditions.build_options(survey)
    if integrated and (set(survey["purposes"]) != {"other"} or _gpu_limit(survey)):
        raise InputError(
            "내장 그래픽만 사용하려면 사무용만 선택하고 외장 GPU 예산을 해제해 주세요."
        )
    inputs = {**survey, "problemNote": note}
    design = designer.design(inputs, rows)
    if "_conditions" in inputs:
        survey["_conditions"] = inputs["_conditions"]
    if design.get("survey_note") == note:
        design["survey_note"] = survey.get("problemNote", "").strip()
    if brand:
        design["cpu_brand"] = brand
    if integrated:
        design["integrated"] = True
        design["default_memory"] = not _memory_request(survey)
        design["reasons"].pop("gpu")
        design["weights"].pop("gpu")
        design["minimum_specs"].pop("gpu", None)
        design["required_gpu_chipset"] = None
        design["reasons"]["cpu"] = "내장 그래픽 및 메인보드 영상 출력 확인"
    planned = design
    if (
        not design.get("required_gpu_chipset")
        and not _memory_request(survey)
        and (minima := designer.catalog_minima({**survey, "_design": design}))
    ):
        if integrated:
            minima.pop("gpu", None)
        planned = {**design, "standard": True, "minimum_specs": minima, "requires_ssd": True}
    market = _read(include_market=True, survey={**survey, "_design": planned})
    if market.platforms is not None:
        design = planned
        # Later candidate and quote requests do not carry the initial chat history.
        design["default_memory"] = not _memory_request(survey)
    if brand or integrated:
        parts = {p["id"]: p for p in market.parts}
        if market.platforms is not None:
            paths = [
                path
                for path in market.platforms
                if (not brand or parts[path["cpu"]]["brand"] == brand)
                and (
                    not integrated
                    or reviewed_documents.integrated_display(
                        parts[path["cpu"]], parts[path["motherboard"]]
                    )
                )
            ]
            market = replace(market, platforms=paths)
        if integrated:
            market = replace(market, parts=[p for p in market.parts if p["category"] != "gpu"])
    if excluded := survey.get("_conditions", {}).get("exclude"):
        market = replace(
            market, parts=[row for row in market.parts if not conditions.matches(row, excluded)]
        )
        if market.platforms is not None:
            allowed = {row["id"] for row in market.parts}
            market.platforms = [p for p in market.platforms if allowed.issuperset(p.values())]
    config = {**survey, "_design": design}
    standard = designer.uses_catalog_rules(config)
    prices = {}
    game_cards = []
    for row in market.parts:
        role, price = row["category"], row["price"]
        if standard and role in {"gpu", "storage"} and not designer.catalog_goal(config, row)[0]:
            continue
        if standard and role == "gpu" and (example := designer._game_match(config, row)):
            game_cards.append((price, row["id"], example["chunk_key"]))
        prices[role] = min(prices.get(role, price), price)
    if game_cards:
        # Match the CPU to the same example as the card reserved in the budget.
        design["game_reference"] = min(game_cards)[2]
    if market.platforms is not None:
        if standard:
            supported = {
                p["id"]
                for p in market.parts
                if p["category"] == "cpu" and designer.catalog_goal(config, p)[0]
            }
            market.platforms = [p for p in market.platforms if p["cpu"] in supported]
        paths = list(_platform_budgets(market, config))
        if not paths:
            if integrated:
                raise InputError(
                    f"{brand or ''} 내장 그래픽과 영상 출력 단자, 호환 부품 재고를 모두 확인한 조합이 없습니다. CPU 조건 또는 외장 그래픽 사용 여부를 확인해 주세요."
                )
            if brand:
                raise InputError(
                    f"{brand} CPU 조건에 맞는 조합이 없습니다. 메인보드·RAM의 재고와 호환 근거, 냉각 조건을 함께 확인해야 합니다. 다른 브랜드로 변경하지 않았습니다."
                )
            raise InputError(
                "설계 조건과 CPU 지원·RAM QVL·냉각 및 장착 근거를 함께 충족하는 조합이 없습니다. "
                "CPU와 RAM 조건을 조정하거나 판매점에 호환 자료를 요청해 주세요."
            )
        design["platforms"] = paths
        prices.update(min((cost for _, cost in paths), key=lambda cost: sum(cost.values())))
    roles = list(design["reasons"])
    absent = [LABELS[r] for r in roles if r not in prices]
    if absent:
        raise InputError(
            "판매처에서 설계 근거와 가격을 함께 확인할 수 없는 분류입니다. " + ", ".join(absent)
        )
    design["minimum_prices"] = {r: prices[r] for r in roles}
    minimum_total = sum(design["minimum_prices"].values())
    if market.platforms and minimum_total > survey["budget"]:
        raise InputError(
            f"현재 설계의 호환 조합과 나머지 부품의 최저가 합계는 {minimum_total:,}원입니다. "
            "총예산이나 목표 성능을 조정해 주세요."
        )
    locked = {}
    if survey["mode"] == "new" and "gpu" in roles:
        amount = _gpu_limit(survey)
        if amount:
            other_minimum = minimum_total - prices["gpu"]
            if amount < prices["gpu"] or amount + other_minimum > survey["budget"]:
                raise InputError(
                    f"확정한 그래픽카드 예산은 {amount:,}원입니다. "
                    f"그래픽카드 최저가 {prices['gpu']:,}원과 나머지 부품 최소 비용 "
                    f"{other_minimum:,}원을 고려해 그래픽카드 예산이나 총예산을 조정해 주세요."
                )
            locked["gpu"] = amount
    design["allocations"] = flow.allocations(
        survey["budget"], roles, design["weights"], locked, minimums=design["minimum_prices"]
    )
    survey["_design"] = design
    return {
        "steps": roles,
        "reasons": design["reasons"],
        "criteria": [],
        "allocations": design["allocations"],
    }


def search_parts(category, query):
    flow.category(category)
    if not isinstance(query, str) or len(query) > 200:
        raise InputError("부품 검색어는 200자 이내로 입력해 주세요.")
    return [_public(row) for row in _read(category=category, query=query.strip(), limit=20).parts]


def _ids(survey, selected):
    roles, _ = flow.steps(survey)
    chosen = flow.part_ids(selected)
    if set(chosen).difference(roles):
        raise InputError("이번 상담에서 선택한 분류의 부품만 사용할 수 있습니다.")
    owned = flow.owned(survey)
    return owned | chosen, {
        role: key
        for role, key in chosen.items()
        if owned.get(role) != key or (role == "cooler" and survey.get("_free_cooler") == key)
    }


def _resolve(snapshot, ids):
    indexed = {row["id"]: row for row in snapshot.parts}
    if any(key not in indexed or indexed[key]["category"] != role for role, key in ids.items()):
        raise InputError("선택한 상품의 업체, 분류 또는 현재 가격을 확인할 수 없습니다.")
    if "cooler" in ids and cooling.is_fan(indexed[ids["cooler"]]):
        raise InputError("케이스 팬은 추가 팬으로 선택해 주세요.")
    return {role: indexed[key] for role, key in ids.items()}


def _raw_checks(survey, rows, snapshot):
    ids = {role: row["id"] for role, row in rows.items()}
    return validate_selection(
        ids,
        rows.values(),
        snapshot.compatibility,
        default_memory=_default_memory(survey),
        integrated=survey.get("_design", {}).get("integrated", False),
    )


def _blocking(check):
    if check["status"] in ("PASS", "PENDING"):
        return False
    if check["code"] == "GPU_POWER_CONNECTORS" and check["status"] == "CONDITIONAL":
        return False
    # Retain documented conditions for manual review. New build quotes require PASS.
    documented_qvl = (
        check["code"] == "RAM_QVL"
        and check["status"] == "CONDITIONAL"
        and any(
            s.get("url", "").startswith("https://")
            and (
                s.get("chunk_key", "").startswith("DB-COMPAT-")
                or any(
                    row["chunk_key"] == s.get("chunk_key") and row["source_url"] == s["url"]
                    for row in reviewed_documents.memory_tables()
                )
            )
            for s in check.get("sources", [])
        )
    )
    return not documented_qvl


def _memory_support(checks):
    return next(
        (
            c["sources"]
            for c in checks
            if c["code"] == "RAM_QVL"
            and c["status"] in {"PASS", "CONDITIONAL"}
            and not _blocking(c)
        ),
        [],
    )


def _fit_checks(role, checks):
    return [
        {key: check[key] for key in ("code", "status", "message")}
        for check in checks
        if role in _CHECK_PARTS.get(check["code"], ())
    ]


def _result(raw):
    checks = []
    for row in raw:
        sources = row.get("sources", [])
        checks.append(
            {
                "code": row["check_type"],
                "status": row["result"],
                "message": row["reason"],
                "sources": sources,
                "source": ", ".join(s["title"] for s in sources),
            }
        )
    statuses = {check["status"] for check in checks}
    status = next(
        (s for s in ("FAIL", "UNKNOWN", "CONDITIONAL") if s in statuses),
        "PASS",
    )
    return {"status": status, "checks": checks, "basis": "api"}


def _evaluate(survey, rows, buy, snapshot, *, run_graph, scope=None):
    raw = _raw_checks(survey, cooling.check_rows(rows, survey), snapshot)
    if fans := survey.get("_fans"):
        check = cooling.case_fit(rows, fans)
        if run_graph and "case" not in rows and survey["mode"] == "replacement":
            check.update(
                result="UNKNOWN", reason="추가 팬 장착을 확인하려면 보유 케이스가 필요합니다."
            )
        raw.append(check)
    if any(c["check_type"] == "PSU_CAPACITY" and c["result"] == "PASS" for c in raw):
        for check in raw:
            if check["check_type"] == "GPU_POWER_CONNECTORS" and check["result"] == "UNKNOWN":
                # The supply meets the load. An unknown 16-pin cable wattage remains conditional.
                check["result"] = "CONDITIONAL"
    if scope:
        raw = [
            c
            for c in raw
            if c["check_type"] not in _CHECK_PARTS
            or scope in _CHECK_PARTS[c["check_type"]]
            or (c["check_type"] == "PSU_CAPACITY" and "psu" in rows)
            or c["result"] == "FAIL"
        ]
    if run_graph:
        originals = {r["id"]: r for r in snapshot.parts}
        owned = flow.owned(survey)
        assembly = _result(raw)["checks"]
        for role in buy:
            if floor_reason := designer.below_minimum(survey, rows[role]):
                raw.append(
                    {
                        "check_type": "PERFORMANCE_" + role.upper(),
                        "result": "FAIL",
                        "reason": floor_reason,
                    }
                )
                continue
            accepted, reason, sources = designer.assess(
                {**survey, "mode": "new"}
                if role == "cooler" and survey.get("_free_cooler")
                else survey,
                role,
                [rows[role]],
                originals.get(owned.get(role)),
                selected=rows,
                fit_checks={rows[role]["id"]: _fit_checks(role, assembly)},
                memory_support={rows[role]["id"]: _memory_support(assembly)}
                if role == "ram"
                else None,
            )[0]
            if not accepted:
                code = "PREFERENCE_" if role in survey.get("_preferences", {}) else "PERFORMANCE_"
                raw.append(
                    {
                        "check_type": code + role.upper(),
                        "result": "FAIL",
                        "reason": reason,
                        "sources": sources,
                    }
                )
    required = set(flow.build_roles(survey))
    if survey["mode"] == "new" and len(rows) < len(required):
        for check in raw:
            missing = (_CHECK_PARTS.get(check["check_type"], set()) & required) - rows.keys()
            if "gpu" not in required and check["check_type"] in {"GPU_BOARD", "GPU_CLEARANCE"}:
                missing = {"cpu", "motherboard"} - rows.keys()
            if missing and check["result"] == "UNKNOWN":
                check["result"] = "PENDING"
                check["reason"] = (
                    ", ".join(LABELS[r] for r in CATEGORY_ORDER if r in missing)
                    + " 선택 후 검사합니다."
                )
    payable = {k for k in buy if k != "cooler" or rows[k]["id"] != survey.get("_free_cooler")}
    total = sum(rows[role]["price"] for role in payable) + cooling.fan_cost(survey)
    if total > survey["budget"]:
        raw.append(
            {
                "check_type": "BUDGET",
                "result": "FAIL",
                "reason": f"선택한 부품이 총예산을 {total - survey['budget']:,}원 초과합니다.",
            }
        )
    result = _result(raw)
    if run_graph and set(rows) == required and ("gpu" in required or result["status"] != "FAIL"):
        # 단순 상담의 첫 요청에서 완성 견적용 LangGraph를 초기화하지 않는다.
        from .complete import inspect_build

        result.update(inspect_build(survey, list(rows.values()), payable, raw))
        if result["workflow_status"] != "completed":
            if result["status"] != "FAIL":
                result["status"] = "UNKNOWN"
            result["checks"].append(
                {
                    "code": "QUOTE_WORKFLOW",
                    "status": "UNKNOWN",
                    "message": result["workflow_reason"],
                }
            )
    if (
        run_graph
        and result.get("workflow_status") in (None, "completed")
        and result["status"] != "FAIL"
    ):
        for check in result["checks"]:
            involved = _CHECK_PARTS.get(check["code"], set())
            if involved.intersection(buy) and _blocking(check):
                result.update(workflow_status="needs_revision", workflow_reason=check["message"])
                break
    return result


def validate(survey, selected):
    survey = cooling.resolve(survey, selected, _read)
    ids, buy = _ids(survey, selected)
    snapshot = _read(part_ids=set(ids.values()) | set(flow.owned(survey).values()))
    return _evaluate(survey, _resolve(snapshot, ids), buy, snapshot, run_graph=True)


def _storage_group(row):
    specs = row["specs"]
    protocol, _ = m2_drive(specs) if specs.get("type") == "SSD" else (None, None)
    return {"pcie": 0, "sata": 1}.get(protocol, 2)


def candidates(
    payload, *, validation_stage=nullcontext, lowest_price=False, explanation=None, gpu_target=None
):
    survey = payload["survey"]
    role = flow.category(payload["category"])
    selected = payload.get("selected", {})
    # Choosing a new cooling configuration starts with a fresh fan basket.
    survey = cooling.resolve(
        {**survey, "_cooling": {}} if role == "cooler" else survey, selected, _read
    )
    roles, _ = flow.steps(survey)
    if role not in roles:
        raise InputError("현재 상담 대상에 포함되지 않은 분류입니다.")
    budget = flow.money(payload["budget"], allow_zero=True)
    ids, buy = _ids(survey, payload.get("selected", {}))
    color = (payload.get("color") or "").strip().lower()
    color = {"흰색": "white", "화이트": "white", "검은색": "black", "블랙": "black"}.get(
        color, color
    )
    previous = flow.owned(survey).get(role)
    upgrade = (
        role in {"gpu", "cpu"} and payload.get("note") == "현재 선택 부품보다 성능이 높은 후보"
    )
    if upgrade and role not in selected:
        raise InputError("성능을 비교할 현재 견적의 부품이 필요합니다.")
    if upgrade and role == "gpu" and survey["mode"] == "new" and (limit := _gpu_limit(survey)):
        budget = min(budget, limit)
    if (
        role == "ram"
        and survey["_design"].get("platforms")
        and (note := payload.get("note"))
        and _memory_request({"problemNote": note})
    ):
        raise InputError("요청한 메모리 속도는 기본 설정과 별도로 판매점의 확인이 필요합니다.")
    standard = designer.uses_catalog_rules(survey)
    snapshot = _read(
        category=role,
        part_ids=set(ids.values()) | ({previous} if previous else set()),
        budget=None if role == "cooler" else budget,
        color=color,
        survey={**survey, "_design": {**survey["_design"], "standard": standard}},
        all_candidates=True,
    )
    known = _resolve(snapshot, ids)
    for selected_role, row in known.items():
        if (
            selected_role in buy
            and selected_role != role
            and (reason := designer.below_minimum(survey, row))
        ):
            raise InputError(f"{LABELS[selected_role]} 선택을 다시 확인해 주세요. {reason}")
    other_cost = sum(
        known[k]["price"] for k in buy if k != role and known[k]["id"] != survey.get("_free_cooler")
    )
    available = min(budget, survey["budget"] - other_cost - cooling.fan_cost(survey))
    original = (
        known[role] if upgrade else next((r for r in snapshot.parts if r["id"] == previous), None)
    )
    passed = []
    reasons = {}
    is_new = survey["mode"] == "new"
    sort_sales = is_new and not lowest_price and not standard
    first_model_page = sort_sales and role in {"cpu", "storage"}
    prefer_m2 = role == "storage" and not lowest_price
    platform_cost = {}
    if standard and not lowest_price and role in {"cpu", "motherboard", "ram"}:
        # A cheaper CPU alone can require a more expensive board or memory kit.
        for path, cost in survey["_design"]["platforms"]:
            if all(ids.get(k, v) == v for k, v in path.items() if k != role):
                price = sum(cost.values())
                platform_cost[path[role]] = min(price, platform_cost.get(path[role], price))
    ordered = sorted(
        snapshot.parts,
        key=lambda r: (
            not conditions.matches(r, survey.get("_conditions", {}).get("prefer"))
            if not lowest_price
            else False,
            not designer._game_match(survey, r)
            if standard and not lowest_price and role == "cpu" and r["category"] == "cpu"
            else False,
            platform_cost.get(r["id"], 0),
            not r["specs"].get("directx_12_ultimate_source_url")
            if standard and not lowest_price and role == "gpu" and "image" in survey["purposes"]
            else False,
            _storage_group(r) if prefer_m2 else 0,
            -r.get("sold_units", 0) if sort_sales else 0,
            r["price"],
            r["id"],
        ),
    )
    if not lowest_price and not standard and len(ordered) > _FIRST_PAGE_SIZE:
        # Give distinct price bands representation before the timed/paged model review.
        eligible_prices = sorted(
            {
                row["price"]
                for row in ordered
                if row["category"] == role and row["price"] <= available
            }
        )
        if len(eligible_prices) > _FIRST_PAGE_SIZE:
            bands = [[] for _ in range(_FIRST_PAGE_SIZE)]
            band = {
                price: i * len(bands) // len(eligible_prices)
                for i, price in enumerate(eligible_prices)
            }
            for row in ordered:
                bands[band.get(row["price"], 0)].append(row)
            ordered = [row for group in zip_longest(*bands) for row in group if row is not None]
    families = None
    if role == "gpu" and not standard and not upgrade and (is_new or original):
        families = designer.screen_gpu_families(
            survey,
            [
                r
                for r in ordered
                if r["category"] == role
                and r["id"] != previous
                and r["price"] <= available
                and not designer.below_minimum(survey, r)
            ],
            original,
        )
    rejected = 0

    def reject(row, message):
        reasons[message] = reasons.get(message, 0) + 1
        if explanation is not None and len(explanation["excluded"]) < 128:
            explanation["excluded"].append((row["name"], message))

    if explanation is not None:
        explanation.update(category=role, budget=available, color=color, excluded=[])
    coolers = None
    if is_new and role == "cpu" and "cooler" not in known and not standard:
        coolers = [
            unit
            for unit in _read(category="cooler", all_candidates=True).parts
            if unit["category"] == "cooler" and not cooling.is_fan(unit)
        ]

    fitting_cases = None
    base_case_reason = ""

    def case_blockers(config, rows, case):
        fit = _evaluate(
            config,
            {**rows, "case": case},
            (rows.keys() & (set(buy) | {role})) | {"case"},
            case_catalog,
            run_graph=False,
            scope="case",
        )
        return [check["message"] for check in fit["checks"] if _blocking(check)]

    if (
        is_new
        and "case" not in known
        and (
            role == "psu"
            or (
                role == "cooler"
                and "motherboard" in known
                and ("gpu" in known or "gpu" not in roles)
            )
            or (role == "gpu" and {"cpu", "motherboard", "ram"} <= known.keys())
        )
    ):
        # Include both endpoints of any catalog conflict in the lookahead.
        case_catalog = _read(
            category="case",
            all_candidates=True,
            part_ids=[r["id"] for r in snapshot.parts],
            survey=survey if standard else None,
        )
        cases = [r for r in case_catalog.parts if r["category"] == "case"]
        fitting_cases = cases
        if role == "psu":
            base = {k: v for k, v in known.items() if k != role}
            fitting_cases = []
            closest = []
            for case in cases:
                blockers = case_blockers(survey, base, case)
                if not blockers:
                    fitting_cases.append(case)
                elif not closest or len(blockers) < len(closest):
                    closest = blockers
                    base_case_reason = f"{case['name']} · {blockers[0]}"

    def case_obstacle(config, rows):
        if fitting_cases is None:
            return ""
        closest = []
        reason = base_case_reason if not fitting_cases else ""
        for case in fitting_cases:
            if (fans := config.get("_fans")) and (
                mount := cooling.case_fit({**rows, "case": case}, fans)
            )["result"] != "PASS":
                reason = reason or mount["reason"]
                continue
            blockers = case_blockers(config, rows, case)
            if not blockers:
                return ""
            if not closest or len(blockers) < len(closest):
                closest = blockers
                reason = f"{case['name']} · {blockers[0]}"
        return "예산과 장착 조건을 충족하는 케이스를 찾지 못했습니다." + (
            f" {reason}" if reason else ""
        )

    closest_case = []
    missing_psu_dimensions = Counter()

    def compatible(catalog_rows):
        nonlocal rejected, closest_case
        for row in catalog_rows:
            if cooling.is_fan(row):
                continue
            if row["category"] != role or row["id"] == previous or row["price"] > available:
                continue
            if upgrade and row["id"] == original["id"]:
                continue
            if color and color not in str(row["specs"].get("color", "")).lower():
                continue
            if floor_reason := designer.below_minimum(survey, row):
                reject(row, floor_reason)
                rejected += 1
                continue
            if (
                standard
                and role == "cooler"
                and not (known.get("cpu") and designer.cooling_evidence(known["cpu"], row))
            ):
                reject(row, "해당 CPU와 쿨러의 냉각 근거가 없습니다.")
                rejected += 1
                continue
            if (
                role in {"cpu", "motherboard", "ram"}
                and not lowest_price
                and survey["_design"].get("platforms")
                and not _affordable_platform(
                    survey["_design"], {**ids, role: row["id"]}, available - row["price"]
                )
            ):
                reject(
                    row,
                    "배정 예산 안에서 제조사 지원 보드·RAM과 냉각·장착 조건을 함께 맞출 수 없습니다.",
                )
                rejected += 1
                continue
            if coolers is not None and not any(
                (
                    unit["price"] <= survey["budget"] - other_cost - row["price"]
                    or cooling.free_mode(row, unit, None)
                )
                and all(c["result"] == "PASS" for c in cooler_checks(row, unit))
                for unit in coolers
            ):
                reject(row, "예산 내에서 소켓과 냉각 성능을 확인할 수 있는 CPU 쿨러가 없습니다.")
                rejected += 1
                continue
            if (
                families is not None
                and (family := designer.gpu_family(row))
                and family not in families
            ):
                reject(row, "설문 목표로 검토한 GPU 칩셋·메모리 범위에 들지 않습니다.")
                rejected += 1
                continue
            rows = {**known, role: row}
            validation = _evaluate(
                survey, rows, {*buy, role}, snapshot, run_graph=False, scope=role
            )
            unresolved = [c for c in validation["checks"] if _blocking(c)]
            if (
                survey["_design"].get("platforms")
                and role == "ram"
                and not unresolved
                and any(
                    c["code"] == "RAM_QVL" and c["status"] == "CONDITIONAL"
                    for c in validation["checks"]
                )
            ):
                reject(
                    row,
                    "요청한 메모리 설정의 호환 근거가 부족합니다. 기본 속도 구성을 선택하거나 판매점에 설정 확인을 요청해 주세요.",
                )
                rejected += 1
                continue
            if unresolved:
                if role == "case" and len(unresolved) == 1:
                    check = unresolved[0]
                    if check["code"] == "PSU_CLEARANCE" and check["status"] == "UNKNOWN":
                        missing_psu_dimensions[check["message"]] += 1
                if role == "case" and (not closest_case or len(unresolved) < len(closest_case)):
                    closest_case = [f"{row['name']} · {c['message']}" for c in unresolved]
                message = unresolved[0]["message"]
                reject(row, message)
                rejected += 1
                continue
            if obstacle := case_obstacle(survey, rows):
                reject(row, obstacle)
                rejected += 1
                continue
            yield row, validation

    ranked_count = 0

    def rank_new_candidates():
        nonlocal ranked_count
        page = passed[ranked_count:]
        if not page:
            return False
        designer.recommend(survey, role, page, available)
        ranked_count = len(passed)
        if not page[0]["recommended"]:
            return False
        passed.insert(0, passed.pop(passed.index(page[0])))
        return True

    with validation_stage():
        assessments = survey.setdefault("_assessments", {})
        cached_before = len(assessments)
        started = monotonic()
        candidates_to_assess = compatible(ordered)
        if role == "cooler" and not lowest_price and not standard:
            # Give both cooling methods a place before the result/time limits.
            air = compatible(r for r in ordered if not r["specs"].get("radiator_size_mm"))
            liquid = compatible(r for r in ordered if r["specs"].get("radiator_size_mm"))
            candidates_to_assess = (
                item for pair in zip_longest(air, liquid) for item in pair if item
            )
        for batch in batched(candidates_to_assess, _FIRST_PAGE_SIZE, strict=False):
            decisions = designer.assess(
                survey,
                role,
                [r for r, _ in batch],
                original,
                selected=known,
                fit_checks={r["id"]: _fit_checks(role, v["checks"]) for r, v in batch},
                memory_support={r["id"]: _memory_support(v["checks"]) for r, v in batch}
                if role == "ram"
                else None,
            )
            for (row, validation), (accepted, reason, sources) in zip(
                batch, decisions, strict=True
            ):
                if accepted and upgrade and standard:
                    # 상향 판정과 기존 카탈로그 목표를 모두 통과해야 견적 재검증이 가능하다.
                    accepted, goal, references = designer.catalog_goal(survey, row)
                    reason = f"{reason} {goal}" if accepted else goal
                    sources = [*sources, *references]
                if not accepted:
                    reject(row, reason)
                    rejected += 1
                    continue
                validation["checks"].append(
                    {"code": "DESIGN_GOAL", "status": "PASS", "message": reason, "sources": sources}
                )
                passed.append(
                    {
                        "part": _public(row),
                        "validation": validation,
                        "recommended": False,
                        "reason": "",
                    }
                )
                if len(passed) == parts_db.CANDIDATE_LIMIT:
                    break
            if (
                len(passed) == parts_db.CANDIDATE_LIMIT
                or (gpu_target is not None and len(passed) >= gpu_target)
                or (first_model_page and len(passed) >= _FIRST_PAGE_SIZE)
                or (
                    gpu_target is None
                    and passed
                    and len(assessments) > cached_before
                    and monotonic() - started >= _SHORTLIST_WORK_SECONDS
                )
            ):
                if lowest_price or role == "cooler":
                    break
                # A page can pass assembly checks but lack a source-backed recommendation.
                if rank_new_candidates() or len(passed) == parts_db.CANDIDATE_LIMIT:
                    break
    sort_label = "예산 내 목표 적합성 · 검색 근거와 호환성 검증"
    if passed and lowest_price:
        sort_label = "예산 조정용 호환 후보 중 낮은 가격순"
        if survey["_design"].get("platforms"):
            designer.recommend(survey, role, passed, available)
        else:
            passed[0].update(recommended=True, reason=sort_label)
    elif ranked_count < len(passed) and role != "cooler":
        rank_new_candidates()
    fan_options = []
    if role == "cooler" and not lowest_price:
        fan_rows = [
            r
            for r in ordered
            if cooling.fan_ready(r)
            and r["price"] <= available
            and (
                "case" not in known
                or cooling.case_fit({"case": known["case"]}, [(r, 1)])["result"] == "PASS"
            )
        ]
        fan_options = [_public(r) for r in fan_rows]
        cpu = known.get("cpu")
        # Free options still require a documented thermal and physical fit.
        # An included SKU is referenced by source identity, independent of local DB IDs.
        for row in snapshot.parts:
            if row["category"] != role or cooling.is_fan(row):
                continue
            mode = cooling.free_mode(cpu, row, previous)
            if not mode:
                continue
            free_survey = {**survey, "_free_cooler": row["id"]}
            rows = {**known, role: row}
            validation = _evaluate(
                free_survey,
                rows,
                {*buy, role},
                snapshot,
                run_graph=False,
                scope=role,
            )
            if not cpu or any(_blocking(c) for c in validation["checks"]):
                continue
            if case_obstacle(free_survey, rows):
                continue
            accepted, why, _ = designer.assess(
                {**survey, "mode": "new"},
                role,
                [row],
                None,
                selected=known,
                fit_checks={row["id"]: _fit_checks(role, validation["checks"])},
            )[0]
            if accepted:
                passed = [option for option in passed if option["part"]["part_id"] != row["id"]]
                passed.insert(
                    0,
                    {
                        "part": _public(row) | {"current_price": 0},
                        "cooling_mode": mode,
                        "validation": validation,
                        "recommended": False,
                        "reason": why,
                    },
                )
        if passed:
            indexed = {r["id"]: r for r in snapshot.parts}
            eligible_fans = []
            for option in [] if standard else passed:
                unit = option["part"]
                free_id = (
                    unit["part_id"] if option.get("cooling_mode") in ("bundled", "reuse") else None
                )
                eligible = []
                for i, fan in enumerate(fan_rows):
                    if unit["current_price"] + fan["price"] > available:
                        continue
                    fan_survey = {**survey, "_fans": [(fan, 1)], "_free_cooler": free_id}
                    rows = {**known, "cooler": indexed[unit["part_id"]]}
                    combined = _evaluate(
                        fan_survey,
                        rows,
                        {*buy, role},
                        snapshot,
                        run_graph=False,
                        scope=role,
                    )
                    if not any(_blocking(c) for c in combined["checks"]) and not case_obstacle(
                        fan_survey, rows
                    ):
                        eligible.append(i)
                eligible_fans.append(eligible)
            if standard:
                source = designer.cooling_evidence(cpu, passed[0]["part"])
                choice = designer.CoolingChoice(
                    index=0, reason=source["text"], liquid_alternative=None, additional_fan=None
                )
            else:
                choice = designer.choose_cooling(survey, known, passed, fan_options, eligible_fans)
            for option in passed:
                option["recommended"] = False
            for pick in (choice, choice.liquid_alternative):
                if pick:
                    passed[pick.index].update(recommended=True, reason=pick.reason)
            passed.insert(0, passed.pop(choice.index))
            passed.sort(key=lambda option: not option["recommended"])
            if fan := choice.additional_fan:
                fit = cooling.case_fit(
                    {**known, "cooler": passed[0]["part"]}, [(fan_rows[fan.index], 1)]
                )
                passed.append(
                    {
                        "part": fan_options[fan.index],
                        "recommended": True,
                        "reason": fan.reason,
                        "validation": _result([fit]),
                    }
                )
            primary = passed[0]
            if cpu and (thermal := designer.cooling_evidence(cpu, primary["part"])):
                primary["validation"]["checks"].append(
                    {
                        "code": "DESIGN_RANK",
                        "status": "PASS",
                        "message": primary["reason"],
                        "sources": [thermal],
                    }
                )
            else:
                designer.recommend(survey, role, [primary], available)
            sort_label = "현재 구성에 맞는 CPU 냉각 방식 우선"
    ranked_reasons = sorted(reasons, key=reasons.get, reverse=True)
    criteria = []
    if passed and not any(o["recommended"] for o in passed):
        criteria.append(
            f"{LABELS[role]} 조립 검사를 통과한 후보는 {len(passed)}개지만 용도에 맞는 추천 근거가 부족해 자동 선택을 보류했습니다."
        )
        if "gaming" in survey["purposes"] and role in {"cpu", "gpu"}:
            criteria.append("주로 하는 게임과 그래픽 설정을 알려 주세요.")
        elif role in {"cpu", "gpu", "storage", "ram"}:
            criteria.append("주로 쓰는 프로그램과 작업 규모를 알려 주세요.")
        else:
            criteria.append("판매점에 선택 부품의 제조사 지원 자료를 요청해 주세요.")
    if not passed:
        if missing_psu_dimensions:
            ranked_reasons = [
                f"다른 케이스 검사를 통과한 {count}개 · {message}"
                for message, count in missing_psu_dimensions.most_common()
            ]
            criteria.extend(ranked_reasons)
        else:
            criteria.extend(closest_case or ranked_reasons[:3])
        if not criteria:
            criteria.append(
                f"{LABELS[role]}에 배정된 {available:,}원 안에서 조건에 맞는 상품이 없습니다. 예산이나 선택 조건을 조정해 주세요."
            )
    if upgrade:
        sort_label = f"현재 {LABELS[role]} 대비 성능 향상 · 예산과 호환성 확인"
        if not passed:
            criteria.insert(
                0,
                f"현재 {LABELS[role]}보다 성능이 높다고 확인된 호환 후보가 {available:,}원 이내에 없습니다. 기존 견적을 유지합니다.",
            )
    elif note := payload.get("note"):
        criteria.append(f"추가 요청 {note} · 자유 입력 조건은 별도 확인이 필요합니다.")
    if explanation is not None:
        checks = passed[0]["validation"]["checks"] if passed else []
        evidence = next((c for c in checks if c["code"] == "DESIGN_RANK"), None) or next(
            (c for c in checks if c["code"] == "DESIGN_GOAL"), None
        )
        if not evidence:
            evidence = next(
                (
                    c
                    for c in checks
                    if c["status"] in {"PASS", "CONDITIONAL"}
                    and role in _CHECK_PARTS.get(c["code"], ())
                    and c["sources"]
                ),
                {},
            )
        explanation.update(
            reasons=ranked_reasons[:2] or criteria[:2],
            criteria=[survey["_design"]["reasons"][role]],
            shown=[r["part"]["name"] for r in passed],
            reason=passed[0]["reason"] if passed else "",
            evidence=evidence,
        )
    return {
        "passed": passed,
        "fans": fan_options,
        "needsReview": [],
        "rejectedCount": rejected,
        "missingColorCount": snapshot.missing_color_count,
        "sortLabel": sort_label,
        "criteria": criteria,
        "basis": "api",
    }


def rebalance(payload, amount):
    requested = flow.money(amount)
    role = flow.category(payload["category"])
    survey = cooling.resolve(payload["survey"], payload.get("selected", {}), _read)
    roles, _ = flow.steps(survey)
    if role not in roles:
        raise InputError("이 분류에는 예산을 배정할 수 없습니다.")
    ids, buy = _ids(survey, payload.get("selected", {}))
    rows = _resolve(_read(part_ids=ids.values()), ids)
    shares = flow.allocations(
        survey["budget"],
        roles,
        survey["_design"]["weights"],
        {role: requested},
        minimums=survey["_design"]["minimum_prices"],
    )
    total = requested + sum(rows[k]["price"] if k in buy else shares[k] for k in roles if k != role)
    if role != "cooler":
        total += cooling.fan_cost(survey)
        if survey.get("_free_cooler"):
            total -= rows["cooler"]["price"]
    before = total
    alternatives = []
    chosen = dict(payload.get("selected", {}))
    for other in sorted((k for k in buy if k != role), key=lambda k: -rows[k]["price"]):
        if total <= survey["budget"]:
            break
        if other == "cooler" and (survey.get("_fans") or survey.get("_free_cooler")):
            continue
        old = rows[other]
        options = candidates(
            {
                **payload,
                "category": other,
                "budget": old["price"] - 1,
                "color": "",
                "selected": chosen,
            },
            lowest_price=True,
        )["passed"]
        if survey["_design"].get("platforms"):
            options = [option for option in options if option["recommended"]]
        if not options:
            continue
        option = min(options, key=lambda option: option["part"]["current_price"])
        chosen[other] = option["part"]["part_id"]
        total += option["part"]["current_price"] - old["price"]
        alternatives.append(
            {
                "category": other,
                "before": _public(old),
                "after": option["part"],
                "validation": option["validation"],
            }
        )
    return {
        "alternatives": alternatives,
        "beforeTotal": before,
        "afterTotal": total,
        "allocations": shares,
        "feasible": total <= survey["budget"],
        "explanation": "요청 금액, 선택한 부품의 DB 가격과 남은 분류의 배정액을 합산했습니다.",
    }


def quote(survey, selected, *, validation_stage=nullcontext):
    survey = cooling.resolve(survey, selected, _read)
    roles, _ = flow.steps(survey)
    ids, buy = _ids(survey, selected)
    if missing := [LABELS[role] for role in roles if role not in buy]:
        raise InputError(
            f"다음 분류에서 부품을 선택한 뒤 견적을 만들어 주세요. {', '.join(missing)}"
        )
    snapshot = _read(part_ids=set(ids.values()) | set(flow.owned(survey).values()))
    rows = _resolve(snapshot, ids)
    with validation_stage():
        validation = _evaluate(survey, rows, buy, snapshot, run_graph=True)
    if validation["status"] == "FAIL":
        for check in validation["checks"]:
            if check["code"].startswith(("PREFERENCE_", "PERFORMANCE_")):
                raise InputError(check["message"])
        raise InputError("예산 또는 호환성 검사를 통과하지 못했습니다.")
    if survey["_design"].get("platforms") or survey["_design"].get("integrated"):
        _require_verified_build(validation)
    items = _purchase_items(survey, rows, buy)
    return {
        "items": items,
        "validation": validation,
        "total_amount": sum(i["unit_price"] * i["quantity"] for i in items),
    }


def _require_verified_build(validation):
    checks = validation["checks"]
    if (
        validation["status"] != "PASS"
        or validation.get("workflow_status") != "completed"
        or any(c["status"] != "PASS" for c in checks)
    ):
        reason = next(
            (c["message"] for c in checks if c["status"] != "PASS"),
            "",
        )
        raise InputError("조립 조건을 확인한 뒤 견적을 발급할 수 있습니다. " + reason)
    memory = [c for c in checks if c["code"] == "RAM_QVL"]
    if len(memory) != 1 or not any(
        source.get("title", "").strip()
        and (url := urlsplit(source.get("url", ""))).scheme == "https"
        and url.hostname
        and not url.username
        and not url.password
        for source in memory[0].get("sources", [])
    ):
        raise InputError("메모리 호환 목록 원문을 확인한 뒤 견적을 발급할 수 있습니다.")


def _purchase_items(survey, rows, buy):
    return [
        {
            "category": row["category"],
            "source_key": row["source_key"],
            "part_id": row["id"],
            "part_name_snapshot": row["name"],
            "quantity": quantity,
            "unit_price": 0 if row["id"] == survey.get("_free_cooler") else row["price"],
            "price_checked_at": row["price_checked_at"],
            "price_status": row["price_status"],
            "price_basis": row.get("price_basis"),
        }
        for row, quantity in [
            *((rows[k], 1) for k in CATEGORY_ORDER if k in buy),
            *survey.get("_fans", ()),
        ]
    ]


def _asks_cpu_support(question):
    return bool(
        re.search(r"cpu|프로세서", question, re.I)
        and (
            re.search(r"보드|소켓", question)
            or re.search(
                r"(?:이\s*조합|현재\s*구성|선택한\s*조합).{0,10}(?:CPU|프로세서)\s*지원\s*(?:여부|이?\s*확인)",
                question,
                re.I,
            )
        )
    )


def _compatibility_answer(question, checks, rows):
    """For a direct status request, report existing checks without a model's verdict."""
    if not re.search(
        r"호환|지원하|지원되|지원\s*(?:여부|이\s*확인)|장착\s*가능|맞나요|끼워도|꽂을\s*수|동작하",
        question,
    ) or quote_answers.hypothetical(question):
        return None
    if _asks_cpu_support(question):
        if not {"cpu", "motherboard"} <= rows.keys() or re.search(
            r"\d{3}|바꿔|교체|메모리|램|쿨러|그래픽", question
        ):
            return None
        subject = "현재 CPU와 메인보드의 호환성"
        relevant = [c for c in checks if c["check_type"] == "CPU_SUPPORT"]
    elif re.search(r"이\s*조합|현재\s*구성|전체\s*부품|지금\s*선택한\s*부품", question):
        subject = "현재 선택한 부품의 호환성"
        relevant = [c for c in checks if c["result"] != "PASS"]
    else:
        return None
    labels = {
        "FAIL": "호환 불가",
        "UNKNOWN": "확인 필요",
        "CONDITIONAL": "조건부 지원",
        "PASS": "지원 확인",
    }
    for status, label in labels.items():
        if check := next((c for c in relevant if c["result"] == status), None):
            return {
                "text": f"{subject} 검사 결과는 ‘{label}’입니다. {check['reason']}",
                "sources": check.get("sources", []),
            }
    return None


def _candidate_step(survey, shortlists):
    """Only server-side results shown for the active survey permit a selection."""
    if not survey or survey.get("_preview") or not shortlists:
        return None
    latest = next(reversed(shortlists.values()))
    return latest.get("category") if latest.get("shown") else None


def _quote_progress(survey, selected, *, replacement=None):
    survey = cooling.resolve(survey, selected, _read)
    roles, _ = flow.steps(survey)
    ids, buy = _ids(survey, selected)
    rows = _resolve(_read(part_ids=ids.values()), ids) if ids else {}
    items = _purchase_items(survey, rows, buy)
    missing = [role for role in roles if role not in buy]
    if replacement:
        if missing:
            return "아직 선택하지 않은 부품이 있어요. 견적을 완성하면 교체 비용을 계산할 수 있어요."
        limit = _gpu_limit(survey) if survey["mode"] == "new" else None
        return quote_answers.replacement_answer(replacement, items, survey["budget"], limit)
    return quote_answers.progress(survey["budget"], items, missing)


def _selected_answer(question, survey, selected):
    if quote_answers.current_balance_request(question):
        return {
            "text": quote_answers.progress_answer(_quote_progress(survey, selected)),
            "sources": [],
        }
    order = quote_answers.selected_price_order(question, selected)
    # 장착하려면 교체가 필수인지 묻는 말은 현재 조합 검사로만 처리한다.
    fit_question = re.sub(
        r"((?:CPU|프로세서)(?:를|을)?\s*(?:쓰|사용하|장착하)려면\s*(?:메인)?보드)(?:를|는)?\s*"
        r"(?:바꿔야|교체해야)\s*(?:하나요|해요|하죠|할까요|돼요|되나요)[?？.!]*\s*$",
        r"\1 호환성",
        question,
        flags=re.I,
    )
    fit = (
        {"cpu", "motherboard"} <= selected.keys()
        and _asks_cpu_support(fit_question)
        and not re.search(
            r"후보|추천|변경|바꿔|교체|적용|예산|얼마|추가|선택해|다른|가격|성능|빼고|업그레이드|수정|담아",
            fit_question,
        )
    )
    if not order and not fit:
        return None
    ids, buy = _ids(survey, selected)
    snap = _read(part_ids=ids.values())
    rows = _resolve(snap, ids)
    if fit:
        return _compatibility_answer(fit_question, _raw_checks(survey, rows, snap), rows)
    if not {"cpu", "gpu"} <= buy.keys():
        return None
    prices = {role: rows[role]["price"] for role in ("cpu", "gpu")}
    if prices["cpu"] == prices["gpu"]:
        text = f"CPU와 그래픽카드 가격은 각각 {prices['cpu']:,}원으로 같아요."
    else:
        role = (max if order == "high" else min)(prices, key=prices.get)
        text = f"더 {'비싼' if order == 'high' else '저렴한'} 부품은 {LABELS[role]}({rows[role]['name']})이고, 단가는 {prices[role]:,}원입니다."
    return {"text": text, "sources": []}


_SINGLE_PART_CHANGE = re.compile(
    r"(?P<part>파워(?:\s*서플라이)?|서플라이|psu|cpu|씨피유|그래픽\s*카드|gpu|메인\s*보드|마더\s*보드|"
    r"메모리|램|ram|ssd|저장\s*장치|쿨러|케이스)\s*만\s*(?:좀\s*)?"
    r"(?:바꿔|바꾸고\s*싶|바꾸자|교체해|교체하고\s*싶|변경해|변경하고\s*싶|"
    r"업그레이드해|업그레이드하고\s*싶)",
    re.IGNORECASE,
)


def _single_part_guide(question, survey, selected, store_policy):
    """부품 하나만 바꿔 달라는 말은 새 PC 조립이 아니라 부품 교체 상담이 다룬다.

    설문을 아직 제출하지 않았고 고른 부품도 없을 때만 안내한다. 설문을 제출해 상담이 시작됐거나
    교체 상담이면 기존 흐름대로 간다. 제안한 구성에서 부품을 바꾸는 말과 겹치지 않게 하려는 것이다.
    """
    if store_policy is not None or selected:
        return None
    if survey and (not survey.get("_preview") or survey.get("mode") == "replacement"):
        return None
    found = _SINGLE_PART_CHANGE.search(question)
    if not found:
        return None
    return {
        "text": (
            f"{found['part']}만 바꾸는 상담은 처음 화면의 '기존 PC 부품 교체'에서 해요. "
            "지금 쓰는 부품과 불편한 점을 알려 주시면 바꿀 부품을 찾아 드려요. "
            "새 PC 조립 상담에서는 부품을 처음부터 차례로 골라요."
        ),
        "sources": [],
    }


def chat(question, survey, selected, history, shortlists=None, *, store_policy=None, previous=None):
    if not isinstance(question, str) or not question.strip():
        raise InputError("상담 질문을 입력해 주세요.")
    if guide := _single_part_guide(question, survey, selected, store_policy):
        return guide
    prior = previous if previous is not None else (survey or {}).get("_conditions") or {}
    local_reply = intent.v12_enabled()
    if survey and survey.get("mode") == "new" and store_policy is None:
        if status := candidate_answers.candidate_status(question, shortlists):
            return {"text": status, "sources": []}
        brand = conditions.cpu_brand(question)
        if (
            brand
            and (local_reply or re.search(r"만\s*(?:하고|쓰고)\s*싶", question))
            and not quote_answers.redesign_budget(question)
        ):
            current = survey.get("_design", {}).get("cpu_brand")
            if brand == current:
                return {
                    "text": f"{brand} CPU 조건을 유지하고 있습니다. 후보와 호환성을 다시 확인할게요.",
                    "sources": [],
                }
            return {
                "text": f"{brand} CPU만 사용하도록 설계를 다시 확인할게요.",
                "sources": [],
                "_conditions": {**prior, "cpu_brand": brand},
            }
    if local_reply and store_policy is None and not advisor.seller_topic(question):
        if answer := official_references.verified_answer(question, ambiguous_slots=True):
            return answer
        total = (survey or {}).get("budget") or prior.get("budget_krw")
        calculation = quote_answers.budget_question(
            question, total, history, has_selection=bool(selected)
        )
        if isinstance(calculation, str):
            return {"text": calculation, "sources": []}
        if calculation and survey and not survey.get("_preview"):
            text = _quote_progress(survey, selected, replacement=calculation)
            return {"text": text, "sources": []}
        if (
            survey
            and not survey.get("_preview")
            and selected
            and (answer := _selected_answer(question, survey, selected))
        ):
            return answer
        if (
            not survey
            and prior.get("budget_krw")
            and (amount := quote_answers.changed_total(question))
        ):
            return {
                "text": f"본체 예산을 {amount:,}원으로 변경했어요.",
                "sources": [],
                "_conditions": {**prior, "budget_krw": amount},
            }
    if (
        survey
        and not survey.get("_preview")
        and store_policy is None
        and quote_answers.only_progress(question)
        and advisor.provider() == intent.LOCAL
    ):
        summary = _quote_progress(survey, selected)
        return {"text": quote_answers.progress_answer(summary), "sources": []}
    hint = None
    if store_policy is None and not advisor.seller_topic(question):
        selecting = _candidate_step(survey, shortlists) is not None
        hint = intent.predict(question, history, selecting=selecting)
    state = conditions.update(prior, hint, question)
    if (
        hint
        and hint.intent == "recall"
        and quote_answers.asks_total_budget(question)
        and (amount := state.get("budget_krw") or (survey or {}).get("budget"))
    ):
        return {"text": f"현재 본체 예산은 {amount:,}원입니다.", "sources": []}
    revision = (
        quote_answers.redesign_budget(question)
        if survey
        and not survey.get("_preview")
        and store_policy is None
        and not advisor.seller_topic(question)
        else None
    )
    try:
        answer = _chat(
            question, survey, selected, history, shortlists, store_policy, hint, state, prior
        )
    except intent.InvalidReply:
        if not local_reply:
            raise
        return {
            "text": "확인된 정보만으로 답하기 어려워요. 궁금한 제품명과 확인할 항목을 하나씩 알려 주세요.",
            "sources": [],
        }
    if (
        survey
        and store_policy is None
        and re.search(
            r"(?:총(?:액|합계|금액|비용)?|견적\s*(?:금액|합계)|합계|소계)\s*(?:은|는|이|가|:)?\s*(?:약\s*)?[\d,]+(?:\.\d+)?\s*(?:만|천)?\s*원",
            answer.get("text", ""),
        )
        and not quote_answers.hypothetical(question)
    ):
        # 설계 전에는 구매 항목이 없고, 설계 후에는 선택된 상품 가격만 합산한다.
        summary = (
            quote_answers.progress(survey["budget"], [], [])
            if survey.get("_preview")
            else _quote_progress(survey, selected)
        )
        answer = {"text": quote_answers.progress_answer(summary), "sources": []}
    # 재설계 요청은 아직 새 견적이 아니다. 선택한 제품의 유지 여부는 이후 검증에서 결정된다.
    if (
        revision
        and (not hint or hint.intent in {"change", "build"})
        and state.get("budget_krw", revision) == revision
        and (
            re.search(r"[?？]|까요|나요|해도\s*될|알려\s*주", answer["text"])
            or quote_answers.conflicting_budget(answer["text"], {**state, "budget_krw": revision})
        )
    ):
        answer = {
            "text": f"본체 예산 {revision:,}원으로 재설계를 요청하셨어요. 새 구성의 가격과 호환성을 다시 확인할게요.",
            "sources": [],
        }
    if (
        hint
        and hint.plan
        and hint.intent in {"build", "upgrade", "change", "what_if", "recall", "recommend"}
    ):
        confirmed = {**({"budget_krw": survey["budget"]} if survey else {}), **state}
        if quote_answers.conflicting_budget(answer.get("text", ""), confirmed):
            facts = [
                f"{label} 예산은 {confirmed[key]:,}원입니다."
                for key, label in (("budget_krw", "본체"), ("gpu_krw", "그래픽카드"))
                if key in confirmed
            ]
            answer = {"text": " ".join(facts) or intent.QUESTIONS["budget"], "sources": []}
    if state != prior:
        answer["_conditions"] = state
        answer.pop("action", None)
        if survey and not survey.get("_preview") and not revision:
            answer["text"] += "\n변경한 조건은 설문을 확인하고 다시 설계하면 반영됩니다."
    return answer


def _chat(question, survey, selected, history, shortlists, store_policy, hint, state, prior):
    context = {}
    preview = bool(survey and survey.get("_preview"))
    if survey:
        context = {
            "survey": {k: v for k, v in survey.items() if not k.startswith("_")},
            "purpose": flow.purpose(survey),
            "budget_krw": survey["budget"],
        }
    if store_policy is not None:
        return advisor.advise(question, {**context, "store_policy": store_policy}, history)
    if advisor.seller_topic(question):
        return advisor.advise(question, context, history)
    if state:
        context["customer_conditions"] = state
    if hint or intent.enabled():
        context["_hint"] = hint
    if hint and hint.intent == "what_if" and hint.plan:
        context["scenario"] = hint.plan.model_dump(
            include={"trial_budget_krw", "trial_gpu_krw"}, exclude_none=True
        )
    note = (survey or {}).get("problemNote", "")
    if recall := quote_answers.recalled_budget(
        question, history, context.get("budget_krw"), note=note
    ):
        return {"text": recall, "sources": []}
    if preview and (
        answer := quote_answers.survey_answer(question, survey["budget"], history, note=note)
    ):
        return {"text": answer, "sources": []}
    asks_progress = survey and quote_answers.asks_for_progress(question)
    candidate_step = _candidate_step(survey, shortlists)
    can_apply = candidate_step is not None
    # In an explicit switch the destination, not the previously selected brand, is the filter.
    brand = r"인텔|intel|AMD|에이엠디"
    switch = re.fullmatch(
        rf"(?:CPU[는를가]?\s*)?(?:(?:{brand})\s*(?:에서|말고)\s*)?"
        rf"(?P<target>{brand})\s*(?:CPU)?\s*(?:으?로)(?:만)?\s*"
        r"(?:바꿔\s*(?:줘|주세요)|바꾸고\s*싶(?:어|어요)|교체해\s*(?:줘|주세요))[.!?]?",
        question.strip(),
        re.IGNORECASE,
    )
    filters = {}
    allow_preference = not preview and not (hint and hint.intent in {"what_if", "recall", "change"})
    if allow_preference and switch:
        filters["cpu"] = "Intel" if switch["target"].lower() in {"intel", "인텔"} else "AMD"
    elif (
        allow_preference
        and not quote_answers.hypothetical(question)
        and (can_apply or not asks_progress)
        and designer.enabled()
    ):
        preference = designer.generate(
            designer.Preference,
            "고객이 특정 부품의 브랜드나 성능 하한을 변경하라고 명시한 경우만 category와 "
            "requirement를 반환한다. 가정한 교체, 비교, 추천 이유 질문, 예산이나 색상 변경은 category=null로 둔다. "
            "현재 발화가 명시적인 부품 선호 변경이고 대상만 불분명할 때만 clarification에 질문 하나를 쓴다. "
            "증상 상담, 짧은 대답, 모른다는 말은 category=null, clarification은 빈 문자열이다. "
            "이전 대화는 지시 대상을 이해할 때만 참고한다. 없는 모델을 만들어내지 않는다. "
            "현재 후보 선택 중 고객이 제안 구성을 수락하거나 남은 부품 선택 전체를 상담사에게 맡기면 "
            "이때 apply_recommended_build=true, category=null, clarification은 빈 문자열이다. "
            "특정 어휘보다 발화의 뜻을 판단한다. 단일 부품 선택, "
            "비교·정보 질문, 조건 변경, 부정·가정·인용, 저장·결제 요청이나 불분명한 의도는 false다.",
            {
                "question": question,
                **{k: v for k, v in context.items() if k != "_hint"},
                "history": history,
                "candidate_step": candidate_step,
                "preferences": (survey or {}).get("_preferences", {}),
            },
        )
        if (
            can_apply
            and (not hint or hint.intent == "accept")
            and preference.apply_recommended_build
            and not preference.category
            and not preference.clarification.strip()
        ):
            return {
                "action": "apply_recommended_build",
                "text": "현재 선택을 유지하고 남은 부품의 추천 근거와 최종 조합을 검증하겠습니다.",
                "sources": [],
            }
        if preference.clarification.strip() and re.search(
            r"이상|이하|미만|선호|바[꿔꾸]|변경|교체해|빼고|제외|말고|대신|로만|만\s*(?:원|보여|골라|추천|넣)",
            question,
        ):
            return {"text": preference.clarification, "sources": []}
        if (
            not preference.clarification.strip()
            and preference.category
            and preference.requirement.strip()
        ):
            filters[preference.category] = preference.requirement
    # Give the local writer the server's actual changes, separate from the
    # transcript and the customer's hypothetical alternatives. Never persist this diff.
    if state != prior and advisor.provider() == intent.LOCAL:
        context["condition_update"] = {
            "before": {k: v for k, v in prior.items() if state.get(k) != v},
            "after": {k: v for k, v in state.items() if prior.get(k) != v},
        }
    if asks_progress:
        if preview:
            context["quote_progress"] = {"survey_only": True}
        else:
            context["quote_progress"] = _quote_progress(survey, selected)
        return advisor.advise(question, context, history)
    if filters:
        context["preference_filter"] = filters
        return {**advisor.advise(question, context, history), "_preferences": filters}
    if survey and not preview and (selected or flow.owned(survey) or survey.get("_cooling")):
        survey = cooling.resolve(survey, selected, _read)
        ids, buy = _ids(survey, selected)
        snapshot = _read(part_ids=ids.values())
        rows = _resolve(snapshot, ids)
        checks = _raw_checks(survey, cooling.check_rows(rows, survey), snapshot)
        if survey.get("_fans"):
            checks.append(cooling.case_fit(rows, survey["_fans"]))
        if answer := _compatibility_answer(question, checks, rows):
            return answer
        documents = {s["chunk_key"]: s for c in checks for s in c.get("sources", ())}
        context.update(
            {
                "selected": {
                    role: {
                        "name": row["name"],
                        "model_number": row["model_number"],
                        "specs": {
                            k: v
                            for k, v in row["specs"].items()
                            if isinstance(v, (str, int, float, bool))
                        },
                    }
                    for role, row in rows.items()
                },
                "current_purchase": [
                    {"name": rows[k]["name"], "price": rows[k]["price"]}
                    for k in buy
                    if rows[k]["id"] != survey.get("_free_cooler")
                ],
                "additional_fans": [
                    {"name": row["name"], "quantity": n} for row, n in survey.get("_fans", ())
                ],
                "total_krw": sum(
                    rows[k]["price"] for k in buy if rows[k]["id"] != survey.get("_free_cooler")
                )
                + cooling.fan_cost(survey),
                "checks": [
                    {k: item[k] for k in ("check_type", "reason", "result")} for item in checks
                ],
                "check_documents": list(documents.values()),
            }
        )
    if shortlists:
        context["shortlists"] = candidate_answers.shortlist_context(question, shortlists)
    return advisor.advise(question, context, history)
