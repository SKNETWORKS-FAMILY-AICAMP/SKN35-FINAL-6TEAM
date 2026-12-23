"""PC 답변 실험의 데이터, 학습 정답 경계, 설정 선택을 GPU 없이 검사한다."""

import json
import tempfile
import unittest
from pathlib import Path

import experiment as exp


class FakeTokenizer:
    eos_token_id = 0

    def apply_chat_template(self, turns, *, tokenize, add_generation_prompt=False):
        ids = []
        for turn in turns:
            ids += [len(turn["role"]), *map(ord, turn["content"]), self.eos_token_id]
        if add_generation_prompt:
            ids.append(len("assistant"))
        return ids


class ExperimentTests(unittest.TestCase):
    def test_targets_are_only_replies(self):
        data = exp.read_data()
        for row in data["train"]:
            ids, prefix = exp.encode(FakeTokenizer(), row)
            self.assertEqual(ids[prefix:], [*map(ord, row["answer"]), 0])
        for split in ("test", "dev"):
            for row in data[split]:
                self.assertNotIn("answer", row)
                self.assertEqual(exp.prompt(row)[-1]["content"], row["question"])
                self.assertNotIn("must", str(exp.prompt(row)))

    def test_leakage_and_oversize(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            for split, rows in exp.read_data().items():
                item = rows[0]
                item["question"] = "가격 30만 원?" if split == "train" else "가격 90만 원?"
                (folder / f"{split}.jsonl").write_text(json.dumps(item), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "중복"):
                exp.read_data(folder)
        with self.assertRaises(ValueError):
            exp.encode(
                FakeTokenizer(),
                {"id": "long", "question": "추천", "answer": "답" * exp.MAX_NEW},
            )

    def test_repetition_and_budget(self):
        row = {"must": ["23만원"], "avoid": ["주문완료"]}
        phrase = "예산은 23만 원이에요."
        self.assertTrue(exp.grade(row, phrase)["passed"])
        for invalid in ("", "예산은 35만원입니다.", phrase + " 주문 완료", phrase * 2):
            self.assertFalse(exp.grade(row, invalid)["passed"])

    def test_grid_and_selection(self):
        self.assertEqual(len(set(exp.TRIALS.values())), 4)
        scores = {k: {"passed": 6, "repeated": 1} for k in exp.TRIALS}
        with self.assertRaises(ValueError):
            exp.choose(scores)
        scores["base"] = {"passed": 12, "repeated": 0}
        best = max(exp.TRIALS, key=exp.TRIALS.get)
        scores[best]["repeated"] = 0
        self.assertEqual(exp.choose(scores), best)
        scores[best]["passed"] = 5
        self.assertEqual(exp.TRIALS[exp.choose(scores)], (8, 5e-5))


if __name__ == "__main__":
    unittest.main()
