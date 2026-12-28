"""Provide the model with the shortlist and any catalog price relevant to this turn."""

import re

from . import parts_db

_MISSING = re.compile(
    r"안\s*(?:나오|나와|뜨|떠|보이|보여|추천)|못\s*(?:찾|보)|없|제외|빠[졌진]|누락"
)
_MODEL = re.compile(
    r"(?<![a-z0-9])(?:rtx\s*|gtx\s*|rx\s*|[a-z]{1,5}[- ]?)?\d{3,5}[a-z0-9]*(?:\s*(?:ti|xtx|xt|super)\b)*",
    re.I | re.ASCII,
)


def _model_key(value):
    return re.sub(r"^(?:rtx|gtx|rx|gpu)", "", re.sub(r"\s+", "", value.lower()))


def _same_model(name, token):
    return any(_model_key(m[0]) == token for m in _MODEL.finditer(name))


def candidate_status(question, shortlists):
    if not re.search(
        r"후보(?:를|가|는|들)?\s*(?:왜\s*)?(?:안\s*(?:보|나|떠|뜨)|못\s*보|보여\s*줘|어디)",
        question,
    ):
        return None
    if not shortlists:
        return "아직 조회된 후보가 없습니다. 설문 조건을 확인하고 설계를 시작해 주세요."
    current = shortlists[next(reversed(shortlists))]
    if not current["shown"]:
        return "현재 조건에서 표시할 후보가 없습니다. " + " ".join(current["reasons"][:2])
    names = ", ".join(dict.fromkeys(current["shown"][:3]))
    return f"현재 후보는 {names}입니다. 이 부품의 한도는 {current['budget']:,}원입니다. 부품 구성 화면에서 선택해 주세요."


def shortlist_context(question, snapshots):
    model = _MODEL.search(question)
    token = _model_key(model[0]) if model else ""
    result = {}

    def mentioned(name):
        return name.casefold() in question.casefold() or (token and _same_model(name, token))

    for role, row in snapshots.items():
        shown = row["shown"]
        excluded = row["excluded"]
        matches = [name for name in shown if mentioned(name)]
        rejected = [(name, why) for name, why in excluded if mentioned(name)]
        scope = {
            "shown": list(dict.fromkeys([*shown[:5], *matches[:5]])),
            "excluded": rejected[:5] or excluded[:3],
            **{key: row[key] for key in ("reason", "criteria", "budget", "color", "reasons")},
            "check": row["evidence"].get("message"),
        }
        if (
            token
            and not matches
            and not rejected
            and _MISSING.search(question)
            and role == next(reversed(snapshots))
        ):
            rows = parts_db.load_catalog(
                parts_db.SHOP_COMPANY_ID,
                category=role,
                query=re.sub(r"(?<=\d)(?=ti|xt|super)", " ", token),
                limit=20,
            ).parts
            scope["over_budget"] = [
                {"name": item["name"], "price_krw": item["price"]}
                for item in rows
                if _same_model(item["name"], token) and item["price"] > row["budget"]
            ]
        result[role] = scope
    return result
