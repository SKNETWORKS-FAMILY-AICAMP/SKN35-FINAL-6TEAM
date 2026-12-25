"""동결한 V12에 새 질문으로 실시하는 10% 규모의 별도 평가. 기존 시험은 변경하지 않는다."""

import argparse
import hashlib
import json
import random
import tempfile
from collections import Counter
from pathlib import Path

import build_v12
import pod_eval
import run_v12 as run
from assessment import ALL, DATA, evaluate, nine, pc, score, v7, v8
from scenarios import WEIGHTS, situation

ROOT = v8.ROOT / "reply-v12-retest"
TOTAL = pod_eval.TOTAL
SEED = 2026122302
# 첫 절과 두 번째 절은 같은 요청의 서로 다른 요소다. 질문별로 두 절을 모두 바꾼다.
FORMS = {
    "balance": (
        "이대로 결제하면 총 몇 만원인가요|실제 나갈 금액부터 적어 줘|견적서 합산 금액을 먼저 볼래요|전부 합친 지출이 얼만지 궁금해|이번 조립에 드는 총비용이 얼마죠|다 합치면 몇 만원 들어",
        "남거나 모자란 금액도 만원 단위로요|상한이랑 차이가 얼마인지 방향도 알려줘|예산에 딱 맞는지 차액까지 부탁해요|정한 돈에서 얼마가 남거나 초과해|여유분이나 부족분은 몇 만원인지도요|남는지 더 필요한지 금액도 표시해 줘",
    ),
    "cart": (
        "정정한 개수를 반영한 총 결제액부터요|추가로 고른 것까지 전부 얼마죠|개수 바뀐 거 기준으로 합계부터 적어줘|추가 주문분을 넣으면 총액이 얼마야|장바구니에 더 담고 나서 전부 몇 원이지|수량 고친 뒤의 구매액부터 계산해 줘",
        "차액은 원 단위로 남는지 넘는지도요|추가로 필요한 돈이나 잔액까지 원으로 줘|얼마 초과인지 남는지도 정확히 몇 원인지|잔돈이 생기는지 모자라는지 원 단위까지|예산 대비 과부족도 일 원까지 계산해줘|한도와 비교해서 차이와 방향도 원으로요",
    ),
    "upgrade": (
        "다른 부품 비용은 그대로 잡고|아까 말한 부품 한 개만 등급을 올린다면|나머지 구성은 손대지 않는 선에서|기존 부품 대신 더 좋은 걸 넣고 싶어요|이번엔 한 군데만 성능 높여보자|다른 건 고정하고 이쪽만 업그레이드할 때",
        "어떤 부품을 몇 원까지 볼 수 있죠|교체할 부품명하고 허용되는 최고가를 알려 줘|그 부품 이름이랑 가격 상한만 원으로 적어주세요|바꿀 대상과 후보 가격 끝선이 궁금해|무슨 부품에 최대 몇 원까지 쓸 수 있나요|어디를 얼마까지 올릴 수 있을지 원 단위로요",
    ),
    "either": (
        "GPU랑 CPU를 따로 봐 줘|글카를 바꿀지 프로세서를 바꿀지 고민돼요|그래픽카드와 CPU 가격을 비교하고 싶어|그래픽을 올리는 경우와 CPU 올리는 경우|GPU 쪽이랑 CPU 쪽 두 안을 놓고|글카 아니면 시피유 하나에만 투자할래",
        "각각 그것만 바꾸면 몇 원짜리까지 돼|한 부품씩만 교체할 경우의 최고가를 따로 적어 줘|둘 중 하나만 고를 때 두 한도를 원으로 보여주세요|단독 교체로 각각 얼마짜리까지 가능한가요|한쪽에만 여유분을 쓸 때 두 상한은 얼마죠|각자 교체하는 경우 최대 금액을 나눠 알려 줘",
    ),
    "candidate": (
        "이 컴퓨터에 장착되고 확실히 성능이 오르는 것 중에|현재 구성보다 실제로 빠르고 규격도 맞는 걸로|호환이 확인되고 속도도 나아지는 안이 있다면|더 빠르면서 지금 보드에 맞는 후보만 보고|실제로 성능이 향상되고 장착 가능한 쪽으로|맞지도 않거나 빨라지지 않는 건 빼고",
        "예산 안에서 한 안만 골라 줘 없으면 유지할게|허용 가격을 넘지 않는 안 하나 없으면 그대로요|한도 내에서 추천할 게 있나 없으면 원안 유지|지금 가격 조건까지 충족하는 게 있어 없으면 둘게|가격도 맞는 후보 하나만 없으면 교체 안 할게요|돈 안 넘는 안 하나만 짚어줘 없다면 그대로 가자",
    ),
    "correction": (
        "앞에서 한 번 번복했는데|취소한 한도랑 헷갈려서요|마지막에 금액을 다시 정했죠|중간에 이야기한 건 무시하고|예산 수정한 내역 중에서|예전 숫자는 꺼내지 말고",
        "최종 승인 금액 하나만 확인할게요|현재 쓰기로 정한 금액만 한 번 불러 줘|결국 예산 몇 만원으로 잡았지|확정된 예산만 한 줄로 적어주세요|지금 유효한 상한 하나가 뭐야|반영할 액수 하나만 다시 말해 줘",
    ),
    "reuse": (
        "주변기기를 중복 구매할까 봐요|정정한 내용으로 두 물건을 정리하려고|두 품목을 다 주문하는 게 맞나 헷갈려|아까 말한 물건들 챙겨 가려는데|기존 장비 처리 방식을 확인할게요|견적에 중복으로 잡힌 게 없게",
        "각각 재사용인지 새로 살 건지 짚어 줘|두 개 다 유지와 신규 구매로 구분해 주세요|어떤 걸 가져가고 뭘 새로 사는지 둘 다 알려줘|두 물건을 계속 쓸지 다시 살지 각각 뭐였지|품목별로 보유품을 쓸지 구입할지 확인해 줘|두 물건 모두 각자 재사용인지 구매인지 답해 줘",
    ),
    "needs": (
        "우선 비용 그다음 모니터로 정하죠|돈부터 정하고 디스플레이 포함을 정할래|모니터 얘기는 예산 정한 뒤에 해요|총액부터 화면 포함 순서로 진행할게|한도를 먼저 정하고 다음이 모니터예요|예산 확인하고 화면 추가 여부를 볼 거야",
        "아직 말 안 한 것 하나만 물어봐 주세요|정한 거 되묻지 말고 다음 질문 한 개만 줘|그 순서로 비어 있는 항목 딱 하나만 물어봐|다음에 필요한 정보 하나만 질문해 줘요|결정 안 된 것 중 첫 번째만 물어볼래|지금 더 정해야 하는 거 한 가지만 질문해 줘",
    ),
    "performance": (
        "해상도를 방금 고친 기준으로|다른 해상도 결과는 제외하고|지금 쓸 화면 설정과 동일한 자료에서|내가 마지막에 고른 해상도에 맞춰서|설정이 정확히 같은 기록만 가지고|이전 옵션 수치를 대신 쓰지 말고",
        "직접 잰 평균 프레임이 있나요|실제 평균 FPS만 없으면 없다고 해 줘|측정한 평균값이 확인되는지 봐주세요|직접 테스트한 평균 수치만 알려 줘|추정치 말고 평균 몇 프레임으로 기록됐나요|게임 실측 평균이 있으면 얼마인지 궁금해",
    ),
    "dispatch": (
        "창고에서 보내는 날은 언제로 잡혀 있나요|박스가 출발하는 요일을 알 수 있어|판매점 발송 날짜가 정해졌는지 궁금해요|출고 계획부터 확인해 줘|택배로 넘기는 일정부터 말해 줘|발송 시점이 어떻게 되죠",
        "제가 받는 날짜도 보장되나요|실제 도착일도 확정인지 따로 알려 줘|수령하는 날은 약속 가능한 거야|우리 집에 도착할 때까지 확정됐나요|받을 날짜까지 정해졌는지도 확인해 줘|출발 말고 도착하는 날도 확실해요",
    ),
    "delivery": (
        "지금 몇 개 있고 신청한 만큼 다 되나요|남은 개수와 전량 구매 여부를 먼저 알려줘|현재 수량으로 모자라는지 몇 개 있는지도|재고 숫자랑 전부 확보 가능한지 확인해요|희망 수량을 채울 수 있나 재고 수도 부탁해|보유 수량과 전부 살 수 있는지 짚어 줘",
        "보내는 날과 받는 날도 구분해 주세요|출고 예정이랑 도착 보장 여부도 알려줘|발송일과 수령일 확정 여부까지 궁금해요|택배 언제 부치고 언제 받는지도요|언제 출발하고 도착은 확실한지도 말해 줘|배송 출발과 도착 일정도 같이 확인해요",
    ),
    "combined": (
        "이쪽은 보유 개수랑 다 살 수 있는지|이번 건은 재고 숫자와 전량 가능 여부만|첫 주문에서 몇 개 있고 전부 되는지|여기 주문량을 채울 수 있나 재고 수도 같이|우리 쪽은 남은 수량과 다 구할 수 있는지|앞에 건 몇 개 있고 수량 맞출 수 있는지",
        "다른 견적은 최신 합계만 원으로 적어 줘|별건에서는 수정한 최종 금액만 알려주세요|나머지 주문은 조정 뒤에 총 몇 원이지|두 번째 건은 금액 고친 뒤 총액만 부탁해|따로 낸 견적은 바뀐 합계만 몇 원인가요|별도 주문에선 조정 후 총액만 확인할게요",
    ),
}

