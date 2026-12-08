"""KSS 행 번호로 평가용, 기준 음성 후보, 학습 묶음(약 30분, 약 3시간)을 나눕니다.

입력은 fetch_kss_meta.py 가 저장소 밖에 만든 JSONL 이고, 출력에는 행 번호만 들어갑니다(KSS 글은 넣지 않음).
같은 입력과 시드면 늘 같은 결과가 나옵니다.

    python voice-tts/data/make_splits.py --meta C:/dev/buildwise-voice-data/kss_meta.jsonl \
        --out voice-tts/data/kss_splits.json

나누는 규칙
- 거르기: 1.6초 미만, 초당 글자 수(띄어쓰기와 문장부호 뺌)가 1~99 백분위 밖, 숫자나 영문이 남은 행
- 평가용 200개: 행 순서 4구간 x 길이 3구간에서 고르게. 문장이 한 번만 나오는 행에서만 고른다
- 기준 음성 후보: 해요체로 끝나는 6~9초 클립(평가용 제외). 파드에서 화자 임베딩 중심에 가까운 것을 고른다
- 학습 묶음: 해요체와 의문문 위주. 길이의 약 15% 는 원본 순서에서 붙어 있는 행 2~4개를 이은 8~20초 표본으로
  채운다(마지막 행이 해요체나 의문문인 것만)
- text_order_sha256: 행 순서대로 이은 expanded_script 의 해시. 파드에서 parquet 를 읽은 순서가 같은지 대조한다
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import re
from pathlib import Path

SEED = 20261208
HELDOUT = 200
TARGETS = {"train_30m": 30 * 60, "train_3h": 3 * 60 * 60}
CONCAT_SHARE = 0.15
CONCAT_MIN, CONCAT_MAX = 8.0, 20.0
MIN_DURATION = 1.6
REF_MIN, REF_MAX = 6.0, 9.0

_PUNCT = re.compile(r"[\s\.\,\?\!\"'…·~\-]")
_TAIL = re.compile(r"[\s\.\?\!\"'…~]+$")


def letters(text: str) -> int:
    return len(_PUNCT.sub("", text))


def is_haeyo(text: str) -> bool:
    return _TAIL.sub("", text).endswith("요")


def is_question(text: str) -> bool:
    return text.rstrip().endswith("?")


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def text_order_sha256(rows: list[dict]) -> str:
    ordered = sorted(rows, key=lambda r: r["id"])
    joined = "\n".join(r["expanded"] for r in ordered)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def build(
    rows: list[dict],
    seed: int = SEED,
    targets: dict[str, float] = TARGETS,
    heldout_count: int = HELDOUT,
) -> dict:
    rng = random.Random(seed)
    total = len(rows)
    by_id = {r["id"]: r for r in rows}
    speed = {r["id"]: letters(r["expanded"]) / r["duration"] for r in rows if r["duration"] > 0}
    low, high = percentile(list(speed.values()), 0.01), percentile(list(speed.values()), 0.99)

    counts: dict[str, int] = {}
    for r in rows:
        counts[r["expanded"].strip()] = counts.get(r["expanded"].strip(), 0) + 1

    def usable(r: dict) -> bool:
        return (
            r["duration"] >= MIN_DURATION
            and low <= speed.get(r["id"], 0) <= high
            and not re.search(r"[0-9A-Za-z]", r["expanded"])
        )

    pool = [r for r in rows if usable(r)]

    # 평가용: 위치 4구간 x 길이 3구간
    short, long_ = (
        percentile([r["duration"] for r in pool], 1 / 3),
        percentile([r["duration"] for r in pool], 2 / 3),
    )

    def cell(r: dict) -> tuple[int, int]:
        band = 0 if r["duration"] < short else (1 if r["duration"] < long_ else 2)
        return (r["id"] * 4 // total, band)

    cells: dict[tuple[int, int], list[dict]] = {}
    for r in pool:
        if counts[r["expanded"].strip()] == 1:
            cells.setdefault(cell(r), []).append(r)
    keys = sorted(cells)
    heldout: list[int] = []
    per_cell = heldout_count // len(keys)
    extra = heldout_count - per_cell * len(keys)
    for index, key in enumerate(keys):
        want = per_cell + (1 if index < extra else 0)
        heldout += [r["id"] for r in rng.sample(cells[key], want)]
    heldout.sort()
    held_texts = {by_id[i]["expanded"].strip() for i in heldout}

    train_pool = [
        r for r in pool if r["id"] not in set(heldout) and r["expanded"].strip() not in held_texts
    ]
    styled = [r for r in train_pool if is_haeyo(r["expanded"]) or is_question(r["expanded"])]
    styled_ids = {r["id"] for r in styled}

    references = sorted(
        r["id"]
        for r in train_pool
        if is_haeyo(r["expanded"])
        and REF_MIN <= r["duration"] <= REF_MAX
        and counts[r["expanded"].strip()] == 1
    )

    # 이은 표본 후보: 이웃한 행 2~4개가 모두 학습 가능하고 끝 문장이 해요체나 의문문
    groups: list[list[int]] = []
    usable_ids = {r["id"] for r in train_pool}
    for start in range(total):
        for size in (2, 3, 4):
            ids = list(range(start, start + size))
            if not all(i in usable_ids for i in ids):
                break
            length = sum(by_id[i]["duration"] for i in ids) + 0.25 * (size - 1)
            if CONCAT_MIN <= length <= CONCAT_MAX and ids[-1] in styled_ids:
                groups.append(ids)
                break
    rng.shuffle(groups)

    sets: dict[str, dict] = {}
    used_single: list[int] = []
    used_groups: list[list[int]] = []
    order = styled[:]
    rng.shuffle(order)
    for name, target in sorted(targets.items(), key=lambda item: item[1]):
        taken = {i for g in used_groups for i in g} | set(used_single)
        concat_goal = target * CONCAT_SHARE
        concat_len = sum(sum(by_id[i]["duration"] for i in g) for g in used_groups)
        for g in groups:
            if concat_len >= concat_goal:
                break
            if taken.intersection(g):
                continue
            used_groups.append(g)
            taken.update(g)
            concat_len += sum(by_id[i]["duration"] for i in g)
        length = concat_len + sum(by_id[i]["duration"] for i in used_single)
        for r in order:
            if length >= target:
                break
            if r["id"] in taken:
                continue
            used_single.append(r["id"])
            taken.add(r["id"])
            length += r["duration"]
        sets[name] = {
            "single": sorted(used_single),
            "concat": sorted(used_groups),
            "clips": len(used_single) + sum(len(g) for g in used_groups),
            "seconds": round(length, 1),
            "concat_seconds": round(concat_len, 1),
        }

    result = {
        "dataset": "Bingsu/KSS_Dataset",
        "revision": "48fdfd7ab1dbc1a62e4e8a8b9f4c360259d51d3c",
        "id": "행 번호(0부터, 위 판의 train 분할 순서)",
        "seed": seed,
        "filters": {
            "min_duration": MIN_DURATION,
            "letters_per_second": [round(low, 3), round(high, 3)],
            "no_digits_or_latin": True,
        },
        "counts": {"rows": total, "usable": len(pool), "styled_train_pool": len(styled)},
        "text_order_sha256": text_order_sha256(rows),
        "targets": sorted(targets),
        "heldout": heldout,
        "reference_candidates": references,
        **sets,
    }
    canonical = json.dumps(result, ensure_ascii=False, sort_keys=True).encode()
    result["sha256"] = hashlib.sha256(canonical).hexdigest()
    return result


def check(result: dict, heldout_count: int = HELDOUT) -> None:
    held = set(result["heldout"])
    assert len(held) == heldout_count
    for name in result["targets"]:
        ids = set(result[name]["single"]) | {i for g in result[name]["concat"] for i in g}
        assert not ids & held, f"{name} 에 평가용 행이 섞였습니다"
    names = sorted(result["targets"], key=lambda n: result[n]["seconds"])
    for small_name, big_name in itertools.pairwise(names):
        small = set(result[small_name]["single"]) | {
            i for g in result[small_name]["concat"] for i in g
        }
        big = set(result[big_name]["single"]) | {i for g in result[big_name]["concat"] for i in g}
        assert small <= big, f"{small_name} 이 {big_name} 안에 있어야 합니다"
    assert not set(result["reference_candidates"]) & held


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--meta", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.meta.read_text(encoding="utf-8").splitlines()]
    result = build(rows)
    check(result)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    summary = {k: result[k] for k in ("counts", "filters", "sha256")}
    summary["reference_candidates"] = len(result["reference_candidates"])
    for name in result["targets"]:
        summary[name] = {k: result[name][k] for k in ("clips", "seconds", "concat_seconds")}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
