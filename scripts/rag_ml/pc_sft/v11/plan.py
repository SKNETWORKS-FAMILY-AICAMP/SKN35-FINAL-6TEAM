"""입력 무결성, 학습량, 개발 세트 선택 기준을 GPU 실행 전에 고정한다."""

import math
from collections import Counter

from metrics import DATA, HERE, OLD, PAIRS, TOPICS, V10, checks, nine, pc, prior, score, ten, v7, v8

PILOT = 9000
# V9 원본 대비 추가량. 두 구성의 파일 앞부분은 항상 같다.
MIXES = (12500, 25000)
GRID = {
    f"add{extra}-r{rank}-lr{lr:g}": (extra, (rank, lr, 0.05, 1))
    for extra in MIXES
    for rank in (16, 32)
    for lr in (0.0001, 0.0002)
}
DEV = {"dev9": nine.summarize, "dev10": checks.score, "dev": score}
EXAMS = {
    "v7": nine.summarize,
    "v8": nine.summarize,
    "v9": nine.summarize,
    "v10": checks.score,
    "test": score,
}


def counts(extra, pilot):
    if extra not in MIXES:
        raise ValueError("등록되지 않은 구성")
    if pilot:
        base = PILOT * nine.N_TRAIN // (nine.N_TRAIN + extra)
        return base, PILOT - base
    return nine.N_TRAIN, extra


def inputs():
    audit = v7.read(DATA / "audit.json")
    for file, digest in audit["files"].items():
        if pc.digest(DATA / file) != digest:
            raise ValueError("생성 자료 변경 " + file)
    if (
        audit["base"] != nine.N_TRAIN
        or pc.digest(nine.DATA / "train.jsonl") != audit["base_digest"]
    ):
        raise ValueError("V9 원본 변경")
    source = prior.inputs()
    data = {"base": source["train"], "dev9": source["dev"], "v9": source["test"]}
    for s in PAIRS:
        path = ten.DATA / f"{s}.jsonl"
        if pc.digest(path) != v7.read(ten.DATA / "audit.json")["files"][path.name]:
            raise ValueError("V10 시험 변경")
        data["dev10" if s == "dev" else "v10"] = v7.build.load(path)
    for s in ("v7", "v8"):
        data[s] = prior.legacy(s)
    for split, n in {
        "focus": max(MIXES),
        **{s: 2 * len(TOPICS) * p for s, p in PAIRS.items()},
    }.items():
        rows = v7.build.load(DATA / f"{split}.jsonl")
        train = split == "focus"
        tag = "v11-train-" if train else f"v11-{split}-"
        if (
            len(rows) != n
            or len({r["id"] for r in rows}) != n
            or Counter(x["topic"] for x in rows) != audit[split]["topics"]
            or set(Counter(x["pair"] for x in rows).values()) != {2}
        ):
            raise ValueError("분할 수량 또는 대조쌍 오류")
        for r in rows:
            if (
                r["source"] != "synthetic"
                or not r["id"].startswith(tag)
                or ("answer" in r) != train
                or ("expected" in r) == train
                or v8.messages(r) != v8.messages(v7.evaluate.blind(r))
            ):
                raise ValueError("입력 경계 오류")
        data[split] = rows
    if sum("origin_id" in x for x in data["focus"]) != 5000:
        raise ValueError("복습 수량 변경")
    for mix in MIXES:
        for pilot in (True, False):
            _, n = counts(mix, pilot)
            if set(Counter(x["pair"] for x in data["focus"][:n]).values()) != {2}:
                raise ValueError("부분 학습 쌍 분리")
    # V9 학습 전체를 보존하기 때문에 이전 실험 일부에 같은 조건 문장이 있다.
    # 개발은 겹치는 쌍을 통째로 제외한다. 이전 시험은 동결 원본도 병행한다.
    facts = {x["facts"] for s in ("base", "focus") for x in data[s]}
    questions = {v7.build.key(x["question"]) for s in ("base", "focus") for x in data[s]}
    data["original"] = {s: data[s] for s in EXAMS}
    data["overlap"] = {}
    for s in (*DEV, *EXAMS):
        rows = data[s]
        if any(v7.build.key(x["question"]) in questions for x in rows):
            raise ValueError("학습 질문과 중복 " + s)
        same = [x for x in rows if x["facts"] in facts]
        if same and s not in ("dev10", "v8", "v10"):
            raise ValueError("새 근거 중복 " + s)
        blocked = {x["pair"] for x in same}
        data[s] = [x for x in rows if x["pair"] not in blocked]
        data["overlap"][s] = dict(
            original=len(rows),
            shared=[x["id"] for x in same],
            excluded_pairs=sorted(blocked),
            independent=len(data[s]),
        )
    return data


