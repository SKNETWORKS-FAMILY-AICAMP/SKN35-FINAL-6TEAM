"""문항에 실제로 표시된 숫자로 재계산해 생성기의 누락, 부호, 조건 오류를 확인한다."""

import json
import re
from collections import Counter

from overlap import OUT, masked
from prepare_exam import checked


def amounts(s):
    return [
        int(v) * (10000 if u else 1)
        for v, u in re.findall(r"(\d+)(만)?\s*원", s.replace(",", ""))
    ]


def recompute(q, k):
    text = " ".join(q["turns"][::2])
    x = amounts(text)
    costs = amounts(q["facts"])
    price = costs[0]
    qty = re.search(r"(\d+)개", text)
    if k == "refund":
        return price - x[0]
    if k == "sum":
        return price * int(qty[1])
    if k == "pair":
        return x[0] - sum(costs)
    if k in ("upgrade_room", "replace", "swap"):
        cap, total, old = x
        if not 0 < old < total:
            raise ValueError("교체 전 견적")
        return cap - total + old - price
    if k in ("bundle", "fee", "discount"):
        units = int(qty[1])
        if k == "bundle":
            return x[-1] + x[0] - x[1] - units * price
        if k == "discount":
            return x[-1] - (price - x[0]) * units
        return x[-1] - x[0] - price * units
    if k in ("recall", "change_keep"):
        return x[0]
    if k == "reference":
        last = q["turns"][-1]
        return x[0] - costs[int(bool(re.search("뒤에|두 번째|마지막 제품", last)))]
    if k in ("correct", "hypothesis"):
        return x[-1] - price
    if k == "delta":
        return sum(x) - price
    if k in ("keep", "undo", "balance", "unknown", "stale"):
        return x[0] - price
    raise ValueError("미지원 계산 유형")


def select(q):
    text = q["turns"][-1]
    (cap,) = amounts(text)
    limit = re.search(r"(\d+)(?:mm|W)", text)
    eligible = []
    for option in q["facts"].split("후보. ")[1].split(". 점수가")[0].split(" / "):
        name = option.split()[0]
        if "품절" in option or name + " 제외" in text or amounts(option)[0] > cap:
            continue
        if limit and int(re.search(r"(\d+)(?:mm|W)", option)[1]) > int(limit[1]):
            continue
        eligible.append((int(re.search(r"(\d+)점", option)[1]), name))
    return [max(eligible)[1]] if eligible else []


def verify(q, g):
    text = " ".join(q["turns"][::2])
    plan = g["plan"]
    if any(k not in text for k in plan["keep"]):
        return False
    if g["amount"] is not None:
        return recompute(q, g["family"]) == g["amount"]
    if g["tags"]:
        return select(q) == g["terms"] and (bool(g["terms"]) or g["outcome"] == "none")
    if g["category"] == "fit":

        def number(s):
            return int(re.search(r"(\d+)(?:mm|W)", s)[1])

        return (number(q["facts"]) <= number(text)) == (g["outcome"] == "fit")
    return bool(g["evidence"])


def main():
    counts = Counter()
    unique = set()
    families = set()
    groups = set()
    for q, g in checked():
        if not verify(q, g):
            raise ValueError((q["id"], g["family"]))
        unique.add(masked(q["turns"][-1]))
        counts[
            "references"
            if g["evidence"]
            else "money"
            if g["formula"]
            else "choice"
            if g["tags"]
            else "fit"
        ] += 1
        if g["formula"] and g["formula"][0] == "balance":
            counts[
                "remaining"
                if g["amount"] > 0
                else "exceeded"
                if g["amount"] < 0
                else "exact"
            ] += 1
        counts["user_turns_" + str(len(q["turns"]) // 2 + 1)] += 1
        families.add((q["domain"], g["category"], g["family"]))
        groups.add((q["domain"], g["category"], g["group"]))
    if len(unique) != 48000:
        raise ValueError("최종 질문 중복")
    report = {
        "checks": counts,
        "masked_unique": len(unique),
        "families": len(families),
        "groups": len(groups),
    }
    print(report)
    (OUT / "audit.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
