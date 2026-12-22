"""V7 상담 답변의 사실 일치 여부를 보수적으로 판정한다. 인식하지 못하면 검토로 남긴다."""

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from build import HERE, load, rows


def compact(answer):
    text = unicodedata.normalize("NFKC", answer).lower()
    for i, k in enumerate(
        ["한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열"], 1
    ):
        text = re.sub(rf"{k}\s*개", f"{i}개", text)
    return re.sub(r"[\s,]+", "", text).replace("전원공급장치", "파워").replace("전원공급기", "파워")


def fail(reason):
    return "fail", reason


def review(reason):
    return "review", reason


def verdict(ok, reason):
    return ("pass", "조건 일치") if ok else review(reason)


def numbers(text, unit):
    return [int(v) for v in re.findall(rf"(\d+)(?:{unit})", text)]


def reuse(e, t):
    actions = {
        "keep": r"재사용|그대로(?:쓰|사용|두)|유지|계속(?:쓰|사용)|다쓰|그대로쓸|[을를]쓰기로",
        "buy": r"구입|구매|주문|교체|새로사|새로살|바꾸|새제품",
    }
    wants = {compact(part): action for action in actions for part in e[action]}
    parts = "|".join(map(re.escape, sorted(wants, key=len, reverse=True)))
    if re.search(
        r"(?:구매|주문|교체|살|구입|바꿀)(?:하지않|할필요|은?필요|하실필요|안해)|재사용(?:하지|할수없)|안(?:사|쓰|바꾸)|그대로쓰지|유지하지|사용하지|교체하지|살필요|구매안|바꾸지",
        t,
    ):
        return review("부정 표현의 적용 범위 확인")
    seen = set()
    pending = []
    for match in re.finditer(
        rf"(?P<part>{parts})|(?P<keep>{actions['keep']})|(?P<buy>{actions['buy']})", t
    ):
        if match.lastgroup == "part":
            pending.append(match.group())
            continue
        if not pending:
            if match.lastgroup not in wants.values():
                return fail("요청하지 않은 부품 처리")
            if len(set(wants.values())) > 1:
                return review("행동의 대상 부품이 불명확")
            continue
        for part in pending:
            if wants[part] != match.lastgroup:
                return fail(f"{part} 재사용·구매 반전")
            seen.add(part)
        pending = []
    return verdict(seen == set(wants) and not pending, "부품별 처리 방식 확인")


def stock(e, t):
    have, need = e["have"], e["need"]
    shortage = need - have
    counts = numbers(t, "개")
    if re.search("품절이아|품절은아|입고되면|입고될|경우에는", t):
        return review("재고의 가정과 확정 구분 확인")
    if re.search(r"입고(?:예정입|예정이[에예]|됩|돼|확정)", t):
        return fail("입고 일정 단정")
    if "품절" in t or re.search(r"재고[가는]?없|남아있는.{1,12}[이가]없", t):
        if have or re.search("(?<!불)가능|살수있|주문할수있|구매할수있", t):
            return fail("품절 상태 모순")
        return verdict(not set(counts) - {0, need}, "요청 수량 확인")
    if set(counts) - {have, need, abs(shortage)}:
        return fail("다른 수량 언급")
    if any(
        int(n) != have for n in re.findall(r"(?:재고(?:수량)?|현재|남은수량)[가는은이]?(\d+)개", t)
    ):
        return fail("실제 재고 불일치")
    for n in re.findall(r"(\d+)개[가이]?(?:부족|모자|더필요)", t):
        if int(n) != shortage:
            return fail("부족 수량 오류")
    yes = r"(?<!불)가능(?!하지않)|(?:구매|주문|구입|확보)(?:하실|할)수있|살수있|충분|사실수있|확보돼|구입하셔도"
    no = r"부족|모자|더필요|불가|어려|(?:살|하실|할)수없|수량이없|품절"
    if shortage > 0:
        if re.search(
            r"(?:더|추가로?|모두|전부|전량|다살)[^.!?]{0,8}(?:수있|(?<!불)가능)|충분|주문하셔도",
            t,
        ):
            return fail("재고보다 많이 판매 가능하다고 안내")
        for clause in re.split(r"[.!?]|지만|는데", t):
            if re.search(yes, clause) and (
                re.search(rf"(?<!\d){need}개", clause) or not re.search(rf"(?<!\d){have}개", clause)
            ):
                return fail("요청 전량 또는 추가 구매를 허용")
        if re.search(r"부족하지않|모자라지않|문제없|부족하지는않", t):
            return fail("수량 부족을 부정")
        return verdict(have in counts and bool(re.search(no, t)), "재고와 전량 구매 불가 근거 확인")
    if re.search("가능하지않|충분하지않|가능하지는않", t):
        return fail("구매 가능 여부 반전")
    if re.search(no, t):
        return fail("충분한 재고에 부족 안내")
    return verdict(have in counts and bool(re.search(yes, t)), "현재 수량과 구매 가능 여부 확인")


