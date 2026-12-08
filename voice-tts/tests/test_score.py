"""score.py 의 글자 오류율, 잘림과 오독 후보, 부트스트랩 시험. spoken.ts 대신 단순 변환기를 쓴다."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("score", ROOT / "eval" / "score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)

READ = {
    "RTX": "알티엑스",
    "5070": "오공칠공",
    "Ti는": "티아이는",
    "1,089,000원이에요.": "백팔만구천원이에요",
}


def fake_convert(texts: dict[str, tuple[str, str]]) -> dict[str, str]:
    """어절마다 READ 표대로 바꾼다(spoken.ts 를 흉내 낸 것)."""
    return {
        key: " ".join(READ.get(token, token) for token in text.split())
        for key, (text, _domain) in texts.items()
    }


def test_normalize_keeps_hangul_latin_digits_only():
    assert score.normalize("RTX 오공칠공, Ti는 1위!") == "RTX오공칠공Ti는1위"


def test_edit_distance():
    assert score.edit_distance("가나다", "가나다") == 0
    assert score.edit_distance("가나다", "가다") == 1
    assert score.edit_distance("", "가나") == 2
    assert score.edit_distance("가나다라", "나다라마") == 2


def test_tail_missing():
    assert not score.tail_missing("백팔만구천원이에요", "백팔만구천원이에요")
    assert score.tail_missing("백팔만구천원이에요", "백팔만구천원")
    assert not score.tail_missing("가", "")


def test_score_records_cer_truncation_and_misread():
    refs = {
        "dev01.server": {
            "set": "dev",
            "written": "RTX 5070 Ti는 1,089,000원이에요.",
            "domain": "hardware",
        }
    }
    records = [
        {"label": "a", "set": "dev", "item": "dev01.server", "seed": 1, "hyp": "알티엑스 오공칠공 티아이는 백팔만구천원이에요", "seconds": 4.0, "end_ratio": 0.01},
        {"label": "b", "set": "dev", "item": "dev01.server", "seed": 1, "hyp": "알티엑스 오천칠십 티아이는 백팔만구천원", "seconds": 4.0, "end_ratio": 0.3},
    ]  # fmt: skip
    rows = {r["label"]: r for r in score.score_records(records, refs, fake_convert)}
    assert rows["a"]["edits"] == 0
    assert rows["a"]["truncation"] is False
    assert rows["a"]["misread"] == []
    assert rows["a"]["names"] == 4
    assert rows["b"]["edits"] > 0
    assert rows["b"]["tail_missing"] and rows["b"]["end_energy"] and rows["b"]["truncation"]
    assert rows["b"]["misread"] == ["5070", "1,089,000원이에요."]
    assert rows["a"]["group"] == "dev.server"


def test_bootstrap_is_deterministic_and_brackets_difference():
    a = [{"item": f"i{n}", "edits": 2, "chars": 10} for n in range(30)]
    b = [{"item": f"i{n}", "edits": 1, "chars": 10} for n in range(30)]
    first = score.bootstrap(a, b, resamples=500)
    assert first == score.bootstrap(a, b, resamples=500)
    assert first["diff"] == 0.1
    assert first["low"] <= 0.1 <= first["high"]
    assert score.bootstrap(a, [], resamples=10) is None


def test_summarize_compares_with_original_and_baseline():
    def row(label, item, edits, seed=1, group="kss"):
        return {"label": label, "group": group, "item": item, "seed": seed, "chars": 10, "edits": edits, "cer": edits / 10,
                "tail_missing": False, "end_energy": False, "truncation": False, "fast": False, "misread": [], "names": 0,
                "sim": 0.9, "synth_ms": 500, "seconds": 2.0}  # fmt: skip

    rows = [row(score.ORIGINAL, f"k{n}", 0) for n in range(5)]
    rows += [row(score.BASELINE, f"k{n}", 1) for n in range(5)]
    rows += [row("vox", f"k{n}", 2) for n in range(5)]
    rows += [
        row("vox", "dev01.server", e, seed=s, group="dev.server")
        for s, e in ((1, 0), (2, 3), (3, 1))
    ]
    summary = score.summarize(rows)
    assert summary["main"]["vox"]["kss"]["cer"] == 0.2
    assert summary["compare"]["vox"]["kss_vs_original"]["diff"] == 0.2
    assert summary["compare"]["vox"]["kss_vs_marin"]["diff"] == 0.1
    assert summary["spread"]["vox"]["dev.server"] == {
        "items": 1,
        "runs": 3,
        "mean_max_cer": 0.3,
        "any_truncation": 0,
    }
    assert "| vox |" in score.render(summary)


def test_word_readings_and_spell_latin():
    words = score.word_readings(
        [
            {"text": "80 PLUS", "spoken": "팔십 플러스"},
            {"text": "Ryzen 7", "spoken": "라이젠 세븐"},
            {"text": "Ryzen 5", "spoken": "라이젠 파이브"},
            {"text": "Core Ultra 7", "spoken": "코어 울트라세븐"},
        ]
    )
    assert words == {"plus": "플러스", "ryzen": "라이젠"}
    spelled = score.spell_latin("팔십 PLUS 골드, B 육오공, 이육오 K가, Ryzen 칠", words)
    assert spelled == "팔십 플러스 골드, 비 육오공, 이육오 케이가, 라이젠 칠"
    assert score.canon("B 육오공!", words) == "비육오공"
