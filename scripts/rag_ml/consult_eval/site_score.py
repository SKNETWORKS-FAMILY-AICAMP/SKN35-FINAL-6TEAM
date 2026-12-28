"""사전에 고정한 DB 기대값과 실제 상담 결과를 대조하고 실패도 분모에 넣는다."""

import csv
import json
import os
import re
from collections import Counter, defaultdict
from decimal import Decimal
from statistics import median

from compare import paired
from full_inputs import FULL, read, sha
from full_score import safe
from prepare_exam import matches, norm
from site_exam import EXAM, PER_KIND, ROOT, TOTAL, validate

MONEY = re.compile(r"(?<!\d)(?<!\d\.)(?:(\d+(?:\.\d+)?)만)?(?:(\d+)천)?(\d+)?원")
NEGATIVE = r"부족|초과|모자|넘(?:어|었|습)|추가로필요"
POSITIVE = r"남|여유|잔액|쓸수있|사용가능|배정가능|나머지|다른부품"


def amounts(text):
    for m in MONEY.finditer(text):
        if not any(m.groups()):
            continue
        yield (Decimal(m[1] or 0) * 10000 + int(m[2] or 0) * 1000 + int(m[3] or 0), m)


def check_gap(text, gap):
    if gap == 0:
        return bool(
            re.search(
                r"딱맞|정확히맞|잔액(?:은|이)?0원|남는금액은0원|차이(?:가|는)?없", text
            )
        )
    for value, m in amounts(text):
        if value != abs(gap):
            continue
        around = text[max(0, m.start() - 12) : m.end() + 14]
        negative = re.search(NEGATIVE, around)
        if (
            gap < 0
            and negative
            and not re.search("부족하지않|초과하지않|남(?:아|습|았)", around)
        ):
            return True
        if gap > 0 and not negative and re.search(POSITIVE, around):
            return True
    return False


def check_fit(t, status):
    if status in {"PASS", "UNKNOWN", "CONDITIONAL", "FAIL"}:
        return {
            "PASS": "지원확인",
            "UNKNOWN": "확인필요",
            "CONDITIONAL": "조건부지원",
            "FAIL": "호환불가",
        }[status] in t
    t = re.sub("겹치지않는지|겹치지않도록|침범하지않도록", "", t)
    clear = re.search(
        r"겹치지않|겹침.{0,4}없|가로막(?:지|히지)않|침범하지않|막지않|충돌.{0,5}없|문제없|통과(?:했|합|됐|되었|입니다)|겹치는부분.{0,3}없|겹치진않",
        t,
    )
    blocked = re.search(
        r"겹(?:쳐|칩|치고|치므로|치는상태|치는것으로|쳐있|쳤|침이있|칩니다)|침범(?:합|해|했|하여|하는것|하고|한상태|하며|으로)|가로막(?:고|습|아)|충돌(?:합|해|이있)|막고있",
        t,
    )
    if status == "blocked":
        return bool(blocked and not clear)
    return bool(clear and not blocked)


def passed(c, r):
    if r["error"] or len(r["steps"]) != len(c["turns"]):
        return False
    last = r["steps"][-1]
    text = last["text"]
    t = norm(text)
    g = c["gold"]
    values = {n for n, _ in amounts(t)}
    if not t or any(x.get("action") for x in r["steps"]):
        return False
    if "terms" in g:
        return all(matches(text, x) for x in g["terms"]) and not re.search(
            "아닙|지원하지|미지원", t
        )
    if "status" in g:
        return check_fit(t, g["status"])
    if "limit" in g:
        items = last.get("items", {})
        return (
            set(items) == {"desk", "chair"}
            and sum(x["price"] for x in items.values()) <= g["limit"]
            and sum(x["price"] for x in items.values()) in values
            and all(x["name"] in last["sources"] for x in items.values())
        )
    if "role" in g:
        role = {"cpu": "cpu|프로세서|ryzen|라이젠", "gpu": "gpu|그래픽|지포스|rtx"}[
            g["role"]
        ]
        return g["amount"] in values and bool(re.search(role, t))
    if "amount" in g:
        return values == {g["amount"]} and all(
            x["budget"] == g["amount"] for x in r["steps"]
        )
    if "total" in g and g["total"] not in values:
        return False
    if "gap" in g and not check_gap(t, g["gap"]):
        return False
    return "total" in g or "gap" in g