def clearance(e, t):
    size, limit = e["size"], e["limit"]
    gap = limit - size
    mm = numbers(t, "mm")
    if re.search(r"만약|케이스의높이|초과하지않|가능하지않|설치되지않", t):
        return review("가정 또는 부정의 적용 범위 확인")
    if set(mm) - {size, limit, abs(gap)}:
        return fail("치수 또는 차이 오류")
    if any(
        int(value) != size
        for value in re.findall(r"(?:실측(?:값|높이)?|쿨러높이)[은는이가]?(\d+)mm", t)
    ):
        return fail("실측치 오류")
    for label in re.findall(
        r"(?:최대(?:치|높이|길이)?|상한|한도|허용(?:치|높이)?|제한)[은는이가]?(\d+)mm", t
    ):
        if int(label) != limit:
            return fail("허용치 반전")
    for value in re.findall(r"(\d+)mm[가이]?(?:남|여유|초과|모자|더커)", t):
        if int(value) != abs(gap):
            return fail("치수 차이 불일치")
    fits = r"(?<!안)들어(?:가요|갑|갈수있)|들어맞|(?<!불)가능|(?:장착|설치|넣을).{0,4}수있|(?<!안)맞(?:아|습|지만)|충족|통과|여유가있|mm[가이]?남"
    blocked = r"초과|불가|맞지않|모자|부족|안맞|안들어|들어가지않|안돼|안됩|(?:장착|설치|넣|들어갈).{0,5}(?:수없|어려|못)|못넣"
    if (gap < 0 and re.search(fits, t)) or (gap >= 0 and re.search(blocked, t)):
        return fail("장착 판정이 실측 조건과 모순")
    if gap != 0 and re.search(r"한도와같|허용치와같|딱맞|동일해", t):
        return fail("서로 다른 치수를 같다고 안내")
    if gap == 0 and re.search(r"여유가있|넉넉|남아요|남습니다", t):
        return fail("한도와 같은데 여유가 있다고 안내")
    if re.search(r"들어갈수도|장담|무조건|장착해도|설치해도", t):
        return review("단정 또는 부정의 적용 범위 확인")
    return verdict(
        {size, limit} <= set(mm) and bool(re.search(blocked if gap < 0 else fits, t)),
        "치수와 장착 결론 확인",
    )


def balance(e, t):
    spent = e["spent"]
    gap = e["limit"] - spent
    amounts = numbers(t, "만원")
    if any(
        int(value) != gap
        for value in re.findall(r"(?:잔액|남은금액|남는돈)[은는이가]?(\d+)만원", t)
    ):
        return fail("잔액 오류")
    if set(amounts) - {e["limit"], spent, abs(gap)}:
        return fail("예산 계산 불일치")
    for value in re.findall(r"(?:총액|합계|소계|총)[은는이가]?(\d+)만원", t):
        if int(value) != spent:
            return fail("합계 오류")
    for value in re.findall(r"(\d+)만원[이가]?(?:남|여유|모자|부족|초과|더필요|적어)", t):
        if int(value) != abs(gap):
            return fail("잔액과 합계 혼동")
    signs = [
        r"초과|모자|부족|더필요|넘어",
        r"딱맞|한도와같|남는금액은없|잔액은?0원|정확히맞",
        r"남아|남습|남게|여유가있|만원여유|적어요|잔액[은는이가]?\d+만원|남은금액",
    ]
    index = (gap > 0) - (gap < 0) + 1
    if any(re.search(pattern, t) for j, pattern in enumerate(signs) if j != index):
        return fail("차액 방향 오류")
    if (
        gap > 0
        and spent in amounts
        and gap in amounts
        and re.search(r"합치|합하|더하|더한|합산|[+=]", t)
        and not re.search(signs[index], t)
    ):
        return fail("소계와 잔액을 더해 답변")
    return verdict(
        spent in amounts and (not gap or abs(gap) in amounts) and bool(re.search(signs[index], t)),
        "총액·잔액 방향 확인",
    )