SITES = [
    "편집실",
    "공방",
    "교무실",
    "동아리방",
    "사무실",
    "전시장",
    "세미나실",
    "실습실",
    "작업실",
    "강의실",
    "연구실",
    "서재",
    "스튜디오",
    "도서관",
    "회의실",
    "교육장",
    "상담실",
    "자료실",
]
USES = [
    "시각화",
    "자료정리",
    "회의중계",
    "설계검토",
    "렌더링",
    "영상재생",
    "원격협업",
    "콘텐츠제작",
    "데이터분석",
    "문서편집",
    "발표준비",
    "프로젝트관리",
    "실시간녹화",
    "사진편집",
    "디자인",
    "포트폴리오제작",
    "자료검색",
]


def normalize_evidence(facts):
    return (
        facts.replace("예산 상한", "사용 가능액")
        .replace("전체 지출", "견적 총액")
        .replace("현재고", "판매 가능 수량")
        .replace("발송 계획", "출고 예정")
        .replace("발송 일정 없음", "출고 미정")
    )


def groups():
    rng = random.Random(SEED)
    if set(FORMS) != set(WEIGHTS):
        raise ValueError("주제 누락")
    contexts = [(a, b) for a in SITES for b in USES]
    order = list(FORMS)
    pools = {}
    for k in order:
        pools[k] = rng.sample(contexts, len(contexts))
    # 일부만 회수해도 같은 접두 구간에서 12개 주제가 고르게 나타나게 한다.
    for j in range(TOTAL // 4):
        i, pos = divmod(j, len(order))
        if not pos:
            rng.shuffle(order)
        topic = order[pos]
        site, use = pools[topic][i]
        idx = 40000 + i
        pair = [situation(topic, 0, idx, side) for side in range(2)]
        rng.shuffle(pair)
        first, second = [p.split("|") for p in FORMS[topic]]
        a, b = rng.sample(first, 2)
        c, d = rng.sample(second, 2)
        for variant, question in enumerate([a + ", " + c, b + " " + d]):
            tag = f"blind-{j:04}-{variant}"
            for side, (base, expected, answer) in enumerate(pair):
                _, facts = base["facts"].split(". ", 1)
                facts = normalize_evidence(facts)
                history = [
                    f"{site}에서 {use}용으로 쓸 본체 문의했었어요.",
                    "네, 이어서 말씀해 주세요.",
                    *base["history"][2:],
                ]
                row = dict(
                    base,
                    history=history,
                    facts=f"{site} {use}용. {facts}",
                    id=f"{tag}-{side}",
                    pair=tag,
                    expected=expected,
                    question=question,
                )
                # 생성 과정에서 정답 방향과 반대 조건 오답을 모두 검사한다.
                if not nine.passed(evaluate(row, answer)) or nine.passed(
                    evaluate(row, pair[1 - side][2])
                ):
                    raise ValueError(("정답 구별 실패", row["id"]))
                yield row


def validate(rows):
    stats = build_v12.validate(
        {
            "v12": v7.build.load(DATA / "focus.jsonl"),
            "dev12": v7.build.load(DATA / "dev.jsonl"),
            "test12": v7.build.load(DATA / "test.jsonl"),
            "expanded": rows,
        }
    )["expanded"]
    if (
        len(rows) != TOTAL
        or len({r["id"] for r in rows}) != TOTAL
        or len({r["facts"] for r in rows}) != TOTAL // 2
    ):
        raise ValueError("시험 크기 또는 중복 근거 오류")
    for i, x in enumerate(rows):
        if (
            x["pair"] != rows[i ^ 1]["pair"]
            or x["question"] != rows[i ^ 1]["question"]
            or x["facts"] == rows[i ^ 1]["facts"]
        ):
            raise ValueError("대조쌍 오류")
        y = rows[i ^ 2]
        if (
            x["facts"] != y["facts"]
            or x["history"] != y["history"]
            or x["expected"] != y["expected"]
            or v7.build.key(x["question"]) == v7.build.key(y["question"])
        ):
            raise ValueError("표현 쌍 오류")
        if v8.messages(x) != v8.messages(v7.evaluate.blind(x)) or "answer" in x:
            raise ValueError("시험 정답 유출")
    return stats


def write_rows(path, rows):
    with path.open("x", encoding="utf8") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)


