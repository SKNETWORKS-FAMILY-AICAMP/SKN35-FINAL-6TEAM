"""qa_sets 의 시트 읽기와 봉인 고르기 시험."""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("qa_sets", ROOT / "eval" / "qa_sets.py")
qa_sets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa_sets)


def test_merged_service_column_is_filled_down(tmp_path):
    path = tmp_path / "sheet.csv"
    rows = [
        ["", "BUILDWISE 시트", "", "", "", "", "", "", ""],
        ["-", "대상 서비스", "사용 모델", "추론 성능", "", "답변", "판정", "비고", "응답 시간(ms)"],
        [
            "1",
            "BUILDWISE",
            "-",
            "-",
            "소파 추천해 주세요",
            "AI 상담 직원\r\n15:46:41\r\n몇 명이 앉나요?",
            "",
            "",
            "",
        ],
        ["2", "", "", "", "SATA 방식 SSD 슬롯은요?", "두 번째 M.2 자리예요.", "", "", ""],
        ["3", "Gemini", "", "", "같은 질문", "다른 답", "", "", ""],
        ["4", "", "", "", "같은 질문", "다른 답 2", "", "", ""],
    ]
    with path.open("w", encoding="utf-8", newline="") as dst:
        csv.writer(dst).writerows(rows)
    answers = qa_sets.read_answers(path)
    assert [a["id"] for a in answers] == ["qa001", "qa002"]
    assert answers[0]["text"] == "몇 명이 앉나요?"
    assert answers[0]["domain"] == "interior"
    assert answers[1]["domain"] == "hardware"  # '방식' 은 가구가 아니다


def sentence(source, index, written, domain="hardware"):
    return {
        "id": f"{source}-{index}",
        "source": source,
        "index": index,
        "domain": domain,
        "written": written,
        "server": written,
        "korean": written,
    }


def test_sealed_takes_one_sentence_per_answer_and_fills_both_kinds():
    items = []
    for n in range(60):
        items.append(sentence(f"qa{n:03d}", 1, f"RTX {5000 + n} 그래픽카드를 추천해요"))
        items.append(
            sentence(f"qa{n:03d}", 2, f"조용한 구성을 원하시면 {chr(0xAC00 + n)} 말씀해 주세요")
        )
    items.append(sentence("qa900", 1, "가구 상담 문장은 빠져야 해요", domain="interior"))
    sealed = qa_sets.pick_sealed(items)
    assert len(sealed) == 40
    assert len({s["source"] for s in sealed}) == 40
    assert sum(any(c.isascii() and c.isalnum() for c in s["written"]) for s in sealed) == 28
    assert all(s["domain"] == "hardware" for s in sealed)
    assert qa_sets.pick_sealed(items) == sealed
