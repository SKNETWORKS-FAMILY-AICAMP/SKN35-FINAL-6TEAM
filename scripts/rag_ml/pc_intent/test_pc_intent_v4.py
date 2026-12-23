"""V4 synthetic data and split checks. No real customer data, model or GPU."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import prepare_v4
import run
from prepare import clean
from prepare_v2 import InputIndex
from scenarios import example
from scenarios_v4 import FAMILIES, ROUTE_PER_INTENT
from validation_v4 import development


class V4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.extra, cls.dev = prepare_v4.additions({"train": []}, [])

    def test_distribution_and_validity(self):
        dev_counts = Counter(row["task"] for row in self.dev)
        self.assertEqual(dev_counts, {"plan": 100, "route": 42})
        self.assertEqual(Counter(row["task"] for row in self.extra), {"plan": 1680, "route": 420})
        self.assertEqual(
            Counter(r["group"].split("-")[1] for r in self.extra if r["task"] == "plan"),
            {f: n for f, (n, _) in FAMILIES.items()},
        )
        index = InputIndex()
        for rows, per_route in ((self.dev, 6), (self.extra, ROUTE_PER_INTENT)):
            self.assertEqual(
                Counter(r["target"]["intent"] for r in rows if r["task"] == "route"),
                {intent: per_route for intent in run.ROUTES},
            )
            self.assertEqual(
                {r["target"]["intent"] for r in rows if r["task"] == "plan"}, run.INTENTS
            )
            self.assertEqual(
                {r["target"]["ask"] for r in rows if "ask" in r["target"]}, run.CATEGORIES["ask"]
            )
            for r in rows:
                self.assertTrue(index.insert(r, held_out=rows is self.dev), r["group"])
                self.assertTrue(run.valid(r["target"], r["task"]), r["group"])
                self.assertEqual(run.messages(r)[-1]["role"], "user")

    def test_missing_and_revised_constraints(self):
        for row in self.dev + self.extra:
            t = row["target"]
            if "ask" in t:
                absent = {
                    "usage": "uses",
                    "budget": "budget_krw",
                    "target": "items",
                    "reference": "items",
                    "scope": "scope",
                }
                self.assertNotIn(absent[t["ask"]], t)
            self.assertFalse(set(t.get("keep", [])) & set(t.get("items", [])))
            if t["intent"] == "compatibility" and row["task"] == "plan":
                self.assertEqual(len(t["items"]), 2)
            if t["intent"] == "unclear":
                self.assertEqual(t["ask"], "reference")
            for field in ("budget_krw", "gpu_krw"):
                if "trial_" + field in t:
                    self.assertEqual(t["intent"], "what_if")
                    self.assertNotEqual(t[field], t["trial_" + field])
        for rows in (self.extra, self.dev):
            self.assertTrue(any(r["target"] == {"intent": "change"} for r in rows))
            self.assertTrue(
                any(
                    "trial_gpu_krw" in r["target"] and "budget_krw" not in r["target"] for r in rows
                )
            )

    def test_cross_split_turns_and_similarity(self):
        first = next(development())
        for conflict in (
            {"turns": [first["turns"][0]]},
            {"turns": [first["turns"][0] + "요"]},
            {"turns": ["앞에 더 긴 대화가 있어요.", "네.", first["turns"][0]]},
        ):
            with self.assertRaisesRegex(ValueError, "신규 검증 중복"):
                prepare_v4.additions({"train": [conflict]}, [])
        index = InputIndex()
        for row in self.dev:
            index.insert(row, reference=True, held_out=True)
        block = self.extra[:3]
        for row in block:
            index.insert(row, reference=True, held_out=True)
        rebuilt = list(prepare_v4.new_training(index))
        blocked = {clean(t) for r in block for t in r["turns"][::2]}
        self.assertEqual(len(rebuilt), len(self.extra))
        self.assertFalse(blocked.intersection(clean(t) for r in rebuilt for t in r["turns"][::2]))

    def test_build_from_fixtures_and_verify_digests(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i in range(1, 4):
                folder = root / f"intent-v{i}"
                folder.mkdir()
                info = {
                    "dataset": folder.name,
                    "version": 1,
                    "prompts": run.PROMPTS,
                    "files": {},
                    "counts": {},
                }
                if i > 1:
                    info["parent_manifest_sha256"] = run.digest(
                        root / f"intent-v{i - 1}" / "manifest.json"
                    )
                for split in run.SPLITS:
                    source = "synthetic" if split == "train" else "authored"
                    row = example(
                        source,
                        split,
                        f"가상 자료 {split} 처음 발화의 내용 요약을 듣고 싶어요.",
                        intent="recall",
                    )
                    file = folder / f"{split}.jsonl"
                    file.write_bytes(prepare_v4.lines([row]))
                    info["files"][file.name] = run.digest(file)
                    info["counts"][split] = {source + "/recall": 1}
                (folder / "manifest.json").write_bytes(run.dumps(info).encode())
            dest = root / "intent-v4"
            with patch.object(prepare_v4, "new_training", return_value=iter(self.extra[:2])):
                prepare_v4.build(folder, dest)
            for split in ("validation.jsonl", "test.jsonl"):
                self.assertEqual((dest / split).read_bytes(), (folder / split).read_bytes())
            self.assertTrue(
                (dest / "train.jsonl")
                .read_bytes()
                .startswith((folder / "train.jsonl").read_bytes())
            )
            with self.assertRaises(FileExistsError):
                prepare_v4.build(folder, dest)
            rows = run.check(dest)

            class FakeTokenizer:
                eos_token_id = 2

                def apply_chat_template(self, turns, *, tokenize, add_generation_prompt=False):
                    return [1] if add_generation_prompt else [1, 3, 2]

            self.assertEqual(len(run.tokenize(FakeTokenizer(), rows)), 3)
            (dest / "validation_new.jsonl").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "validation_new SHA-256 mismatch"):
                run.check(dest)
