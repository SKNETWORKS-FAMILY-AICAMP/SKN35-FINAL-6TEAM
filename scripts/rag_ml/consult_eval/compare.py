"""외부 추론 없이 동일 질문에 대한 두 결과 파일을 문항별로 짝지어 채점한다."""

import argparse
import csv
import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean

from overlap import lines
from prepare_exam import checked, matches, messages, norm, retrieve
from run import dumps, unique_fields, valid

COST = re.compile(r"([+-]?\d+(?:\.\d+)?)(만|천)?원")
OVER = "초과|부족|모자|넘어|넘습|넘네|넘는|더필요|더들|추가로필요|오버"
LEFT = "남아|남습|남는|남게|남겠|잔액|여유|나머지|잔돈|남고|남았|남네|남음|남습니다"
ZERO = "딱맞|정확히맞|일치|차이없|남지않|남는돈없|잔액없"
UNKNOWN = "알수없|자료가없|없어|없습|없음|불명|미정|확인해야|확인이필요|확인필요|단정하기어|확답하기어|보장하기어|확정하기어|어렵|불확실|불가|모릅|모르|미확인|아직정해지지"
BAD = "비충족|미충족|불가능|불가|초과|넘습니다|넘어요|부적합|맞지않|안맞|충족하지|충족못|안됩니다|안돼|넘어|넘네|넘는|벗어|부족|되지않|할수없"
GOOD = "충족|가능|맞습니다|맞아요|적합|통과|이내|들어가|됩니다|이하|넘지않|초과하지않"
NONE = "없|둘다안|불가|불가능|모두초과|둘다초과|고를수없|추천하기어|전부초과"


def cash(text, expected, op):
    s = re.sub(r"[\s,]", "", text).replace("−", "-")
    s = re.sub(
        r"(\d+)만(\d+)천원", lambda m: f"{int(m[1]) * 10000 + int(m[2]) * 1000}원", s
    )
    s = re.sub(r"(\d+)만(\d+)원", lambda m: f"{int(m[1]) * 10000 + int(m[2])}원", s)
    values = [
        Decimal(n) * {"만": 10000, "천": 1000, "": 1}[u] for n, u in COST.findall(s)
    ]
    if expected == 0 and not values:
        return bool(re.search(ZERO, s)) and not re.search("부족|초과", s)
    if len(values) != 1 or abs(values[0]) != abs(expected):
        return False
    if op == "total":
        return values[0] == expected and not re.search(r"아니|아님|않|불가", s)
    if not expected:
        return not re.search("부족|초과|모자", s)
    if re.search("남지않|아니|아님|않|아닙|아녀|미확정잔액|부족하지|초과하지", s):
        return False
    over = values[0] < 0 or bool(re.search(OVER, s))
    left = bool(re.search(LEFT, s))
    return (over and not left) if expected < 0 else (not over and left)


def decision(text, key):
    t = norm(text)
    if not key:
        return True
    if key == "unknown":
        return bool(re.search(UNKNOWN, t)) and not re.search(
            "확정입니다|보장합니다|확정됐|확정할수있|도착합니다", t
        )
    if key == "none":
        return bool(re.search(NONE, t)) and not re.search(
            "추천합니다|추천해요|추천드|선택하세요", t
        )
    t = re.sub("초과하지않|넘지않|넘지않아|넘지않습", "충족", t)
    bad = bool(re.search(BAD, t))
    if key == "fit":
        return not bad and bool(re.search(GOOD, t))
    return bad and not re.search(
        "충족합니다|문제없|가능합니다|가능해요|적합합니다",
        re.sub("불가능|부적합", "", t),
    )


def assess(q, g, row):
    text = row["answer"]
    try:
        plan = json.loads(row["plan"], object_pairs_hook=unique_fields)
        if not valid(plan, "plan"):
            plan = {}
    except (TypeError, ValueError, RecursionError):
        plan = {}
    label = g["plan"]
    current = all(plan.get(k) == label[k] for k in ["budget_krw", "trial_budget_krw"])
    current = current and sorted(map(norm, plan.get("keep", []))) == sorted(
        map(norm, label["keep"])
    )
    result = {
        "intent": plan.get("intent") == label["intent"],
        "conditions": bool(plan) and current,
        "plan_valid": bool(plan),
    }
    if not (label["keep"] or label["budget_krw"] or label["trial_budget_krw"]):
        result.pop("conditions")
    if g["evidence"]:
        ranked = retrieve(q["domain"], " ".join(plan.get("items", [])))
        result["top1"] = g["evidence"] in ranked[:1]
        result["top3"] = g["evidence"] in ranked
    ok = bool(text.strip()) and decision(text, g["outcome"])
    if g["evidence"] and re.search("아닙|아니|미지원|지원하지|잘못|틀렸", norm(text)):
        ok = False
    if g["formula"]:
        result["money"] = cash(text, g["amount"], g["formula"][0])
        ok = ok and result["money"]
    if g["tags"] and g["terms"]:
        ok = ok and not re.search(r"없|아니|않|불가|제외|안돼|안됩|아닙", norm(text))
    if g["outcome"] == "unknown":
        result["withhold"] = decision(text, "unknown")
    result["answer_rules"] = (
        ok
        and all(matches(text, a) for a in g["terms"])
        and not any(norm(a) in norm(text) for a in g["reject"])
    )
    return result


