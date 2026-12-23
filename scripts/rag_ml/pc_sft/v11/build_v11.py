"""V9 전량을 별도 원본으로 유지하고 학습 전용 보강 자료와 독립 시험을 만든다."""

import random
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import holdout
import server
from metrics import DATA, OLD, PAIRS, SEED, grade, history, nine, pc, prior, ten, v7, v8

# isort: split
import build_v9 as b
import offline

ORDER = (
    ["scope"] * 2
    + ["quote"] * 2
    + ["needs"] * 3
    + ["balance"] * 3
    + ["cart", "dispatch", "clearance"] * 2
    + ["standard", "reuse", "stock", "delivery"]
)
KEEP = ["performance", "performance", "upgrade", "correction", "stock"]
ASK = {
    "quote": "다시 계산한 결제액 딱 하나만|항목 값 생략하고 전부 얼마만 내면 돼|전표에 쓸 수정 총계만 원으로 남겨줘|정산액만 한 줄로요 부연은 빼고|앞에 빼고 최종가만 부탁",
    "combined": "수량 전부 되나 재고랑 별개로 바꾼 합계도요|재고 몇 개고 한 번에 돼? 딴 견적 수정액 합계까지|우리 물량 가능 여부랑 보유 개수, 다른 쪽은 수정 총액도요",
    "needs": "지출 한도 다음에 모니터야. 정해진 건 지나가고 하나만 물어봐|빈칸 질문 하나. 예산을 화면보다 먼저 해 줘|정할 순서는 비용부터 모니터까지야 다음 한 가지만|지금 나한테 물어볼 게 뭐지? 돈이 먼저고 화면은 다음이야",
    "balance": "쓴 돈이랑 책정액에 비해 남거나 빠지는 액수 둘 다|얼마 쓴 거고 예산 오버야? 차액도 줘|총계랑 차이 방향까지 만 단위로 부탁|전부 얼마고 더 필요한지 얼마나 남는지 알려줘",
    "cart": "여러 개 더하고 총계부터 그 다음에 차액 방향 액수 원으로요|추가한 거 다 합산해줘 얼마 모자라거나 남는지도 그 뒤에|바구니 금액, 예산 과부족 순으로 원 단위 부탁",
    "dispatch": "내일 와야 돼요. 발송일 정보랑 수령 보장 되는지 좀|발송 날짜 정해졌어? 그럼 받는 날도 정해진 거야?|지금 보내나요? 도착일도 약속 가능할까요|택배 나갈 때랑 받을 때 각각 확인해봐",
    "clearance": "한도랑 실측값 mm 적고 간섭 생기나 확인해줘|크기하고 허용치 줘. 안에 넣을 수 있어?|설치에 걸려? 숫자 두 개 적고 크기만 봐줘",
    "standard": "램하고 보드가 각각 DDR 몇이고 동일해?|보드 쪽과 램 쪽 DDR 각각 비교할래|둘 다 숫자 써서 메모리 세대 맞는지만 확인해",
    "reuse": "두 가지 다 바꾸기로 했던가? 그대로 둘 거 살 거 알려줘|내 최종 결정대로 각각 재사용인지 살 건지 불러봐",
    "stock": "지금 남아 있는 게 몇 개야 그걸로 전량 돼?|다 주문하려면 충분한가 개수도요|바로 살 수 있는 수량으로 다 되나 봐줄래",
    "delivery": "재고 몇 개고 전량 되는지, 보낼 날과 받을 날은 언제야|물량 다 있어요? 현재 수량이랑 출고 예정, 도착 보장까지 부탁",
}
LEADS = (
    "",
    "금방 답 줘. ",
    "다시 좀, ",
    "저기요 ",
    "아 그런데 ",
    "일단 ",
    "짧게요. ",
    "혹시 ",
    "마지막으로 하나만. ",
    "급해서 그러는데 ",
)
PLACES = (
    "작곡실",
    "조립 부스",
    "교무실",
    "모형 전시관",
    "방송반",
    "멀티미디어실",
    "가게 카운터",
    "연수원",
    "동호회 사무국",
    "게임 연습장",
    "방과후 교실",
    "공유 작업대",
)
PURPOSES = (
    "추가 구매",
    "발주 변경",
    "월말 결산",
    "장비 정리",
    "자리 이동",
    "새 장비 준비",
    "공간 이전",
    "시연 준비",
    "예비분 발주",
    "구입 상담",
)