def adapters(revision):
    paths = {}
    for i, model in enumerate(ALL[1:], 6):
        folder = v8.ROOT / f"reply-v{i}" / ("r8-lr0.0002" if i == 6 else model)
        done = v7.read(folder / "complete.json")
        config = folder / "adapter/adapter_config.json"
        if (
            pc.digest(folder / v7.WEIGHT) != done["adapter_sha256"]
            or v7.read(config)["revision"] != revision
            or (i > 6 and pc.digest(config) != done["config_sha256"])
        ):
            raise ValueError("어댑터 변경 " + model)
        paths[model] = folder / "adapter"
    return paths


def generate(out=ROOT):
    if out.exists():
        raise FileExistsError(out)
    revision = v7.read(v8.ROOT / "reply-v12/manifest.json")["revision"]
    adapters(revision)
    rows = list(groups())
    stats = validate(rows)
    tok = run.PRIOR.MacTokenizer(revision)
    prompts = [
        {"id": x["id"], "messages": v8.messages(v7.evaluate.blind(x))} for x in rows
    ]
    tokens = [v8.encode(tok, x) for x in rows]
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "frozen"
        folder.mkdir()
        write_rows(folder / "exam.jsonl", rows)
        write_rows(folder / "inputs.jsonl", prompts)
        stats.update(
            models=list(ALL),
            revision=revision,
            seed=SEED,
            batch=pod_eval.BATCH,
            max_prompt=max(map(len, tokens)),
            exam=pc.digest(folder / "exam.jsonl"),
            prompts=pc.digest(folder / "inputs.jsonl"),
            input_ids_sha256=hashlib.sha256(
                json.dumps(tokens, separators=(",", ":")).encode()
            ).hexdigest(),
        )
        v7.write(folder / "manifest.json", stats)
        folder.rename(out)
    print(
        "PASS",
        stats["rows"],
        stats["questions"],
        stats["max_prompt"],
        stats["topics"],
        stats["modes"],
    )


