"""CPU-only regression tests. No licensed data, weights or CUDA required."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import prepare
import serve_intent
from heldout import heldout
from run import INTENTS, check, dumps, messages, rag_queries, score, tokenize, valid
from scenarios import plans


class IntentTests(unittest.TestCase):
    def test_search_projection_does_not_execute_an_action_or_apply_money(self):
        target = dict(
            intent="what_if",
            trial_gpu_krw=800000,
            budget_krw=1500000,
            uses=["배틀그라운드"],
            exclude=["가상 브랜드"],
            resolution="QHD",
            fps=144,
        )
        self.assertEqual(
            serve_intent.project(dumps(target)),
            dict(intent="what_if", ask=None, query="배틀그라운드 QHD 144fps"),
        )
        self.assertIsNone(serve_intent.project(dumps(dict(intent="accept", items=["가상 부품"]))))
        self.assertEqual(
            serve_intent.project(dumps(dict(intent="unclear", ask="reference"))),
            dict(intent="unclear", ask="reference", query=""),
        )
        for invalid in (
            '{"intent":"build","intent":"accept"}',
            "{}",
            "설명",
            '{"intent":"build","extra":1}',
        ):
            with self.assertRaises(ValueError):
                serve_intent.project(invalid)

    def test_serve_checks_base_manifest_and_weights(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(serve_intent, "DATA", Path(temp)):
            root = Path(temp)
            (root / "adapter").mkdir()
            weights = root / "adapter/adapter_model.safetensors"
            weights.write_bytes(b"fixture")
            manifest = root / "manifest.json"
            manifest.write_text("{}", encoding="utf8")
            checksum = serve_intent.digest(weights)
            config = dict(
                revision="test",
                system=serve_intent.PROMPTS,
                input_sha256=[dict(file=manifest.name, sha256=serve_intent.digest(manifest))],
            )
            (root / "run.json").write_text(dumps(config), encoding="utf8")
            (root / "complete.json").write_text(
                dumps(dict(adapter_sha256=checksum)), encoding="utf8"
            )
            self.assertEqual(serve_intent.verify(root, "test"), checksum)
            with self.assertRaises(ValueError):
                serve_intent.verify(root, "other")
            weights.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "체크섬"):
                serve_intent.verify(root, "test")
            manifest.write_text("[]", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "데이터"):
                serve_intent.verify(root, "test")

    def test_labels_and_holdouts(self):
        seen = {}
        intents = {}
        for split, row in [*plans(), *heldout()]:
            self.assertTrue(valid(row["target"], row["task"]))
            self.assertEqual(messages(row)[-1]["role"], "user")
            intents.setdefault(split, set()).add(row["target"]["intent"])
            for user in row["turns"][::2]:
                self.assertEqual(seen.setdefault(prepare.clean(user), split), split)
        for kinds in intents.values():
            self.assertEqual(kinds, INTENTS)

    def test_validation_has_priority(self):
        def source(split, n, text):
            return (
                split,
                "fictional.csv",
                {
                    "사람": "",
                    "장소": "",
                    "발화문": text,
                    "상담번호": str(n),
                    "IDX": str(n),
                    "인텐트": "제품_추천_요청",
                },
            )

        items = [
            source("Training", 1, "예산 50만 원으로 그래픽카드 추천해줘"),
            source("Training", 2, "새로운 키보드 좀 추천해주세요"),
            source("Training", 3, "마우스 추천 좀요 원하는 키보드 제 연락처로"),
            source("Validation", 2, "예산 80만원으로 그래픽카드 추천해줘"),
            source("Training", 4, "배그가 잘 돌아가는 컴퓨터 추천해줘"),
        ]
        with patch.object(prepare, "source_rows", return_value=items):
            rows = list(prepare.real_rows())
        self.assertEqual([(s, e["locator"][2]) for s, e in rows], [("validation", 2), ("train", 4)])

    def test_invalid_predictions_and_false_positive(self):
        row = {"task": "plan", "target": {"intent": "recall", "budget_krw": 1700000}}
        bad = [
            '{"intent":"recall","budget_krw":true}',
            '{"intent":"recall","intent":"recall"}',
            "[]",
            "설명",
            '{"intent":"recall","trial_budget_krw":500000}',
        ]
        result = score([row] * len(bad), bad)
        self.assertEqual(result["valid"], 0)
        out = score([row], [dumps({**row["target"], "gpu_krw": 500000})])
        self.assertEqual(out["accuracy"], 1)
        self.assertEqual(out["exact_match"], 0)
        self.assertEqual(out["fields"]["gpu_krw"], [0, 1])

    def test_search_does_not_invent_fps_or_retain_exclusions(self):
        state = {
            "intent": "change",
            "uses": ["발로란트"],
            "resolution": "QHD",
            "hz": 144,
            "exclude": ["인텔"],
            "budget_krw": 1250000,
        }
        self.assertEqual(rag_queries(state), ["발로란트 QHD"])
        self.assertFalse(rag_queries({**state, "ask": "budget"}))
        self.assertFalse(rag_queries({**state, "intent": "stock"}))
        self.assertEqual(rag_queries({**state, "fps": 90}), ["발로란트 QHD 90fps"])

    def test_training_boundary_and_bad_digest(self):
        class FakeTokenizer:
            eos_token_id = 2

            def apply_chat_template(self, turns, *, tokenize, add_generation_prompt=False):
                return [1, 4] if add_generation_prompt else [1, 4, 5, 2]

        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "sample"
            with (
                patch.object(prepare, "DATA", data),
                patch.object(prepare, "ARCHIVE", Path(__file__)),
                patch.object(prepare, "real_rows", return_value=[]),
            ):
                prepare.build()
            records = check(data)
            examples = tokenize(FakeTokenizer(), records)
            self.assertEqual(len(examples), len(records["train"]))
            self.assertEqual(examples[0], ([1, 4, 5, 2], 2))
            with patch.object(FakeTokenizer, "eos_token_id", 3), self.assertRaises(ValueError):
                tokenize(FakeTokenizer(), records)
            f = data / "test.jsonl"
            f.write_text(json.dumps({}), "utf8")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                check(data)


if __name__ == "__main__":
    unittest.main()
