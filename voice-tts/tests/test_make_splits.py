"""make_splits 의 나누기 규칙 시험(가짜 행으로)."""

from __future__ import annotations

import importlib.util
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_splits", ROOT / "data" / "make_splits.py")
make_splits = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_splits)

ENDINGS = ["좋아요.", "있어요?", "했다.", "갑니다.", "뭐예요?", "그래요."]
TARGETS = {"small": 10 * 60, "big": 40 * 60}


def fake_rows(n: int = 3000, seed: int = 1) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        letters = rng.randint(4, 30)
        body = "가나다라마바사아자차카타파하" * 3
        text = f"{body[:letters]} {i} {rng.choice(ENDINGS)}"
        text = text.replace(f" {i} ", f" {'일이삼사오육칠팔구'[i % 9] * (1 + i % 3)} ")
        rows.append(
            {"id": i, "expanded": text, "original": text, "duration": round(letters / 3.8 + 0.6, 3)}
        )
    rows[10]["expanded"] = "RTX 가 있어요."  # 영문이 남은 행은 거른다
    rows[11]["duration"] = 1.0  # 너무 짧은 행은 거른다
    rows[20]["expanded"] = rows[21]["expanded"] = "같은 문장이에요."
    return rows


def all_ids(entry: dict) -> set[int]:
    return set(entry["single"]) | {i for group in entry["concat"] for i in group}


def test_same_input_same_split():
    first = make_splits.build(fake_rows(), targets=TARGETS, heldout_count=60)
    second = make_splits.build(fake_rows(), targets=TARGETS, heldout_count=60)
    assert first["sha256"] == second["sha256"]
    assert first["text_order_sha256"] == make_splits.text_order_sha256(list(reversed(fake_rows())))


def test_heldout_is_kept_out_and_sets_are_nested():
    rows = fake_rows()
    result = make_splits.build(rows, targets=TARGETS, heldout_count=60)
    make_splits.check(result, heldout_count=60)
    held = set(result["heldout"])
    assert len(held) == 60
    assert not held & all_ids(result["big"])
    assert all_ids(result["small"]) <= all_ids(result["big"])
    assert {10, 11, 20, 21}.isdisjoint(held)  # 걸러진 행과 두 번 나온 문장은 평가용에 없다
    assert 10 not in all_ids(result["big"]) and 11 not in all_ids(result["big"])
    assert result["small"]["seconds"] >= TARGETS["small"]


def test_concat_groups_are_neighbours_within_length():
    rows = fake_rows()
    by_id = {r["id"]: r for r in rows}
    result = make_splits.build(rows, targets=TARGETS, heldout_count=60)
    assert result["big"]["concat"], "이은 표본이 하나는 있어야 합니다"
    for group in result["big"]["concat"]:
        assert group == list(range(group[0], group[0] + len(group)))
        length = sum(by_id[i]["duration"] for i in group) + 0.25 * (len(group) - 1)
        assert make_splits.CONCAT_MIN <= length <= make_splits.CONCAT_MAX
