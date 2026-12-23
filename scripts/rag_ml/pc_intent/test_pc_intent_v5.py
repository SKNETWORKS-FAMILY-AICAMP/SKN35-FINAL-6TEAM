"""Offline V5 data tests using synthetic inputs only."""

import random
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

import prepare_v5
import run
from prepare_v2 import InputIndex
from scenarios import example
from scenarios_v5 import FAMILIES, ROUTE_PER_INTENT, money
from validation_v5 import development


class V5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.extra, cls.dev = prepare_v5.additions({"train": []}, [])

    def test_distribution_and_split_separation(self):
        index = InputIndex()
        for rows, plans, per_route in ((self.dev, 100, 6), (self.extra, 2000, ROUTE_PER_INTENT)):
            self.assertEqual(
                Counter(r["task"] for r in rows), {"plan": plans, "route": 7 * per_route}
            )
            self.assertEqual(
                {r["target"]["intent"] for r in rows if r["task"] == "plan"}, run.INTENTS
            )
            self.assertEqual(
                Counter(r["target"]["intent"] for r in rows if r["task"] == "route"),
                {intent: per_route for intent in run.ROUTES},
            )
            for r in rows:
                self.assertTrue(run.valid(r["target"], r["task"]), r["group"])
                self.assertTrue(index.insert(r, held_out=rows is self.dev), r["group"])
        self.assertEqual(
            Counter(r["group"].split("-")[1] for r in self.extra if r["task"] == "plan"),
            {name: size for name, (size, _) in FAMILIES.items()},
        )

    def test_held_out_questions_and_individual_turns_are_excluded(self):
        first = next(development())["turns"][0]
        for turns in ([first], [first + "요"], ["앞선 대화", "네.", first]):
            with self.assertRaisesRegex(ValueError, "신규 검증 중복"):
                prepare_v5.additions({"train": [{"turns": turns}]}, [])
        with self.assertRaisesRegex(ValueError, "신규 검증 중복"):
            prepare_v5.additions({"train": []}, [{"turns": [first]}])

    def test_decisions_depend_on_context_and_cancellations_remove_keys(self):
        decisions = defaultdict(set)
        for r in self.extra:
            if r["group"].startswith("pc5-decision-"):
                decisions[r["turns"][-1]].add(r["target"]["intent"])
        self.assertIn({"accept", "unclear"}, decisions.values())
        for rows in (self.extra, self.dev):
            self.assertTrue(any(r["target"] == {"intent": "change"} for r in rows))
            for row in rows:
                t = row["target"]
                if t["intent"] == "unclear":
                    self.assertEqual(t["ask"], "reference")
                if "ask" in t:
                    missing = {
                        "reference": "items",
                        "target": "items",
                        "usage": "uses",
                        "budget": "budget_krw",
                        "scope": "scope",
                    }
                    self.assertNotIn(missing[t["ask"]], t)
                for field in ("budget_krw", "gpu_krw"):
                    if "trial_" + field in t:
                        self.assertEqual(t["intent"], "what_if")
                        self.assertNotEqual(t[field], t["trial_" + field])
                self.assertFalse(set(t.get("keep", [])) & set(t.get("items", [])))

    def test_money_preserves_place_value(self):
        rng = random.Random(8)
        for value, forms in (
            (730000, {"73만원", "730000원", "730,000원", "칠십삼만원"}),
            (73000, {"7만3천원", "73000원", "73,000원", "칠만삼천원"}),
            (101000, {"10만1천원", "101000원", "101,000원", "십만천원"}),
        ):
            self.assertEqual({money(rng, value).replace(" ", "") for _ in range(160)}, forms)
        for value in (0, -10000, 21300):
            with self.assertRaises(ValueError):
                money(rng, value)

    def test_build_preserves_ancestry_and_rejects_corruption(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for i in range(1, 5):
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
            for split in (*run.SPLITS, *run.EXTRA_VALIDATIONS.get(folder.name, ())):
                source = "synthetic" if split == "train" else "authored"
                rows = [
                    example(
                        source, split, f"가상 {split} 기록했던 조건을 확인할게요.", intent="recall"
                    )
                ]
                if split == "validation_new":
                    rows.append(
                        {
                            "source": "authored_route",
                            "group": "sample-route",
                            "task": "route",
                            "turns": ["가상 품목을 살 수 있는 재고가 있는지 확인해 줘요."],
                            "target": {"intent": "stock"},
                        }
                    )
                file = folder / f"{split}.jsonl"
                file.write_bytes("".join(run.dumps(r) + "\n" for r in rows).encode())
                info["files"][file.name] = run.digest(file)
                info["counts"][split] = Counter(
                    r["source"] + "/" + r["target"]["intent"] for r in rows
                )
            (folder / "manifest.json").write_bytes(run.dumps(info).encode())
        dest = root / "intent-v5"
        with patch.object(prepare_v5, "new_training", return_value=self.extra[:2]):
            prepare_v5.build(folder, dest)
            prepare_v5.build(folder, dest, check_only=True)
        with self.assertRaises(FileExistsError):
            prepare_v5.build(folder, dest)
        for name in ("validation.jsonl", "validation_new.jsonl", "test.jsonl"):
            self.assertEqual((dest / name).read_bytes(), (folder / name).read_bytes())
        self.assertTrue(
            (dest / "train.jsonl").read_bytes().startswith((folder / "train.jsonl").read_bytes())
        )
        rows = run.check(dest)

        class FakeTokenizer:
            eos_token_id = 2

            def apply_chat_template(self, turns, *, tokenize, add_generation_prompt=False):
                return [1] if add_generation_prompt else [1, 3, 2]

        self.assertEqual(len(run.tokenize(FakeTokenizer(), rows)), 3)
        (dest / "validation_v5.jsonl").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "validation_v5 SHA-256 mismatch"):
            run.check(dest)
        (root / "intent-v2" / "manifest.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "v2 출처 해시"):
            prepare_v5.build(folder, dest, check_only=True)