def manifest():
    previous = ten.manifest()
    v7.frozen(OLD / "manifest.json", previous, True)
    env = v7.read(OLD / "environment.json")
    if env["revision"] != previous["revision"] or env["tokens"] != v7.read(
        ten.DATA / "local-tokens.json"
    ):
        raise ValueError("V10 환경 변경")
    prior.validate(OLD / V10, ten.PARAMS, ten.N, env)
    files = [
        HERE / p
        for p in ("metrics.py", "plan.py", "run_v11.py", "server.py", "build_v11.py", "holdout.py")
    ]
    files.extend(
        [
            DATA / "audit.json",
            DATA / "local-tokens.json",
            OLD / "manifest.json",
            OLD / V10 / v7.WEIGHT,
            OLD / V10 / "adapter/adapter_config.json",
            ten.DATA / "audit.json",
            nine.DATA / "audit.json",
            ten.DATA / "dev.jsonl",
            ten.DATA / "test.jsonl",
        ]
    )
    return dict(
        revision=env["revision"],
        files=[dict(file=str(p.relative_to(pc.ROOT)), sha256=pc.digest(p)) for p in files],
        seed=v7.SEED,
        batch=v7.BATCH,
        pilot=PILOT,
        grid={k: [m, list(v)] for k, (m, v) in GRID.items()},
        max_new=pc.MAX_NEW,
        decoding="greedy",
    )


def encode(data, tok, *, retain):
    samples = {}
    parts = {}
    for index, split in enumerate(("base", "focus")):
        rows = data[split]
        sizes = {counts(m, p)[index] for m in MIXES for p in (True, False)}
        total = targets = width = longest = 0
        saved = []
        start = 0
        for end in sorted(sizes):
            for i in range(start, end, v7.BATCH):
                batch = [v8.encode(tok, x) for x in rows[i : min(end, i + v7.BATCH)]]
                ids, masks, labels = v7.collate(batch, tok.eos_token_id)
                for (seq, p), tokens, mask, y in zip(batch, ids, masks, labels, strict=True):
                    if (
                        [x for x in y if x != -100] != seq[p:]
                        or [x for x, m in zip(tokens, mask, strict=True) if m] != seq[:-1]
                        or tokens[-(len(seq) - p) :] != seq[p - 1 : -1]
                    ):
                        raise ValueError("프롬프트 학습 또는 패딩 오류")
                    total += len(seq)
                    targets += len(seq) - p
                    width = max(width, len(seq))
                    longest = max(longest, len(seq) - p)
                if retain:
                    saved.extend(batch)
            parts[split, end] = dict(
                tokens=total, targets=targets, max_seq=width, max_target=longest
            )
            print(split, end, total, flush=True)
            start = end
        samples[split] = saved
    base = parts["base", nine.N_TRAIN]
    expected = v7.read(nine.DATA / "local-tokens.json")[str(nine.N_TRAIN)]
    if any(expected[k] != value for k, value in base.items()):
        raise ValueError("V9 원본 토큰 불일치")
    stats = {}
    for extra in MIXES:
        for pilot in (True, False):
            n, m = counts(extra, pilot)
            a, c = parts["base", n], parts["focus", m]
            stats[key(extra, pilot)] = dict(
                base=n,
                focus=m,
                steps=math.ceil((n + m) / v7.BATCH),
                tokens=a["tokens"] + c["tokens"],
                targets=a["targets"] + c["targets"],
                max_seq=max(a["max_seq"], c["max_seq"]),
                max_target=max(a["max_target"], c["max_target"]),
            )
    stats["max_prompt"] = {
        s: max(len(v8.encode(tok, x)) for x in data["original"].get(s, data[s]))
        for s in (*DEV, *EXAMS)
        if s != "v7"
    }
    stats["max_prompt"]["v7"] = max(
        len(
            tok.apply_chat_template(
                pc.prompt(v7.evaluate.blind(x)), tokenize=True, add_generation_prompt=True
            )
        )
        for x in data["v7"]
    )
    if stats["max_prompt"]["v7"] + pc.MAX_NEW > pc.LIMIT:
        raise ValueError("V7 평가 길이 초과")
    return samples, stats


def key(extra, pilot):
    return f"{'pilot' if pilot else 'full'}-{extra}"


def choose(dev, rows):
    if set(dev) != set(GRID) or set(rows) != set(DEV):
        raise ValueError("개발 세트 세 종류와 여덟 설정 필요")
    for results in dev.values():
        if set(results) != set(DEV):
            raise ValueError("개발 시험 누락")
        for s, r in results.items():
            actual = [x["id"] for x in r["details"]]
            desired = [x["id"] for x in rows[s]]
            if (
                actual != desired
                or not actual
                or any("-dev-" not in x for x in actual)
                or len(set(actual)) != len(actual)
                or r["pairs"] * 2 != len(actual)
            ):
                raise ValueError("동일한 개발 문항만 설정 선택에 사용")

    def order(name):
        group = dev[name].values()
        ratios = [r["pairs_passed"] / r["pairs"] for r in group]
        # 가장 약한 시험의 대조쌍 점수를 우선해 특정 생성기에 대한 편향을 줄인다.
        return (-min(ratios), -sum(ratios), -sum(r["passed"] for r in group), GRID[name])

    return min(GRID, key=order)
