"""CPU-only tests with temporary files and a simulated trainer, no model or real data."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import run

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[3]), *sys.path]):
    import train_pc


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.v1 = self.folder / "intent-v1"
        self.v2 = self.folder / "intent-v2"
        for data in (self.v1, self.v2):
            data.mkdir()
        (self.v1 / "manifest.json").write_text("{}", encoding="utf8")
        (self.v2 / "manifest.json").write_text('{"dataset":"intent-v2"}', encoding="utf8")
        self.enterContext(patch.object(run, "DATA", self.v1))
        self.enterContext(patch.object(run, "BUNDLED", True))
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(patch.object(train_pc, "PYTHON", Path(sys.executable)))

    def test_routing_and_exit_code(self):
        with patch.object(train_pc.subprocess, "run") as launch:
            launch.return_value.returncode = 7
            for args, version, mode in [
                (["check"], "v1", "check"),
                (["v1", "check"], "v1", "check"),
                (["V2"], "v2", "train"),
                (["v2", "resume"], "v2", "resume"),
                (["v2", "validation"], "v2", "validation"),
            ]:
                self.assertEqual(train_pc.main(args), 7)
                cmd = launch.call_args.args[0]
                self.assertEqual(
                    cmd[5:], [str(train_pc.RUNNER), mode, "--dataset", version, "--progress"]
                )
            with self.assertRaises(SystemExit):
                train_pc.main(["v3"])

    def test_check_only_and_existing_files(self):
        original = self.v1 / "runs/pc-v1"
        original.mkdir(parents=True)
        for name in ("complete.json", "validation-metrics.json"):
            (original / name).write_bytes(b"preserve")
        with patch.object(run, "check") as check:
            run.main(["check", "--dataset", "v2"])
            check.assert_called_once_with(self.v2)
            self.assertFalse((self.v2 / "runs").exists())
            for args in (["train"], ["resume"], ["train", "--dataset", "v2", "--run", "../pc-v1"]):
                with self.assertRaises(SystemExit):
                    run.main(args)
            run.main(["validation"])
        self.assertEqual((original / "validation-metrics.json").read_bytes(), b"preserve")
        self.assertEqual((original / "complete.json").read_bytes(), b"preserve")

    def test_wrong_manifest_is_rejected_before_training(self):
        (self.v2 / "manifest.json").write_text("{}", encoding="utf8")
        with self.assertRaises(SystemExit):
            run.main(["train", "--dataset", "v2"])
        self.assertFalse((self.v2 / "runs").exists())

    def test_simulated_training_validates_raw_predictions_only(self):
        # Deliberately return wrong and malformed outputs. They must stay wrong.
        rows = {
            "validation": [
                {
                    "group": "sample-a",
                    "task": "route",
                    "turns": ["부품 가격이요"],
                    "target": {"intent": "price"},
                },
                {
                    "group": "sample-b",
                    "task": "plan",
                    "turns": ["예산 확인"],
                    "target": {"intent": "recall"},
                },
            ]
        }
        raw = [
            '{"intent":"price"}',
            "invalid json",
            '{"intent":"recall"}',
            '{"intent":"recall","uses":["게임"]}',
        ]
        generate = Mock(side_effect=raw)
        runtime = SimpleNamespace(
            BASE=self.folder,
            torch=Mock(),
            load_tokenizer=Mock(),
            load_model=Mock(),
            generate=generate,
        )
        (self.folder / "tokenizer.json").touch()
        (self.folder / "model.safetensors").touch()

        def write_json(path, data):
            path.write_text(json.dumps(data), encoding="utf8")

        def simulate(out, tok, samples, files, **kwargs):
            self.assertEqual(out, self.v2 / "runs/pc-v2")
            self.assertEqual(files[0]["sha256"], run.digest(self.v2 / "manifest.json"))
            kwargs["on_progress"]({"step": 3, "total": 7, "loss": 0.125, "eta_seconds": 73})
            write_json(out / "run.json", {"system": kwargs["system"], "input_sha256": files})
            adapter = out / "adapter/adapter_model.safetensors"
            adapter.parent.mkdir()
            adapter.touch()
            write_json(out / "complete.json", {"adapter_sha256": run.digest(adapter)})

        trainer = SimpleNamespace(SEED=1, fit=simulate, write_json=write_json)
        peft = Mock()
        peft.PeftModel.from_pretrained.return_value.eval.return_value.disable_adapter.return_value = nullcontext()
        with (
            patch.dict(sys.modules, {"runtime": runtime, "train": trainer, "peft": peft}),
            patch.object(run, "check", return_value=rows) as check,
            patch.object(run, "tokenize", return_value=[]),
        ):
            run.main(["train", "--dataset", "v2", "--progress"])
        check.assert_called_once_with(self.v2)
        out = self.v2 / "runs/pc-v2"
        self.assertFalse((self.v1 / "runs").exists())
        self.assertFalse(any(out.glob("test-*")))
        self.assertEqual(generate.call_count, len(raw))
        for call in generate.call_args_list:
            self.assertEqual(call.args[2][-1]["role"], "user")
        metrics = json.loads((out / "validation-metrics.json").read_text("utf8"))
        for i, task in enumerate(run.PROMPTS):
            saved = json.loads((out / f"validation-{task}-predictions.json").read_text("utf8"))
            self.assertEqual(saved[0]["base"], raw[2 * i])
            self.assertEqual(saved[0]["adapter"], raw[2 * i + 1])
            self.assertEqual(metrics[task]["adapter"]["exact_match"], 0)
            self.assertEqual(metrics[task]["base"]["exact_match"], 1)
        self.assertIn("42.86% | 3/7", self.stdout.getvalue())
        self.assertIn("validation plan adapter", self.stdout.getvalue())
        self.assertIn("검증 완료", self.stdout.getvalue())