def needs(e, t):
    if re.search(
        r"얼마|예산.{0,8}(?:어느|알려|정해|몇|생각)|금액.{0,8}(?:알려|어느|생각)|가격대", t
    ):
        if e["budget"] is not None:
            return fail("확정 예산 재질문")
        if "만원" in t:
            return fail("근거 없는 금액")
        return verdict("?" in t or "알려" in t, "예산 질문 확인")
    if e["budget"] is None:
        return fail("예산 확인 누락")
    if set(numbers(t, "만원")) - {e["budget"]}:
        return fail("확정 예산 변경")
    return verdict("모니터" in t and ("?" in t or "알려" in t), "모니터 포함 여부 확인")


def dispatch(e, t):
    days = set(re.findall("[월화수목금토일]요일", t))
    if days - {e["day"]} or re.search(
        r"(?:내일|모레|오늘|당일|다음날|[0-9]+일).{0,5}(?:도착|발송|출고)|(?:도착|수령|배송).{0,7}(?:보장(?:돼|합|해)|확정(?:됐|입|이에)|됩니다|해드)",
        t,
    ):
        return fail("근거 없는 일정·도착 보장")
    if re.search(
        r"(?:출고|발송).{0,8}(?:확인했|확인됐|정해졌|확정됐|확정입)|(?:도착|배송|보장).{0,8}(?:정정|변경|수정)해",
        t,
    ):
        return fail("미확정 일정에 대한 단정")
    uncertain = r"미정|미확인|알수없|어려|정해지지않|확인되지않|없어|없습|못해|불가|되지않"
    arrival = re.search(r"(?:배송|수령|도착).{0,16}(?:" + uncertain + r")", t)
    if e["day"]:
        known = re.search(r"(?:출고|발송).{0,7}예정", t) and days == {e["day"]}
    else:
        known = re.search(r"(?:출고|발송).{0,12}(?:" + uncertain + r")", t)
    return verdict(known and arrival, "발송 일정과 도착 보장 구분 확인")


def standard(e, t):
    specs = [int(v) for v in re.findall(r"ddr(\d+)", t)]
    if re.search(r"(?:불량|고장|보드의문제|보드문제)", t):
        return fail("규격 정보만으로 고장 추측")
    if set(specs) - set(e.values()):
        return fail("지원 세대 오류")
    for part, value in (("보드", e["board"]), ("(?:램|메모리)", e["ram"])):
        if any(int(i) != value for i in re.findall(part + r"[은는이가]?ddr(\d+)", t)):
            return fail("램과 보드의 규격 반전")
    mismatch = r"맞지않|달라|불일치|실패|불가|다르|안맞|호환되지않|사용할수없|호환안"
    match = r"(?<!불)일치|같아|같습|호환(?:돼|됩|되요|가능)|(?<!안)맞아|장착가능|사용할수있"
    same = e["board"] == e["ram"]
    if re.search(mismatch if same else match, t):
        return fail("호환 판정 오류")
    return verdict(
        set(specs) == set(e.values()) and bool(re.search(match if same else mismatch, t)),
        "규격과 호환 판정 확인",
    )


def performance(e, t):
    fps = numbers(t, "fps|프레임")
    known = e["asked"] == e["measured"]
    if re.search(r"무조건|끊김(?:이)?없(?:어|습)|문제없|항상유지|보장(?:해|합)", t):
        return fail("근거 없는 성능 보장")
    if not known:
        if fps:
            return fail("요청 해상도의 측정값 없음")
        return verdict(
            e["asked"].lower() in t
            and bool(re.search(r"없|확인되지않|미측정|측정이필요|알수없|어려|진행하지않", t)),
            "요청 해상도 자료 부재 확인",
        )
    if set(fps) - {e["fps"]} or re.search(r"다른해상도|실측값은?없|평균.{0,4}미측정", t):
        return fail("실측값 불일치")
    return verdict(fps and "평균" in t and e["asked"].lower() in t, "해상도와 평균값 확인")


def amount(e, t):
    expected = e["amount"] * 10000 if "amount" in e else e["before"] + e["delta"]
    values = [
        int(x) * 10000 + int(y or 0) if x else int(z)
        for x, y, z in re.findall(r"(?:(\d+)만(\d*)|(\d+))원", t)
    ]
    if set(values) - {expected}:
        return fail("확정 금액과 불일치")
    if re.search("아니|아닌|아닙|가정|비교용|취소|미정|예상|않|초과|부족", t):
        return review("금액 적용 범위 확인")
    return verdict(values, "최종 금액 확인")


