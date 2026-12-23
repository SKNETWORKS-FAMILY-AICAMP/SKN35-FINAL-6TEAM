"""학습 마스킹과 설정 선택, 평가 무결성을 GPU 없이 검사한다."""

import tempfile
import unittest
from pathlib import Path

import run_v7 as runner


class TrainingTests(unittest.TestCase):
    def test_label_alignment_in_mixed_length_batch(self):
        examples = [([1, 2, 3, 4, 8, 0], 4), ([5, 6, 7, 9, 0], 2), ([11, 12, 13, 14, 15, 16, 0], 5)]
        tokens, masks, labels = runner.collate(examples, 0)
        for i, (seq, prefix) in enumerate(examples):
            unmasked = [value for value, flag in zip(tokens[i], masks[i], strict=True) if flag]
            self.assertEqual(unmasked, seq[:-1])
            self.assertEqual([t for t in labels[i] if t != -100], seq[prefix:])
            self.assertEqual(tokens[i][-len(seq[prefix:]) :], seq[prefix - 1 : -1])
            self.assertEqual(labels[i][-1], 0)

    def test_only_dev_pairs_select(self):
        data = {
            k: {"counts": {"pass": 90, "fail": 30}, "pairs_passed": 35, "pairs_total": 60}
            for k in runner.TRIALS
        }
        self.assertEqual(runner.choose(data), "v7-a")
        data["v7-b"]["counts"] = {"pass": 92, "fail": 28}
        self.assertEqual(runner.choose(data), "v7-b")
        data["v7-d"]["pairs_passed"] = 36
        self.assertEqual(runner.choose(data), "v7-d")
        data["v7-e"]["pairs_total"] = 59
        with self.assertRaises(ValueError):
            runner.choose(data)
        del data["v7-e"]
        with self.assertRaises(ValueError):
            runner.choose(data)

    def test_no_overwrite_or_implicit_reselection(self):
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / "selection.json"
            runner.frozen(file, {"selected": "v7-a"}, False)
            with self.assertRaises(ValueError):
                runner.frozen(file, {"selected": "v7-b"}, False)
            with self.assertRaises(FileExistsError):
                runner.write(file, {})
            runner.frozen(file, {"selected": "v7-a"}, True)

    def test_same_prompts_without_labels(self):
        data = runner.inputs()
        self.assertEqual(len(data["regression"]), 10)
        for split in ("test", "regression", "dev"):
            for row in data[split]:
                self.assertEqual(
                    runner.pc.prompt(row), runner.pc.prompt(runner.evaluate.blind(row))
                )
        with self.assertRaises(ValueError):
            runner.result_for("test", data["test"], [])
