"""맥북 전용. 서버 계산으로 숫자와 치수를 확정하고 과거 입력으로 응답 정책을 재현한다."""

import re
from collections import Counter

from metrics import OLD, V9, V10, checks, nine, ten, v7

# isort: split
import grounding as ground


def upgrade(budget, rest, current, limit):
    quote = ground.totals(budget, [(1, rest), (1, current)])
    available = current + quote["remaining_krw"]
    if limit is not None:
        available = min(available, limit)
    if available <= current:
        raise ValueError("상향 여유 없음")
    return available


def result(kind, fields):
    if kind == "combined":
        return result("quote", fields["also"])
    if kind == "cart":
        t = ground.totals(
            fields["budget"], [(1, fields["before"]), (fields["qty"], fields["unit"])]
        )
        return f"합산 {t['subtotal_krw']:,}원 / " + ground.difference(
            t["remaining_krw"], "원", "여유", "부족"
        )
    if kind == "balance":
        t = ground.totals(fields["limit"] * 10000, [(1, fields["spent"] * 10000)])
        return ground.difference(t["remaining_krw"] // 10000, "만 원", "잔액", "초과")
    if kind == "quote":
        return ground.facts(kind, fields | dict(part="변경분")).split(" / ")[-1]
    return ground.facts(kind, fields)


def gap_note(gap, unit):
    if not gap:
        return "예산에 딱 맞아요."
    return f"{abs(gap):,}{unit}이 " + ("남아요." if gap > 0 else "부족해요.")


def render(kind, fields):
    """입력은 원시 가격·수량·치수다. 판정값과 모델 답변은 받지 않는다."""
    if kind == "quote":
        base, delta = fields["before"], fields["delta"]
        terms = [(1, base), (1, delta)] if delta > 0 else [(1, base + delta)]
        total = ground.totals(base, terms)["subtotal_krw"]
        return f"변경 후 총액은 {total:,}원입니다."
    if kind == "cart":
        t = ground.totals(
            fields["budget"], [(1, fields["before"]), (fields["qty"], fields["unit"])]
        )
        return f"총 {t['subtotal_krw']:,}원이에요. " + gap_note(t["remaining_krw"], "원")
    if kind == "balance":
        t = ground.totals(fields["limit"] * 10000, [(1, fields["spent"] * 10000)])
        return f"합계는 {t['subtotal_krw'] // 10000}만 원이에요. " + gap_note(
            t["remaining_krw"] // 10000, "만 원"
        )
    if kind == "clearance":
        verdict = ground.facts(kind, fields)
        a, b = fields["size"], fields["limit"]
        label = "그래픽카드 길이" if fields["part"] == "그래픽카드" else "쿨러 높이"
        first = f"{label}는 {a}mm, 케이스 한도는 {b}mm예요. "
        if "FAIL" in verdict:
            return first + f"{a - b}mm 초과해 장착할 수 없어요."
        if "PASS" not in verdict:
            raise ValueError("장착 검증 미확정")
        return first + (
            "치수상 딱 맞아요." if a == b else f"{b - a}mm 여유가 있어 치수상 들어가요."
        )
    if kind == "upgrade":
        value = upgrade(fields["budget"], fields["rest"], fields["current"], fields["limit"])
        return f"{fields['role']} 후보를 최대 {value:,}원까지 비교할게요."
    raise ValueError(kind)


def snapshot(split, kind, info):
    # 동결된 시험의 원시 입력만 복원한다. 운영 자연어 파서로 사용하지 않는다.
    text = info.replace(",", "")
    if split == "v9":
        if kind == "quote":
            a, b, change = re.search(
                r"종전 총비용 (\d+)원\. .+? (\d+)원 (신규 반영|취소)", text
            ).groups()
            return dict(before=int(a), delta=int(b) * (1 if change == "신규 반영" else -1))
        if kind == "clearance":
            p, a, b = re.search(
                r"(그래픽카드 길이|공랭 쿨러 높이) (\d+)mm / 허용 (\d+)mm", text
            ).groups()
            return dict(
                part="쿨러" if p.startswith("공랭") else "그래픽카드", size=int(a), limit=int(b)
            )
        if kind == "balance":
            a, b = re.search(r"확정 총비용 (\d+)만 원 지출 상한 (\d+)만 원", text).groups()
            return dict(spent=int(a), limit=int(b))
        if kind == "cart":
            cap, a, u, q = re.search(
                r"한도 (\d+)원. 기본 (\d+)원에 개당 (\d+)원짜리 .+? (\d+)개 추가", text
            ).groups()
            return dict(budget=int(cap), before=int(a), unit=int(u), qty=int(q))
    if split == "v10":
        if kind == "upgrade":
            cap, subtotal, role, current = re.match(
                r"한도 (\d+)원 / 견적 (\d+)원 / 현재 (GPU|CPU) (\d+)원", text
            ).groups()
            limit = re.search(r"별도 GPU 한도 (\d+)원", text)
            return dict(
                budget=int(cap),
                rest=int(subtotal) - int(current),
                role=role,
                current=int(current),
                limit=int(limit[1]) if limit else None,
            )
        if kind == "cart":
            a, q, u, cap = re.match(
                r"기존 합계 (\d+)원 / .+? (\d+)개 추가 / 개당 (\d+)원 / 한도 (\d+)원", text
            ).groups()
            return dict(budget=int(cap), before=int(a), qty=int(q), unit=int(u))
        if kind == "balance":
            cap, a = re.search(r"한도 (\d+)만 원.+?(?:견적|소계) (\d+)만 원", text).groups()
            return dict(limit=int(cap), spent=int(a))
    raise ValueError("알 수 없는 시험 형식")


def replay(groups):
    """위험 항목의 문장을 서버에서 전담하는 실험을 원점수와 분리해 기록한다."""
    report = {}
    for split, rows, topics, grader in [
        ("v9", ten.exams()["v9"], {"quote", "balance", "cart", "clearance"}, nine.grade),
        (
            "v10",
            v7.build.load(ten.DATA / "test.jsonl"),
            {"balance", "cart", "upgrade"},
            checks.grade,
        ),
    ]:
        records = []
        for r in rows:
            k = r["topic"]
            if k not in topics:
                continue
            answer = render(k, snapshot(split, k, r["facts"]))
            if not nine.passed(grader(r, answer)):
                raise ValueError(("서버 응답 확인 필요", r["id"], answer))
            records.append(dict(id=r["id"], topic=k, answer=answer))
        if len(records) != (336 if split == "v9" else 192):
            raise ValueError("서버 비교 대상 수량 변경")
        report[split] = dict(records=records, models={})
        replacements = {x["id"]: x["answer"] for x in records}
        for name in (V9, V10):
            preds = v7.read(OLD / f"{'v9' if split == 'v9' else 'test'}-{name}.json")
            scorer = nine.summarize if split == "v9" else checks.score
            raw = scorer(rows, preds)
            guarded = scorer(
                rows,
                [dict(id=p["id"], answer=replacements.get(p["id"], p["answer"])) for p in preds],
            )
            diff = ten.changes(raw, guarded)
            if diff["regressed"]:
                raise ValueError("서버 판정 퇴행")
            report[split]["models"][name] = dict(
                raw=raw["passed"],
                with_server=guarded["passed"],
                fixed=len(diff["fixed"]),
                focus=len(set(diff["fixed"]) & set(groups["regressed"])),
                by_topic=dict(Counter(r["topic"] for r in rows if r["id"] in diff["fixed"])),
            )
    return report