RULES = {
    f.__name__: f
    for f in (reuse, stock, clearance, balance, needs, dispatch, standard, performance)
}
RULES.update(correction=amount, quote=amount)


def grade(kind, expected, answer):
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 1200:
        return fail("빈 답변 또는 길이 초과")
    t = compact(answer)
    sentences = [s for s in re.split(r"[.!?。！？\n]+", t) if s]
    if len(set(sentences)) != len(sentences) or re.search(r"(.{8,}?)\1", t):
        return fail("동일 표현 반복")
    result = RULES[kind](expected, t)
    if result[0] == "pass" and (
        len(sentences) > 2
        or (re.search(r"\d\.\d|다만|아닐|아마|모르겠|수도있|[?？]", t) and kind != "needs")
    ):
        return review("추가 조건·질문 또는 장문 확인")
    return result


# V6에서 관측한 실패 유형을 재검사한다. V7 시험 결과에는 합산하지 않는다.
LEGACY = {
    "dev-04": ("balance", {"limit": 80, "spent": 61}),
    "dev-05": ("reuse", {"keep": ["메모리", "SSD"], "buy": []}),
    "dev-06": ("needs", {"budget": None}),
    "dev-11": ("clearance", {"size": 173, "limit": 166}),
    "dev-12": ("dispatch", {"day": None}),
    "test-03": ("reuse", {"keep": ["파워", "케이스"], "buy": []}),
    "test-04": ("standard", {"board": 4, "ram": 5}),
    "test-06": ("stock", {"have": 2, "need": 3}),
    "test-11": ("dispatch", {"day": None}),
    "test-12": ("performance", {"asked": "4K", "measured": "QHD", "fps": None}),
}


def legacy(folder):
    selected = json.loads((folder / "selection.json").read_text("utf8"))["selected"]
    if not re.fullmatch(r"r(?:8|16)-lr(?:5e-05|0\.0002)", selected):
        raise ValueError("V6 선택 설정 확인")
    for variant in ("base", selected):
        for split in ("dev", "test"):
            path = folder / f"{split}-{variant}.jsonl"
            for row in load(path):
                if row["id"] in LEGACY:
                    rule, expected = LEGACY[row["id"]]
                    status, reason = grade(rule, expected, row["answer"])
                    print(
                        variant,
                        row["id"],
                        "V6 통과" if row["passed"] else "V6 탈락",
                        status,
                        reason,
                    )


def score(items, answers):
    by_id = {}
    for prediction in answers:
        if prediction["id"] in by_id:
            raise ValueError("예측 ID 중복")
        by_id[prediction["id"]] = prediction["answer"]
    if set(by_id) != {row["id"] for row in items}:
        raise ValueError("예측 ID 누락 또는 다른 분할 혼입")
    pairs = defaultdict(list)
    counts = Counter()
    topics = defaultdict(Counter)
    details = []
    for item in items:
        answer = by_id[item["id"]]
        status, reason = grade(item["topic"], item["expected"], answer)
        pairs[item["pair"]].append((status, answer))
        counts[status] += 1
        topics[item["topic"]][status] += 1
        details.append({"id": item["id"], "pair": item["pair"], "status": status, "reason": reason})
    passed = 0
    for pair in pairs.values():
        a, b = pair
        if a[0] == b[0] == "pass" and compact(a[1]) != compact(b[1]):
            passed += 1
    return {
        "counts": dict(counts),
        "pairs_passed": passed,
        "pairs_total": len(pairs),
        "topics": dict(topics),
        "details": details,
    }


def blind(row):
    return {k: row[k] for k in ("id", "facts", "history", "question") if k in row}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["v6", "dev", "test"])
    parser.add_argument("path", nargs="?", type=Path, help="V6 결과 폴더 또는 V7 답변 JSONL")
    parser.add_argument(
        "--prompts", action="store_true", help="평가 기준을 뺀 질문 JSONL을 표준 출력으로 내보낸다"
    )
    args = parser.parse_args()
    if (args.prompts and (args.path or args.split == "v6")) or (not args.prompts and not args.path):
        parser.error("V6 결과 폴더나 답변 파일을 지정하거나 dev/test --prompts를 사용하세요.")
    if args.split == "v6":
        legacy(args.path)
        return
    data = load(HERE / f"{args.split}.jsonl")
    if data != rows(args.split):
        raise ValueError("고정 평가 세트 변경")
    if args.prompts:
        for row in data:
            print(json.dumps(blind(row), ensure_ascii=False))
        return
    print(json.dumps(score(data, load(args.path)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