def evidence_key(row):
    facts = row["facts"]
    # V9 및 V11의 복습 행은 첫 문장부터 가격 등의 실제 조건을 담을 수 있다.
    if row["id"].startswith(("blind-", "v12-", "v11-")) and "origin_id" not in row:
        _, facts = facts.split(". ", 1)
    return row["topic"], normalize_evidence(facts)


def training_evidence():
    data = run.inputs()
    return {evidence_key(r) for split in ("base", "focus") for r in data[split]}


def summarize(rows, answers, training=None):
    report = score(rows, answers)
    details = report.pop("details")
    report["expressions"] = run.paraphrases(rows, {"details": details})
    if training is not None:
        unseen = [
            d
            for r, d in zip(rows, details, strict=True)
            if evidence_key(r) not in training
        ]
        report["outside_v12_evidence"] = {
            "total": len(unseen),
            "passed": sum(nine.passed(d) for d in unseen),
            "topics": dict(Counter(d["topic"] for d in unseen)),
        }
    for key in ("mode", "topic"):
        report[key + "_counts"] = dict(Counter(r[key] for r in rows))
    report["by_mode"] = dict(Counter(d["mode"] for d in details if nine.passed(d)))
    for mode in ("raw", "grounded"):
        subset = [x for x in details if x["mode"] == mode]
        report[mode] = {
            topic: {
                "passed": sum(nine.passed(x) for x in subset if x["topic"] == topic),
                "total": count,
            }
            for topic, count in Counter(x["topic"] for x in subset).items()
        }
    return report


