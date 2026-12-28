"""외부 요청 없이 중복 차단, 입력 계약, 오답 판정, 두 파일 대조를 확인한다."""

import csv
import tempfile
import unittest
from pathlib import Path
from random import Random
from unittest.mock import patch

import compare
from audit_exam import verify
from budget import price
from cases import DOMAINS, TYPES, record
from overlap import Index, lines
from prepare_exam import matches, messages, retrieve
from run import dumps


class ExamTests(unittest.TestCase):
    def test_overlap(self):
        ix = Index().load(
            [("prior", ["그래픽카드 예산 220만원으로 확정하고 다시 비교해주실래요?"])]
        )
        self.assertFalse(
            ix.accept(["그래픽 카드 예산 １０ 만 원으로 확정하고 다시 비교해주실래요"])
        )
        self.assertFalse(
            ix.accept(["그래픽카드 예산 200만원으로 확정하고 다시 비교해주실래요 오늘"])
        )
        self.assertTrue(ix.accept(["카드 하나 사고 부족한 금액은 얼마인지 알려줘"]))
        self.assertFalse(
            ix.accept(
                ["이전 대화", "네", "카드 하나 사고 부족한 금액은 얼마인지 알려줘"]
            )
        )

    def test_math_from_visible_fields(self):
        for d in DOMAINS:
            for k in TYPES:
                for i in range(45):
                    pair = record(Random(i), d, k, i)
                    if pair:
                        self.assertTrue(verify(*pair))
        q, g = record(Random(9), "pc", "complex", 0)
        self.assertFalse(verify(q, {**g, "amount": g["amount"] + 1}))

    def test_money(self):
        for s, v in [
            ("5만 원 남습니다.", 50000),
            ("2만 3천원 초과", -23000),
            ("정확히 맞아요", 0),
            ("1만 500원 부족", -10500),
            ("0원입니다.", 0),
        ]:
            self.assertTrue(compare.cash(s, v, "balance"), s)
        for s in [
            "5만원이 모자라요",
            "5만원 남지 않아요",
            "15만원 남습니다",
            "5만원 남아요. 7만원 넘어요",
            "",
        ]:
            self.assertFalse(compare.cash(s, 50000, "balance"), s)

    def test_outcomes(self):
        self.assertTrue(compare.decision("설치 일정은 미정입니다.", "unknown"))
        self.assertFalse(compare.decision("미정이었지만 내일 확정입니다.", "unknown"))
        self.assertTrue(compare.decision("후보가 없습니다.", "none"))
        self.assertFalse(compare.decision("충족하지 못합니다.", "fit"))
        self.assertTrue(compare.decision("넘지 않습니다.", "fit"))
        self.assertTrue(compare.decision("제한을 초과합니다.", "over"))
        self.assertFalse(compare.decision("가능합니다.", "over"))

    def test_messages(self):
        q, g = record(Random(1), "pc", "memory", 3)
        self.assertNotIn(q["facts"], str(messages(q, "plan")))
        self.assertIn(q["facts"], messages(q, "answer")[0]["content"])
        self.assertNotIn("formula", dumps(messages(q, "answer")))
        self.assertNotIn("trial_budget_krw", dumps(messages(q, "answer")))
        ok = dumps(g["plan"])
        self.assertTrue(compare.assess(q, g, {"plan": ok, "answer": ""})["conditions"])
        for s in [
            "not json",
            '{"intent":"price","intent":"what_if"}',
            "[]",
            '{"intent":"price","budget_krw":true}',
        ]:
            self.assertFalse(
                compare.assess(q, g, {"plan": s, "answer": ""})["plan_valid"]
            )

    def test_reuse_whitespace(self):
        self.assertTrue(matches("접이식 발판을 계속 쓰세요.", "접이식 발판"))
        self.assertTrue(matches("외장하드와 새 공유기", "외장 하드"))
        self.assertFalse(matches("외장 메모리", "외장 하드"))

    def test_evidence(self):
        self.assertIn(
            "interior-26", retrieve("interior", "PAX 201cm 슬라이딩 도어 천장고")
        )
        self.assertIn(
            "JINBONG:CHK-RAZER-002", retrieve("pc", "Razer Blade 16 RZ09-0581x SSD")
        )
        q, g = record(Random(1), "pc", "info", 3)
        a = compare.assess(q, g, {"plan": '{"intent":"spec"}', "answer": "MPS 입니다."})
        self.assertFalse(a["top3"])
        self.assertTrue(a["answer_rules"])
        self.assertFalse(
            compare.assess(q, g, {"plan": "{}", "answer": "MPS가 아닙니다."})[
                "answer_rules"
            ]
        )

    def test_cost(self):
        fees = price(1000, 1000000, 0.05)["mid"]["usd"]["gpt-6.2-sol"]
        self.assertEqual(fees["standard_api"], 6)
        self.assertEqual(fees["batch_api"], 3)

    def test_matched(self):
        r = compare.paired(
            [(True, True, "same"), (False, True, "other"), (False, False, "x")]
        )
        self.assertEqual(
            (r["buildwise_only"], r["other_only"], r["difference_pp"]), (0, 1, -33.33)
        )
        self.assertIsNone(r["cluster_approx95_pp"])

    def test_files(self):
        samples = []
        for i in range(2):
            q, g = record(Random(i), "pc", "budget", 1)
            q["id"] = g["id"] = str(i)
            samples.append((q, g))
        rows = [
            {
                "id": q["id"],
                "input_hash": compare.input_id(q),
                "plan": '{"intent":"price"}',
                "answer": str(g["amount"]) + "원",
            }
            for q, g in samples
        ]
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(compare, "select_cases", return_value=samples),
        ):
            root = Path(d)
            a, b, out = [root / k for k in ("a", "b", "out")]
            a.write_text("\n".join(map(dumps, rows)))
            b.write_text("\n".join(map(dumps, reversed(rows))))
            compare.compare("pilot", a, b, out)
            with (out / "paired.csv").open(encoding="utf-8-sig") as fp:
                report = list(csv.DictReader(fp))
            self.assertTrue(
                all(
                    r["difference_pp"] == "0" or float(r["difference_pp"]) == 0
                    for r in report
                )
            )
            self.assertEqual(len(list(lines(out / "blind.jsonl"))), 2)
            for bad in (
                [rows[0]],
                rows + [rows[0]],
                [rows[0], {**rows[1], "input_hash": "changed"}],
            ):
                b.write_text("\n".join(map(dumps, bad)))
                with self.assertRaises(ValueError):
                    compare.compare("pilot", a, b, root / "other")


if __name__ == "__main__":
    unittest.main()