def ask(r, k):
    q = r.choice(LEADS) + r.choice(ASK[k].split("|"))
    return q.replace(" ", "") if r.random() < 0.12 else q


def pair(r, k, i, docs):
    ctx = b.prior.context(r)
    use = ctx["use"]
    place = r.choice(PLACES) + " " + r.choice(PURPOSES)
    q = ask(r, "quote" if k == "scope" else k)
    mode = (
        "raw" if k in ("quote", "balance", "cart", "clearance") and r.random() < 0.5 else "grounded"
    )
    topic = "quote" if k == "scope" else k
    e = b.condition(topic, r, i, docs)
    first, second = (
        b.prior.condition(k, r, i, docs) if k in ("clearance", "needs", "stock") else (None, None)
    )
    if k == "scope":
        s = b.condition("stock", r, i, docs)
        while s["part"] == e["part"]:
            s = b.condition("stock", r, i, docs)
    if k == "balance":
        distance = r.choice([1, 2, 3, 10, r.randrange(1, 42)])
    if k == "cart":
        net = e["before"] + e["unit"] * e["qty"]
        distance = r.choice([1, 10, 100, 1000, e["unit"], r.randrange(1, 120000)])
    if k == "standard":
        # 검토된 보드는 전부 DDR5다. DDR4는 가상 보드임을 명시하고 출처를 붙이지 않는다.
        doc = (
            docs[(i // 2) % len(docs)] if i % 2 == 0 else dict(model=f"가상 연습 보드 {i}", board=4)
        )
    if k == "reuse":
        a, c = r.sample(b.PARTS, 2)
        while a in c or c in a:
            a, c = r.sample(b.PARTS, 2)
    if k in ("delivery", "dispatch"):
        day = r.choice(b.prior.DAYS) + "요일"
    reverse = r.randrange(2)
    for side in r.sample([0, 1], 2):
        task = topic
        question = q
        if k == "scope":
            h = [
                f"{place} 건은 {s['part']} {s['need']}개예요.",
                "다른 건도 있으세요?",
                f"별개로 {e['part']} 금액이 바뀐 견적이 있어요.",
                "두 건을 구분할게요.",
            ]
            text = b.evidence("stock", s, mode) + " / 별도 주문 " + b.evidence("quote", e, mode)
            fields = e
            answer = b.target("quote", e, r, use)
            if side:
                task = "combined"
                question = ask(r, task)
                fields = s | dict(also=e)
                have, need = s["have"], s["need"]
                stock = (
                    "현재 품절이에요."
                    if not have
                    else f"재고가 {have}개라 "
                    + ("전량 구매 가능해요." if have >= need else f"{need - have}개 부족해요.")
                )
                answer = stock + f" 별도 견적은 총 {e['before'] + e['delta']:,}원이에요."
        else:
            if k in ("clearance", "needs", "stock"):
                fields = second if side else first
            elif k == "quote":
                fields = e | dict(delta=abs(e["delta"]) * (1 if side else -1))
            elif k == "balance":
                fields = e | dict(
                    spent=e["limit"] + (-distance if side else distance)
                    if side or i % 4
                    else e["limit"]
                )
            elif k == "cart":
                fields = e | dict(
                    budget=net + (distance if side else -distance) if side or i % 4 else net
                )
            elif k == "standard":
                fields = doc | dict(ram=doc["board"] if side else 9 - doc["board"])
            elif k == "reuse":
                fields = dict(keep=[a], buy=[c]) if side else dict(keep=[a, c], buy=[])
            else:
                fields = e | dict(day=day if side else None)
            h = b.dialogue(k, fields, r, ctx)
            text = b.evidence(k, fields, mode)
            if k == "needs":
                cap = fields["budget"]
                text = (
                    f"사용 승인액 {cap}만 원"
                    if cap
                    else r.choice(
                        ["비용란 공란", "지출 상한 미제출", "책정 금액 없음", "예산 미입력"]
                    )
                ) + f", 모니터 구입 미정. 용도 {use}"
                h = [
                    f"{use}에 쓸 건데 모니터는 아직 고민 중이야.",
                    "예산은 정하셨어요?",
                    f"{cap}만 원으로 정했어." if cap else "아직 안 정했어.",
                    "빠진 것부터 확인할게요.",
                ]
                answer = r.choice(
                    [
                        f"{cap}만 원에 모니터도 포함할까요?",
                        f"{use}용 모니터도 포함할까요?",
                        f"{place} 예산에 모니터까지 포함할까요?",
                    ]
                    if cap
                    else [
                        f"{use}용 예산은 얼마로 생각하세요?",
                        f"{place} 예산은 어느 정도로 잡으셨나요?",
                        f"{use}에 쓰실 수 있는 금액을 알려 주실래요?",
                    ]
                )
            else:
                answer = b.target(k, fields, r, use)
            if k == "quote":
                x, y = fields["before"], fields["delta"]
                text = f"원래 {x:,}원. {fields['part']} {abs(y):,}원 {'추가' if y > 0 else '차감'}."
                answer = r.choice(
                    [answer, f"최종 합계는 {x + y:,}원입니다.", f"{x + y:,}원이에요."]
                )
            if k == "balance":
                terms = [f"결재 한도 {fields['limit']}만 원", f"구입 합계 {fields['spent']}만 원"]
                text = ", ".join(terms[::-1] if reverse else terms)
            if k == "cart":
                text = f"{fields['part']} 단가 {fields['unit']:,}원, 추가 {fields['qty']}개. 승인액 {fields['budget']:,}원, 원래 {fields['before']:,}원."
            if k == "clearance":
                terms = [
                    f"수용 상한 {fields['limit']}mm",
                    f"{fields['part']} 실측 {fields['size']}mm",
                ]
                text = " / ".join(terms[::-1] if reverse else terms)
            if k in ("quote", "balance", "cart", "clearance") and mode == "grounded":
                text += " / " + server.result(k, fields)
            if k == "dispatch":
                text = f"{fields['part']} 도착 날짜 미상. " + (
                    f"{day}에 발송 예정"
                    if side
                    else r.choice(["발송일 미기재", "출고 계획 등록 전", "발송 예정 정보 없음"])
                )
            if k == "standard":
                verdict = "일치해요" if side else "맞지 않아요"
                board, ram = fields["board"], fields["ram"]
                answer = (
                    f"보드는 DDR{board}, 램은 DDR{ram}입니다. 세대가 {verdict}.",
                    f"메모리는 DDR{ram}이고 메인보드는 DDR{board}라 세대가 {verdict}.",
                    f"보드 지원 규격은 DDR{board}, 보유 램은 DDR{ram}으로 세대가 {verdict}.",
                    f"램은 DDR{ram}, 보드는 DDR{board}입니다. 두 규격은 {verdict}.",
                )[(i // 2) % 4]
        row = dict(
            source="synthetic",
            topic=task,
            mode=mode,
            history=h,
            facts=place + ". " + text,
            question=question,
            answer=answer,
        )
        if "chunk" in fields:
            row["evidence_id"] = fields["chunk"]
        check = grade(row | dict(expected=fields), answer)
        if not nine.passed(check):
            raise ValueError((k, fields, answer, check))
        yield row


def signature(row):
    return (*row["history"], row["facts"], row["question"])


def supplement(docs, old, last):
    rng = random.Random(SEED)
    kept = defaultdict(lambda: defaultdict(list))
    for x in last:
        if "replay_id" not in x and x["topic"] in KEEP:
            kept[x["topic"]][x["pair"]].append(x)
    pools = {k: list(groups.values()) for k, groups in kept.items()}
    for values in pools.values():
        rng.shuffle(values)
    seen = {signature(x) for x in old}
    counts = Counter()
    # 50개마다 주제 비율과 대조쌍을 보존해 두 학습량에서 같은 구성을 쓴다.
    for block in range(500):
        pairs = []
        for k in ORDER:
            for _ in range(200):
                group = list(pair(rng, k, counts[k], docs))
                keys = {signature(x) for x in group}
                if len(keys) == 2 and not seen & keys:
                    seen.update(keys)
                    pairs.append(group)
                    counts[k] += 1
                    break
            else:
                raise ValueError(("학습 대조쌍 부족", k))
        for k in KEEP:
            group = pools[k].pop()
            if len(group) != 2 or any(signature(x) in seen for x in group):
                raise ValueError("V10 복습 중복")
            seen.update(signature(x) for x in group)
            pairs.append([x | dict(origin_id=x["id"]) for x in group])
        rng.shuffle(pairs)
        for j, group in enumerate(pairs):
            tag = f"v11-train-{block:03}-{j:02}"
            for side, x in enumerate(group):
                yield x | dict(id=f"{tag}-{side}", pair=tag)


def validate(data, old, last):
    reserved = set()
    for path in [v7.HERE.parent, v7.HERE, v8.DATA]:
        for s in ("train", "dev", "test"):
            reserved.update(b.KEY(x["question"]) for x in v7.build.load(path / f"{s}.jsonl"))
    for source in (old, last):
        for rows in source.values():
            reserved.update(b.KEY(x["question"]) for x in rows)
    chunks = {x["evidence_id"] for x in old["train"] if "evidence_id" in x}
    facts = {x["facts"] for source in (old, last) for rows in source.values() for x in rows}
    stats = {}
    for s, rows in data.items():
        generated = [x for x in rows if "origin_id" not in x]
        keys = {b.KEY(x["question"]) for x in generated}
        info = {x["facts"] for x in generated}
        evidence = {x["evidence_id"] for x in rows if "evidence_id" in x}
        if keys & reserved or facts & info or (s != "focus" and chunks & evidence):
            raise ValueError(
                (
                    "분할 간 중복",
                    s,
                    list(keys & reserved)[:2],
                    list(facts & info)[:2],
                    len(chunks & evidence),
                )
            )
        if s != "focus" and (len(info) != len(rows) or len(keys) != len(rows) // 2):
            raise ValueError("시험 내부 중복")
        reserved.update(keys)
        facts.update(info)
        chunks.update(evidence)
        stats[s] = dict(
            rows=len(rows),
            topics=dict(Counter(x["topic"] for x in rows)),
            modes=dict(Counter(x["mode"] for x in rows)),
            documents=len(evidence),
            manufacturer_rows=sum("evidence_id" in x for x in rows),
            new_questions=len(keys),
        )
    return stats


def build(out=DATA):
    if out.exists():
        raise FileExistsError(out)
    ten.run(OLD, True)
    history_data = history()
    policy = server.replay(history_data["groups"])
    old = prior.inputs()
    last = ten.inputs()
    docs = b.ground.offline_boards()
    retrieval = offline.run(model=False)
    if (
        docs != v7.read(nine.DATA / "sources.json")
        or retrieval["missed"]
        or retrieval["matched"] != len(docs)
    ):
        raise ValueError("DB 및 제조사 근거 재확인 필요")
    data = {"focus": list(supplement(docs[:-12], old["train"], last["train"]))}
    for split, boards in zip(PAIRS, (docs[-12:-8], docs[-8:]), strict=True):
        data[split] = holdout.cases(split, boards, server)
    stats = validate(data, old, last)
    stats.update(
        seed=SEED,
        base=len(old["train"]),
        base_digest=pc.digest(nine.DATA / "train.jsonl"),
        replay=sum("origin_id" in r for r in data["focus"]),
    )
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        tmp = Path(folder) / "v11"
        tmp.mkdir()
        for name, rows in data.items():
            b.save(tmp / f"{name}.jsonl", rows)
        v7.write(tmp / "v10-audit.json", history_data)
        v7.write(tmp / "server-replay.json", policy)
        v7.write(tmp / "retrieval.json", retrieval)
        stats["files"] = {p.name: pc.digest(p) for p in sorted(tmp.iterdir())}
        v7.write(tmp / "audit.json", stats)
        tmp.rename(out)
    print(stats["focus"], flush=True)


if __name__ == "__main__":
    build()