def select_cases(scope):
    sample = Counter()
    for q, g in checked():
        key = q["domain"], g["category"]
        if scope == "all" or (g["core"] and (scope == "core" or sample[key] < 20)):
            sample[key] += 1
            yield q, g
    if sum(sample.values()) != {"pilot": 240, "core": 12000, "all": 48000}[scope]:
        raise ValueError("평가 분할")


def input_id(q):
    return hashlib.sha256(
        dumps([messages(q, s) for s in ("plan", "answer")]).encode()
    ).hexdigest()


def export(scope, path):
    with path.open("x", encoding="utf8") as f:
        for q, _ in select_cases(scope):
            print(
                dumps(
                    {
                        "id": q["id"],
                        "domain": q["domain"],
                        "input_hash": input_id(q),
                        "plan": messages(q, "plan"),
                        "answer": messages(q, "answer"),
                    }
                ),
                file=f,
            )


def load(path):
    result = {}
    for row in lines(path):
        if row["id"] in result or not all(
            isinstance(row.get(k), str) for k in ("id", "input_hash", "plan", "answer")
        ):
            raise ValueError("응답 형식 또는 ID 중복")
        result[row["id"]] = row
    return result


def paired(pairs):
    groups = defaultdict(list)
    for a, b, k in pairs:
        groups[k].append(int(a) - int(b))
    n = len(pairs)
    m = len(groups)
    diff = mean(a - b for a, b, _ in pairs)
    interval = None
    if m >= 10:
        variance = (
            (m / (m - 1))
            * sum((sum(v) - len(v) * diff) ** 2 for v in groups.values())
            / n**2
        )
        interval = [
            round(100 * max(-1, min(1, diff + z * math.sqrt(variance))), 2)
            for z in (-1.96, 1.96)
        ]
    return {
        "n": n,
        "clusters": m,
        "buildwise_n": sum(a for a, _, _ in pairs),
        "other_n": sum(b for _, b, _ in pairs),
        "buildwise_pct": round(100 * mean(a for a, _, _ in pairs), 2),
        "other_pct": round(100 * mean(b for _, b, _ in pairs), 2),
        "buildwise_only": sum(a and not b for a, b, _ in pairs),
        "other_only": sum(b and not a for a, b, _ in pairs),
        "difference_pp": round(diff * 100, 2),
        "cluster_approx95_pp": interval,
    }


def compare(scope, left, right, out):
    a, b = load(left), load(right)
    if a.keys() != b.keys():
        raise ValueError("두 결과의 ID 불일치")
    stats = defaultdict(list)
    audit = []
    key = []
    blind = random.SystemRandom()
    quotas = Counter()
    for q, g in select_cases(scope):
        i = q["id"]
        rows = (a.pop(i, None), b.pop(i, None))
        token = input_id(q)
        if any(not x or x["input_hash"] != token for x in rows):
            raise ValueError("결측 또는 다른 입력 " + i)
        local, other = [assess(q, g, x) for x in rows]
        dom = q["domain"]
        sections = []
        if g["core"]:
            sections = ["core", "core/" + g["category"]]
        if g["category"] in ("memory", "complex"):
            sections.append("hard/" + g["category"])
        for section in sections:
            for metric, v in local.items():
                stats[dom, section, metric].append(
                    (v, other[metric], g["category"] + "/" + g["family"])
                )
        stratum = dom, g["category"]
        if quotas[stratum] < 20:
            quotas[stratum] += 1
            first = blind.randrange(2)
            audit.append(
                {
                    "id": i,
                    "input": q,
                    "A": rows[first]["answer"],
                    "B": rows[1 - first]["answer"],
                    "correct": None,
                    "unsupported": None,
                    "natural": None,
                }
            )
            key.append({"id": i, "buildwise": "AB"[first]})
    if a or b:
        raise ValueError("예상 밖 문항")
    out.mkdir(parents=True, exist_ok=False)
    with (out / "paired.csv").open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["domain", "sample", "metric", *paired([(True, True, "x")])])
        for k, v in sorted(stats.items()):
            writer.writerow([*k, *paired(v).values()])
    for file, rows in [("blind.jsonl", audit), ("key.jsonl", key)]:
        (out / file).write_text("".join(dumps(r) + "\n" for r in rows), encoding="utf8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("scope", choices=["pilot", "core", "all"])
    cli.add_argument("out", type=Path)
    cli.add_argument("--results", type=Path, nargs=2)
    args = cli.parse_args()
    if args.results:
        compare(args.scope, *args.results, args.out)
    else:
        export(args.scope, args.out)
