"""가상 판매점과 모델로 비교·로컬 검수 명령을 검증한다. GPU와 네트워크는 쓰지 않는다."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[3]), *sys.path]):
    import blind
    from blind import Worker

    import compare_pc as compare

bench = compare.bench
RUN = "v4/pc-v4"


class CompareTests(unittest.TestCase):
    def prepare_v5(self):
        data = self.folder.parents[2] / "intent-v5"
        folder = data / "runs" / "custom"
        folder.mkdir(parents=True)
        (data / "manifest.json").write_text(json.dumps({"dataset": data.name}), "utf8")
        (folder / "complete.json").write_text("{}", "utf8")
        records = {}
        for name, rows in compare.evaluate_local.development_sets("v5"):
            records[name] = rows + [{"task": "route"}]
            metrics = {
                task: {
                    label: {"n": n, "exact_match": 0.5} for label in ("base", "adapter")
                }
                for task, n in (("route", 1), ("plan", len(rows)))
            }
            (folder / f"{name}-metrics.json").write_text(json.dumps(metrics), "utf8")
        self.enterContext(
            patch.object(compare.serve_intent, "check", return_value=records)
        )
        return folder

    def test_unfinished_or_malformed_v5_never_starts_inference(self):
        args = ["--dataset", "v5", "--run", "custom", "--local-only"]
        with self.assertRaises(SystemExit):
            compare.main([*args, "--allow-paid"])
        folder = self.prepare_v5()
        last = folder / "validation_v5-metrics.json"
        metrics = json.loads(last.read_text("utf8"))
        metrics["plan"]["adapter"]["n"] -= 1
        last.write_text(json.dumps(metrics), "utf8")
        with self.assertRaisesRegex(ValueError, "검증"):
            compare.main(args)
        last.unlink()
        with self.assertRaisesRegex(ValueError, "validation_v5"):
            compare.main(args)
        self.api.assert_not_called()
        self.shop.assert_not_called()
        self.launch.assert_not_called()

    def test_local_review_is_isolated_and_reports_failed_stages(self):
        folder = self.prepare_v5()
        worker = Worker(
            model="v5/custom",
            revision="b" * 40,
            adapter_sha256=compare.serve_intent.digest(Path(__file__)),
        )
        self.verify.return_value = worker.adapter_sha256
        self.listen.side_effect = [False, True, True]
        reports = [
            {
                "split": k,
                "failures": 0,
                "metrics": {"n": len(rows), "accuracy": 0.7, "exact_match": 0.55},
            }
            for k, rows in compare.evaluate_local.development_sets("v5")
        ]
        rag = {
            "retrieved": 1,
            "answerable": 1,
            "cited": 1,
            "insufficient": 1,
            "no_citation": 1,
            "failures": 0,
            "misses": [],
        }
        reports.append({"failures": 0, "retrieval": rag})
        cases = dict.fromkeys(bench.DEFAULT_CASES)

        def execute(client, run, request, cases, send, **kw):
            self.assertEqual(kw["expected_worker"], worker)
            self.assertEqual(os.environ["OPENAI_API_KEY"], "")
            self.assertEqual(os.environ["BUILDWISE_PC_EXPECTED_RUN"], run)
            self.assertIsNone(bench.advisor.provider_key())
            send({"event": "done"})
            return True

        with (
            patch.object(compare, "identify", return_value=worker),
            patch.object(compare.evaluate_local, "reports", return_value=reports),
            patch.object(compare.demo, "scenarios", return_value=cases),
            patch.object(compare.demo, "execute", side_effect=execute) as quotes,
            patch.object(compare.demo, "review_dialogue", return_value=True) as chat,
        ):
            args = ["--dataset", "v5", "--run", "custom", "--local-only"]
            self.assertEqual(compare.main(args), 0)
            cmd = self.launch.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--dataset") + 1], "v5")
            self.assertEqual(cmd[-1], "custom")
            self.assertEqual(quotes.call_count, len(cases))
            self.assertEqual(chat.call_count, len(compare.demo.dialogues()))
            rag["misses"].append("fixture")
            self.assertEqual(compare.main(args), 1)
        self.api.assert_not_called()
        self.assertEqual(os.environ["OPENAI_API_KEY"], "fixture")
        outputs = sorted((folder.parents[2] / "demo" / worker.model).iterdir())
        self.assertEqual(len(outputs), 2)
        for output, success in zip(outputs, (True, False), strict=True):
            events = (output / "events.jsonl").read_text("utf8").splitlines()
            self.assertEqual(json.loads(events[-1])["checks_passed"], success)
            report = self.reports / worker.model / f"review-{output.name}.md"
            self.assertIn("견적 통과 6/6", report.read_text("utf8"))
            self.assertFalse((output / "report.md").exists())
        self.assertFalse(list(self.reports.rglob("*.jsonl")))

    def setUp(self):
        enter = self.enterContext
        enter(redirect_stdout(io.StringIO()))
        enter(redirect_stderr(io.StringIO()))
        root = Path(enter(tempfile.TemporaryDirectory()))
        self.reports = root / "docs"
        enter(patch.object(blind, "REPORTS", self.reports))
        self.folder = root / "intent-v4/runs/pc-v4"
        self.folder.mkdir(parents=True)
        for name in (
            "complete.json",
            "validation-metrics.json",
            "validation_new-metrics.json",
        ):
            (self.folder / name).write_text("{}", encoding="utf8")
        enter(patch.object(compare.serve_intent, "DATA", root / "intent-v1"))
        enter(
            patch.dict(
                os.environ,
                OPENAI_API_KEY="fixture",
                BUILDWISE_PC_PROVIDER="local-qlora",
            )
        )
        self.shop = enter(patch.object(bench.parts_db, "load_catalog"))
        self.shop.return_value.parts = ["fixture"]
        self.listen = enter(patch.object(compare, "listening", return_value=True))
        self.launch = enter(patch.object(compare.subprocess, "Popen"))
        self.launch.return_value.poll.return_value = None
        worker = SimpleNamespace(model=RUN, revision="test", adapter_sha256="fixture")
        enter(patch.object(compare, "identify", return_value=worker))
        self.verify = enter(
            patch.object(compare.serve_intent, "verify", return_value="fixture")
        )
        index = enter(patch.object(bench.advisor, "_start_index"))
        index.return_value[1].result.return_value = ([], None, None)
        enter(patch.object(bench, "create_app"))
        enter(patch.object(bench, "TestClient"))
        self.api = enter(
            patch.object(
                bench.advisor, "_request_openai", return_value={"model": "fixture-gpt"}
            )
        )
        enter(patch.object(bench.intent, "generate", return_value=worker))
        enter(
            patch.object(
                bench.intent,
                "predict",
                return_value=SimpleNamespace(model=RUN, plan=True),
            )
        )
        self.inputs = []
        enter(patch.object(bench, "evaluate_survey", self.survey))

    def survey(self, client, result, survey, **kwargs):
        self.inputs.append((survey, kwargs["delegation"]))
        result["stage"] = "plan"
        if bench.intent.enabled():
            self.assertEqual(os.environ["BUILDWISE_PC_EXPECTED_RUN"], RUN)
            bench.intent.predict("가상 질문", [])
        key = bench.advisor.provider_key()
        if key is None:
            self.assertEqual(os.environ["OPENAI_API_KEY"], "")
        try:
            bench.advisor.request_model(key, {"text": {"format": {"name": "test"}}})
        except bench.advisor.AdvisorError as exc:
            raise bench.Stopped(str(exc)) from exc
        result.update(
            stage="completed",
            budget=survey["budget"],
            amount=100,
            status="PASS",
            action="apply_recommended_build",
        )

    def results(self):
        (output,) = (self.folder / "comparisons").iterdir()
        rows = (output / "events.jsonl").read_text("utf8").splitlines()
        report = self.reports / RUN / f"comparison-{output.name}.md"
        self.assertFalse((output / "report.md").exists())
        self.assertFalse(list(self.reports.rglob("*.jsonl")))
        return report.read_text("utf8"), [json.loads(row) for row in rows]

    def test_same_six_cases_and_worker_cleanup(self):
        self.listen.side_effect = [False, True]
        self.assertEqual(compare.main(["--allow-paid"]), 0)
        self.assertEqual(len(self.inputs), 18)
        self.assertEqual(self.inputs[:6], self.inputs[6:12])
        self.assertEqual(self.inputs[:6], self.inputs[12:])
        self.assertEqual(self.api.call_count, 12)
        self.assertEqual(self.launch.call_args.kwargs["env"]["OPENAI_API_KEY"], "")
        self.launch.return_value.terminate.assert_called_once()
        self.assertEqual(os.environ["BUILDWISE_PC_PROVIDER"], "local-qlora")
        text, rows = self.results()
        self.assertIn("6/6 (100%)", text)
        self.assertIn("12/210", text)
        self.assertIn("fixture-gpt", text)
        summaries = {r["mode"]: r for r in rows if "completed" in r}
        self.assertEqual(
            summaries["local"]["local_calls"], {"plan": 6, "structured": 6}
        )
        self.assertEqual(summaries["local"]["calls"], {})
        self.assertEqual(summaries["openai"]["local_calls"], {})
        self.assertEqual(summaries["hybrid"]["local_calls"], {"plan": 6})

    def test_paid_limit_is_shared_and_existing_worker_is_left_running(self):
        self.assertEqual(compare.main(["--allow-paid", "--call-limit", "7"]), 1)
        self.assertEqual(self.api.call_count, 7)
        self.launch.assert_not_called()
        text, _ = self.results()
        self.assertIn("상한 도달", text)
        self.assertIn("세 방식 모두 완료한 1건", text)
        self.assertEqual(text.count("미실행"), 5)

    def test_local_failure_kept_and_paid_modes_still_run(self):
        with patch.object(
            bench.intent,
            "generate",
            side_effect=bench.advisor.AdvisorError("가상 오류"),
        ):
            self.assertEqual(compare.main(["--allow-paid", "--case", "office"]), 1)
        self.assertEqual(self.api.call_count, 2)
        text, _ = self.results()
        self.assertIn("가상 오류", text)
        self.assertIn("세 방식 모두 완료한 0건", text)
        self.assertIn("0/1 (0%)", text)

    def test_api_error_stops_remaining_paid_calls(self):
        self.api.side_effect = bench.advisor.AdvisorError("API 오류")
        self.assertEqual(compare.main(["--allow-paid"]), 1)
        self.api.assert_called_once()
        self.assertIn("추가 호출 중단", self.results()[0])

    def test_no_paid_requests_on_preflight_failure(self):
        for args in ([], ["--allow-paid", "--call-limit", "211"]):
            with self.assertRaises(SystemExit):
                compare.main(args)
        with (
            patch.dict(os.environ, OPENAI_API_KEY=""),
            self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"),
        ):
            compare.main(["--allow-paid"])
        (self.folder / "validation_new-metrics.json").unlink()
        with self.assertRaisesRegex(ValueError, "검증"):
            compare.main(["--allow-paid"])
        self.shop.assert_not_called()
        self.launch.assert_not_called()
        self.api.assert_not_called()

    def test_wrong_adapter_stops_and_closes_owned_server(self):
        self.listen.side_effect = [False, True]
        self.verify.return_value = "another"
        with self.assertRaisesRegex(ValueError, "어댑터"):
            compare.main(["--allow-paid"])
        self.api.assert_not_called()
        self.launch.return_value.terminate.assert_called_once()
