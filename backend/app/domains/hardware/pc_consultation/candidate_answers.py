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
