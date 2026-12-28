"""가상 자료로 검색 순위, 정답 분리, 모델 회수와 채점 경계를 검사한다."""

import hashlib
import json
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

import intent_retest
import pack_intent
import pod_intent
import prepare_intent_eval
import rag_retest
import retest_cases
import run
from prepare_v2 import InputIndex


class RetestTests(unittest.TestCase):
    def test_ranks(self):
        rows = [{"gold": k} for k in "abcd"]
        orders = [["a"], ["x", "y", "b"], ["x", "y", "d", "c"], []]
        s = rag_retest.metrics(rows, orders)
        self.assertEqual((s["top1"], s["top3"]), (1, 2))
        self.assertAlmostEqual(s["mrr10"], (1 + 1 / 3 + 1 / 4) / 4)
        with self.assertRaises(ValueError):
            rag_retest.metrics(rows, orders[:-1])
        with self.assertRaises(ValueError):
            rag_retest.metrics(rows, [["a", "a"], *orders[1:]])

    def test_intent(self):
        rows = retest_cases.generate(InputIndex())
        self.assertEqual(Counter(x["task"] for x in rows), {"route": 194, "plan": 863})
        for task, labels in (("route", run.ROUTES), ("plan", run.INTENTS)):
            counts = Counter(x["target"]["intent"] for x in rows if x["task"] == task)
            self.assertEqual(set(counts), labels)
            self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)
        for row in rows:
            self.assertEqual(
                intent_retest.prompt(row),
                intent_retest.prompt({k: v for k, v in row.items() if k != "target"}),
            )
        correct = [{"id": x["id"], "answer": run.dumps(x["target"])} for x in rows]
        for s in intent_retest.measure(rows, correct).values():
            self.assertEqual(s["exact_match"], 1)
        invalid = [{"id": x["id"], "answer": "{}"} for x in rows]
        self.assertEqual(intent_retest.measure(rows, invalid)["plan"]["accuracy"], 0)
        with self.assertRaises(ValueError):
            intent_retest.measure(rows, correct[::-1])

    def test_weight_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i, total in enumerate(pack_intent.TRAIN, 1):
                run_dir = root / f"intent-v{i}/runs/pc-v{i}"
                (run_dir / "adapter").mkdir(parents=True)
                blob = f"fake-{i}".encode()
                (run_dir / "complete.json").write_text(
                    json.dumps(
                        {
                            "step": total,
                            "total": total,
                            "adapter_sha256": hashlib.sha256(blob).hexdigest(),
                        }
                    )
                )
                (run_dir / pack_intent.FILES[1]).write_text("{}")
                (run_dir / pack_intent.FILES[2]).write_bytes(blob)
                (run_dir / "resume.pt").write_text("excluded")
            path = pack_intent.pack(root)
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(len(archive.namelist()), 12)
                self.assertFalse(any("resume" in s for s in archive.namelist()))
                files = prepare_intent_eval.from_zip(archive, 4)
                with self.assertRaises(ValueError):
                    pack_intent.validate(2, files)
                files[pack_intent.FILES[2]] = b"changed"
                with self.assertRaises(ValueError):
                    pack_intent.validate(4, files)
            with self.assertRaises(FileExistsError):
                pack_intent.pack(root)

    def test_receipt(self):
        b = {"run": "input", "model": "v5", "answers": [{"id": "q", "answer": "{}"}]}
        pod_intent.validate(b, "v5", "input", ["q"])
        for name, fingerprint, keys in (
            ("v4", "input", ["q"]),
            ("v5", "wrong", ["q"]),
            ("v5", "input", []),
        ):
            with self.assertRaises(ValueError):
                pod_intent.validate(b, name, fingerprint, keys)