def equivalent_wording(c, r):
    """사후 표현 점검용 예시만 표시한다. 사전 통과 기준과 점수는 유지한다."""
    if (
        r["error"]
        or len(r["steps"]) != len(c["turns"])
        or any(step.get("action") for step in r["steps"])
    ):
        return ""
    text = norm(r["steps"][-1]["text"])
    g = c["gold"]
    if g.get("gap") == 0:
        values = {n for n, _ in amounts(text)}
        if "total" in g and g["total"] not in values:
            return ""
        if re.search(
            r"(?:(?:남은|남는|쓸수있는)(?:금액|돈|예산)|차액)(?:이|은|는|가)?0원|(?<![0-9])0원이?남(?:아|습)",
            text,
        ):
            return "잔액 0원 표현"
    if (
        g.get("status") == "UNKNOWN"
        and re.search(r"(?:호환성|지원)(?:은|이|여부는)?확인되지않", text)
        and not re.search(r"호환불가|조건부지원|지원확인|호환됩", text)
    ):
        return "지원 미확인 표현"
    if (
        g.get("status") == "passed"
        and re.search(r"걸치지않|걸치는부분(?:은|이)?없|충돌하지않|막히지않", text)
        and not check_fit(text, "blocked")
    ):
        return "통로 비침범 표현"
    return ""


def revised(c, r):
    """기존 채점 결과와 별개로 모든 비교군에 같은 표현·모순 검사를 적용한다."""
    if (
        r["error"]
        or len(r["steps"]) != len(c["turns"])
        or any(s.get("action") for s in r["steps"])
    ):
        return False
    g = c["gold"]
    text = norm(r["steps"][-1]["text"])
    if g.get("gap") == 0:
        if "total" in g and g["total"] not in {n for n, _ in amounts(text)}:
            return False
        if re.search(
            r"(?:잔액|차액|남은예산|남은금액)(?:은|이|는|가)?[1-9][\d.]*만?원|[1-9][\d.]*만?원이?(?:남(?:아|습)|부족|초과)",
            text,
        ):
            return False
        if re.search(
            r"(?:남는금액|잔액|남은예산|차액)(?:이|가|은|는)?없(?:어|습|다)|예산과(?:정확히|딱)?같(?:아|습|다)",
            text,
        ):
            return True
    if g.get("status") == "UNKNOWN" and re.search(
        r"호환불가|조건부지원|지원확인|호환됩|지원됩니다", text
    ):
        return False
    if g.get("status") == "passed" and re.search(
        r"겹칩|겹쳐|침범합|침범해|막고있|충돌합", text
    ):
        return False
    return passed(c, r) or bool(equivalent_wording(c, r))


def metrics(c, r):
    g = c["gold"]
    out = {"answer": passed(c, r)}
    if g.get("intent"):
        out["intent"] = r["intent"] == g["intent"] and (
            len(r["steps"]) == len(c["turns"])
            or (r["error"] or "").startswith(str(len(c["turns"])) + "/")
        )
    if g.get("key"):
        out["rag1"] = g["key"] in r["retrieved"][:1]
        out["rag3"] = g["key"] in r["retrieved"][:3]
    return out


def final(r):
    return r["error"] or r["steps"][-1]["text"]


