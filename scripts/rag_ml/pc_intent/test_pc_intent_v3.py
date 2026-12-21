"""Test synthetic PC training examples without a GPU, licensed data or model inference."""

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import prepare_v3
from prepare_v2 import InputIndex
from run import CATEGORIES, PROMPTS, digest, dumps, valid
from scenarios import example
from scenarios_v2 import hangul
from scenarios_v3 import FAMILIES


class V3Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.extra = list(prepare_v3.new_plans(InputIndex()))

    def test_generation_and_currency(self):
        counts = Counter(row["group"].split("-")[1] for row in self.extra)
        self.assertEqual(counts, {name: count for name, (count, _) in FAMILIES.items()})
        self.assertEqual(len({row["group"] for row in self.extra}), len(self.extra))
        small, spelled, component_amounts = 0, 0, set()
        for row in self.extra:
            target = row["target"]
            self.assertEqual((row["source"], row["task"]), ("synthetic", "plan"))
            self.assertTrue(valid(target, "plan"), row["group"])
            self.assertIn(len(row["turns"]), (1, 3, 5))
            text = " ".join(row["turns"]).replace(" ", "").replace(",", "")
            for field in ("budget_krw", "gpu_krw", "trial_budget_krw", "trial_gpu_krw"):
                if field not in target:
                    continue
                won = target[field]
                n, remainder = divmod(won, 10000)
                self.assertEqual(remainder, 0)
                word = f"{hangul(n)}만원"
                self.assertTrue(
                    any(
                        x in text
                        for x in (f"{n}만원", f"{won}원", word, f"만원단위로알려주세요.{n}까지요")
                    ),
                    row["group"],
                )
                spelled += word in text
            if row["group"].startswith("pc3-component-"):
                component_amounts.add(target["budget_krw"])
                small += target["budget_krw"] < 300000
        self.assertGreaterEqual(small, 150)
        self.assertGreaterEqual(spelled, 200)
        self.assertGreaterEqual(len(component_amounts), 40)

    def test_state_changes_and_clarification(self):
        asks, decisions = set(), set()
        for row in self.extra:
            t = row["target"]
            self.assertFalse(set(t.get("keep", [])) & set(t.get("items", [])))
            if "ask" in t:
                asks.add(t["ask"])
                absent = {
                    "usage": "uses",
                    "scope": "scope",
                    "budget": "budget_krw",
                    "target": "items",
                    "reference": "items",
                }
                self.assertNotIn(absent[t["ask"]], t)
                if t["ask"] == "reference":
                    self.assertEqual(t["intent"], "unclear")
            trials = {k.removeprefix("trial_") for k in t if k.startswith("trial_")}
            if row["group"].startswith("pc3-decision-"):
                decisions.add(t["intent"])
                self.assertEqual(bool(trials), t["intent"] == "what_if")
                for key in trials:
                    self.assertNotEqual(t[key], t["trial_" + key])
            if row["group"].startswith("pc3-reference-"):
                self.assertFalse(trials)
                if t["intent"] == "compatibility":
                    self.assertEqual(len(t["items"]), 2)
                if t["intent"] == "price":
                    self.assertNotIn("ask", t)
                    self.assertNotIn("budget_krw", t)
        self.assertEqual(asks, CATEGORIES["ask"])
        self.assertEqual(decisions, {"what_if", "change", "recall"})

    def test_frozen_splits_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            v1, v2, v3 = (Path(temp) / name for name in ("v1", "v2", "v3"))
            v1.mkdir()
            v2.mkdir()
            # Use a sampler candidate as a held-out prompt to exercise leakage rejection.
            forbidden = self.extra[:3]
            for folder, split, row in [
                (v1, "validation", forbidden[0]),
                (v2, "validation", forbidden[1]),
                (v2, "test", forbidden[2]),
            ]:
                (folder / f"{split}.jsonl").write_bytes(
                    (
                        dumps(
                            {
                                **row,
                                "source": "authored",
                                "group": split,
                            }
                        )
                        + "\n"
                    ).encode()
                )
            original = example("synthetic", "sample", "제 조건 다시 읽어 주세요.", intent="recall")
            (v2 / "train.jsonl").write_bytes((dumps(original) + "\n").encode())
            (v1 / "manifest.json").write_text(
                dumps(
                    {
                        "files": {"validation.jsonl": digest(v1 / "validation.jsonl")},
                    }
                ),
                "utf8",
            )
            manifest = {
                "version": 1,
                "dataset": "intent-v2",
                "prompts": PROMPTS,
                "parent_manifest_sha256": digest(v1 / "manifest.json"),
                "files": {p.name: digest(p) for p in v2.glob("*.jsonl")},
                "counts": {
                    "train": {"synthetic/recall": 1},
                    "validation": {"authored/" + forbidden[1]["target"]["intent"]: 1},
                    "test": {"authored/" + forbidden[2]["target"]["intent"]: 1},
                },
            }
            (v2 / "manifest.json").write_text(dumps(manifest), "utf8")
            prepare_v3.build(v2, v1, v3)
            for split in ("validation.jsonl", "test.jsonl"):
                self.assertEqual((v2 / split).read_bytes(), (v3 / split).read_bytes())
            train = v3 / "train.jsonl"
            self.assertTrue(train.read_bytes().startswith((v2 / train.name).read_bytes()))
            turns = {
                t
                for line in train.read_text("utf8").splitlines()
                for t in json.loads(line)["turns"][::2]
            }
            self.assertFalse(turns & {t for row in forbidden for t in row["turns"][::2]})
            with self.assertRaises(FileExistsError):
                prepare_v3.build(v2, v1, v3)
            prepare_v3.build(v2, v1, v3, check_only=True)
            train.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                prepare_v3.build(v2, v1, v3, check_only=True)
            self.assertEqual(train.read_bytes(), b"changed")