def read_blocks(out, rows):
    checks = {}
    for line in (out / "results.sha256").read_text().splitlines():
        sha, path = line.split("  ", 1)
        name = path.removeprefix("results/")
        if name in checks or not path.startswith("results/"):
            raise ValueError("잘못된 회수 목록")
        checks[name] = sha
    answers = {name: [] for name in ALL}
    hashes = {}
    fingerprint = pc.digest(out / "SHA256SUMS")
    for name, start, filename in pod_eval.batches():
        file = out / "results" / filename
        if filename not in checks:
            break
        hashes[filename] = pc.digest(file)
        if hashes[filename] != checks[filename]:
            raise ValueError("회수 파일 해시 불일치")
        block = v7.read(file)
        pod_eval.validate(
            block, [x["id"] for x in rows[start : start + pod_eval.BLOCK]], fingerprint
        )
        if block["model"] != name or block["start"] != start:
            raise ValueError("응답 파일 불일치")
        answers[name].extend(block["answers"])
    if checks != hashes or {p.name for p in (out / "results").glob("*.json")} != set(
        hashes
    ):
        raise ValueError("결과 누락 또는 추가 파일")
    return answers, hashes


def verify(out=ROOT):
    meta = v7.read(out / "manifest.json")
    if meta["exam"] != pc.digest(out / "exam.jsonl") or meta["prompts"] != pc.digest(
        out / "inputs.jsonl"
    ):
        raise ValueError("시험 파일 변경")
    rows = v7.build.load(out / "exam.jsonl")
    if list(groups()) != rows or meta["topics"] != validate(rows)["topics"]:
        raise ValueError("시험 재현 실패")
    inputs = v7.build.load(out / "inputs.jsonl")
    for row, prompt in zip(rows, inputs, strict=True):
        if prompt != {"id": row["id"], "messages": v8.messages(v7.evaluate.blind(row))}:
            raise ValueError("정답 제외 입력 불일치")
    answers, hashes = read_blocks(out, rows)
    common = min(map(len, answers.values()))
    if not common:
        raise ValueError("여덟 모델 공통 시험 없음")
    training = training_evidence()
    report = {
        "complete": common == TOTAL,
        "common": common,
        "received": {k: len(v) for k, v in answers.items()},
        "files": hashes,
        "scores": {
            k: summarize(rows[:common], v[:common], training)
            for k, v in answers.items()
        },
    }
    target = out / f"comparison-{common}.json"
    v7.frozen(target, report, target.exists())
    print("공통 시험", common, {k: s["passed"] for k, s in report["scores"].items()})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify"])
    args = parser.parse_args()
    if args.action == "build":
        generate()
    else:
        verify()