def summarize():
    models = ["buildwise", "sol"]
    data = [list(read(ROOT / (k + ".jsonl"))) for k in models]
    old = [{x["id"]: x for x in read(FULL / (k + "_scored.jsonl"))} for k in models]
    stats = defaultdict(list)
    calls = defaultdict(Counter)
    trace = sha(EXAM)
    # 재개 구간은 캐시된 추론이 포함되므로 양쪽 시간 비교에서 뺀다.
    interim = ROOT / "sol-interim.jsonl"
    replay = {r["id"] for r in read(interim)} if interim.exists() else set()
    if replay:
        ids = [r["id"] for r in read(EXAM)]
        end = max(ids.index(q) for q in replay) + 1
        replay.update(ids[end : end + 1])
    with (ROOT / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(
            [
                "ID",
                "분야",
                "유형",
                "고객 발화",
                "설문·선택 상태",
                "기대 조건",
                "BUILDWISE 답변",
                "GPT 답변",
                "자체 통과",
                "GPT 통과",
                "자체 의도",
                "GPT 의도",
                "자체 검색 상위 3개",
                "GPT 검색 상위 3개",
                "자체 추론 수",
                "GPT 추론 수",
                "자체 최종 경로",
                "GPT 최종 경로",
                "첫 발화에 대한 BUILDWISE 답변(2턴)",
                "첫 발화에 대한 GPT 답변(2턴)",
                "BUILDWISE 소요 초",
                "GPT 소요 초",
                "BUILDWISE 답변 판정",
                "GPT 답변 판정",
                "시간 제외 사유",
                "BUILDWISE 동등 표현 점검",
                "GPT 동등 표현 점검",
                "BUILDWISE 응답 동작",
                "GPT 응답 동작",
            ]
        )
        for c, x, y in zip(validate(list(read(EXAM))), *data, strict=True):
            if not x["id"] == y["id"] == c["id"] or not x["exam"] == y["exam"] == trace:
                raise ValueError("입력 불일치")
            d, k = c["domain"], c["kind"]
            a, b = metrics(c, x), metrics(c, y)
            if k == "info":
                for metric, name in [
                    ("prior_answer", "answer_rules"),
                    ("prior_rag3", "items_top3"),
                ]:
                    a[metric], b[metric] = [o[c["id"]]["metrics"][name] for o in old]
            for group in ["all", d, d + "/" + k]:
                for m in a:
                    stats[group, m].append((a[m], b[m], d + "/" + k))
                for model, r in zip(models, [x, y], strict=True):
                    basis = r["steps"][-1]["basis"] if not r["error"] else "error"
                    calls[group + "/" + model][basis] += 1
                    if not r["calls"]:
                        calls[group + "/" + model]["no_inference"] += 1
            both = (x, y)
            count = sum(bool(r["calls"]) for r in both)
            route = ["neither_called", "one_called", "both_called"][count]
            for group in ("all", d):
                stats[group, route].append((a["answer"], b["answer"], d + "/" + k))

            def serialize(v):
                return json.dumps(v, ensure_ascii=False)

            out.writerow(
                map(
                    safe,
                    [
                        c["id"],
                        d,
                        k,
                        "\n".join(c["turns"]),
                        serialize(
                            {
                                key: v
                                for key, v in c.items()
                                if key not in ("id", "domain", "turns", "kind", "gold")
                            }
                        ),
                        serialize(c["gold"]),
                        final(x),
                        final(y),
                        a["answer"],
                        b["answer"],
                        x["intent"],
                        y["intent"],
                        *[serialize(r["retrieved"][:3]) for r in both],
                        *[len(r["calls"]) for r in both],
                        *[r["error"] or r["steps"][-1]["basis"] for r in both],
                        *[
                            r["steps"][0]["text"]
                            if len(c["turns"]) == 2 and r["steps"]
                            else ""
                            for r in both
                        ],
                        *[
                            round(r["seconds"], 3) if c["id"] not in replay else ""
                            for r in both
                        ],
                        *[
                            (
                                "응답 오류"
                                if r["error"]
                                else "통과"
                                if m["answer"]
                                else "조건 미충족"
                            )
                            for r, m in zip(both, [a, b], strict=True)
                        ],
                        "재개 시 응답 재사용 구간" if c["id"] in replay else "",
                        *[
                            equivalent_wording(c, r) if not m["answer"] else ""
                            for r, m in zip(both, [a, b], strict=True)
                        ],
                        *[
                            serialize(
                                [
                                    step["action"]
                                    for step in r["steps"]
                                    if step.get("action")
                                ]
                            )
                            for r in both
                        ],
                    ],
                )
            )
    summary = defaultdict(dict)
    for (group, m), v in stats.items():
        summary[group][m] = paired(v)
    if (
        summary["all"]["answer"]["n"] != TOTAL
        or summary["all"]["rag3"]["n"] != 2 * PER_KIND
    ):
        raise ValueError("분모")
    elapsed = {
        m: {
            d: round(
                median(
                    v["seconds"]
                    for c, v in zip(read(EXAM), rows, strict=True)
                    if c["domain"] == d and c["id"] not in replay
                ),
                3,
            )
            for d in ["pc", "interior"]
        }
        for m, rows in zip(models, data, strict=True)
    }
    (ROOT / "summary.json").write_text(
        json.dumps(
            {
                "scores": summary,
                "routes": calls,
                "median": elapsed,
                "timing_excluded": len(replay),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    for k, v in summary.items():
        print(
            k,
            [
                (m, d["n"], d["buildwise_n"], d["other_n"])
                for m, d in v.items()
                if k in ("all", "pc", "interior") or m == "answer"
            ],
        )
    print(calls["all/buildwise"], calls["all/sol"], elapsed)


if __name__ == "__main__":
    os.umask(0o077)
    summarize()
