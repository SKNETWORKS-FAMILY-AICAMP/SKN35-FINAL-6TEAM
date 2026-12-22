"""V2 checks use only fictional examples, without GPU access or model inference."""

import tempfile
import unittest
from pathlib import Path

from prepare_v2 import InputIndex, build, new_plans
from run import CATEGORIES, INTENTS, valid
from scenarios import GAMES, PARTS, WORK
from scenarios_v2 import hangul


class V2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.added, cls.dev = new_plans({"train": [], "validation": [], "test": []})

    def test_sizes_and_question_coverage(self):
        self.assertEqual(len(self.added), 1350)
        self.assertEqual(len(self.dev), 100)
        self.assertEqual({r["target"]["intent"] for r in self.dev}, INTENTS)
        groups = set()
        for rows, source in [(self.added, "synthetic"), (self.dev, "authored")]:
            self.assertEqual(
                {r["target"]["ask"] for r in rows if "ask" in r["target"]},
                CATEGORIES["ask"],
            )
            for row in rows:
                self.assertNotIn(row["group"], groups)
                groups.add(row["group"])
                self.assertEqual(row["source"], source)
                self.assertEqual(len(row["turns"]) % 2, 1)
                self.assertTrue(valid(row["target"], "plan"), row["group"])

    def test_states_and_missing_workloads(self):
        bare = [r["target"] for r in self.added if r["group"].startswith("pc2-no-use-")]
        self.assertEqual(len(bare), 300)
        self.assertFalse(any("uses" in t for t in bare))
        self.assertEqual(
            {t["intent"] for t in bare},
            {"accept", "unclear", "change", "what_if", "recall"},
        )
        for row in self.added + self.dev:
            t = row["target"]
            self.assertTrue(set(t.get("uses", [])).isdisjoint(PARTS))
            self.assertTrue(set(t.get("keep", [])).isdisjoint(t.get("items", [])))
            if t["intent"] == "unclear":
                self.assertEqual(t["ask"], "reference")
                self.assertNotIn("items", t)
            if t.get("ask") == "usage":
                self.assertNotIn("uses", t)
            if t.get("ask") == "scope":
                self.assertNotIn("scope", t)
            if t.get("ask") == "budget":
                self.assertNotIn("budget_krw", t)
            if t.get("ask") == "target":
                self.assertEqual(t["intent"], "recommend")
                self.assertNotIn("items", t)
            for field in ("budget_krw", "gpu_krw"):
                if "trial_" + field in t:
                    self.assertIn(field, t)
                    self.assertNotEqual(t[field], t["trial_" + field])
            text = " ".join(row["turns"][::2])
            for use in t.get("uses", []):
                aliases = [short for short, long in GAMES if long == use]
                if use in WORK:
                    aliases.append(use)
                self.assertTrue(any(alias in text for alias in aliases), row["group"])
        for intent in {t["intent"] for t in bare}:
            self.assertTrue(
                any(
                    r["target"]["intent"] == intent and "uses" in r["target"]
                    for r in self.added
                )
            )

    def test_currency_and_overlap(self):
        for n, word in [
            (10, "십"),
            (96, "구십육"),
            (101, "백일"),
            (150, "백오십"),
            (210, "이백십"),
        ]:
            self.assertEqual(hangul(n), word)
        index = InputIndex()
        original = {
            "turns": [
                "본체 구입비 백오십만 원입니다.",
                "확인할게요.",
                "예산을 그대로 유지해요.",
            ]
        }
        self.assertTrue(index.insert(original, held_out=True))
        self.assertFalse(
            index.insert(
                {
                    "turns": [
                        "본체 구입비 170만원입니다",
                        "질문",
                        "예산을 그대로 유지해요!",
                    ]
                }
            )
        )
        self.assertFalse(
            index.insert(
                {"turns": ["본체 구입비 190만 원입니다. 예산을 그대로 유지해요."]}
            )
        )
        self.assertFalse(
            index.insert(
                {
                    "turns": [
                        "새 조립 견적 의뢰입니다.",
                        "얼마죠?",
                        "예산을 그대로 유지해요",
                    ]
                }
            )
        )
        self.assertFalse(
            index.insert(
                {"turns": ["본체 구입비 190만 원입니다. 예산을 그대로 유지해요 네."]}
            )
        )

    def test_never_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)
            with self.assertRaises(FileExistsError):
                build(source=target, folder=target)
            self.assertFalse(list(target.iterdir()))


if __name__ == "__main__":
    unittest.main()
