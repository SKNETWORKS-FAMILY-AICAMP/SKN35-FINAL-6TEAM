"""Run the serving protocol and evaluation without CUDA, DB writes or remote requests."""

import json
import os
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import serve_intent as worker
import structured
from run import dumps

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[3] / "backend"), *sys.path]
):
    import blind
    import catalog_benchmark as bench
    import evaluate_local as evaluation


class LocalServingTests(unittest.TestCase):
    def test_invalid_follow_up_reclassifies_only_the_latest_question(self):
        prompt = worker.messages(
            {
                "task": "plan",
                "turns": ["가상 제품 A 용량은?", "두 개입니다.", "가상 제품 B는?"],
            }
        )
        original = [dict(message) for message in prompt]
        runtime = MagicMock()
        valid = {"intent": "spec", "items": ["가상 제품 B"]}
        with patch.dict(sys.modules, runtime=runtime):
            for bad in ('{"intent":', '{"intent":"spec","items":["A","A"]}'):
                runtime.generate.reset_mock()
                runtime.generate.side_effect = [bad, dumps(valid)]
                self.assertEqual(
                    worker.infer_plan(None, None, prompt, selecting=False), valid
                )
                self.assertEqual(
                    [c.args[2] for c in runtime.generate.call_args_list],
                    [original, [original[0], original[-1]]],
                )
                self.assertEqual(prompt, original)
            runtime.generate.side_effect = ["{}", '{"intent":"accept"}']
            self.assertEqual(
                worker.infer_plan(None, None, prompt, selecting=False),
                {"intent": "unclear"},
            )

    def test_reclassification_keeps_validation_and_does_not_retry_generation_errors(
        self,
    ):
        prompt = worker.messages(
            {"task": "plan", "turns": ["가상 질문", "가상 답변", "다음 질문"]}
        )
        runtime = MagicMock()
        with patch.dict(sys.modules, runtime=runtime):
            for messages, outputs in (
                (prompt, ["{}", '{"intent":"spec","intent":"change"}']),
                (prompt[:2], ["{}"]),
                (prompt, [ValueError("입력 길이 초과")]),
            ):
                runtime.generate.reset_mock()
                runtime.generate.side_effect = outputs
                with self.assertRaises(ValueError):
                    worker.infer_plan(None, None, messages, selecting=False)
                self.assertEqual(runtime.generate.call_count, len(outputs))

    def test_selection_uses_the_model_at_each_step_and_keeps_the_last_message(self):
        runtime = MagicMock()
        prompt = [{"role": "user", "content": "가상 발화"}]
        with (
            patch.dict(sys.modules, runtime=runtime, torch=MagicMock()),
            patch.object(
                worker, "classify", side_effect=["delegate", "statement", "Yes"]
            ) as classify,
        ):
            actual = worker.infer_plan(None, None, prompt, selecting=True)
        self.assertEqual(actual, {"intent": "accept"})
        self.assertEqual(classify.call_count, 3)
        for item in classify.call_args_list:
            self.assertEqual(item.args[3], prompt[-1]["content"])
        runtime.generate.assert_not_called()

    def test_selection_disagreement_never_executes_a_generic_accept(self):
        runtime = MagicMock()
        runtime.generate.return_value = dumps({"intent": "accept"})
        prompt = [{"role": "user", "content": "가상 발화"}]
        for labels in (
            ["edit"],
            ["payment"],
            ["cancel"],
            ["other"],
            ["inquiry"],
            ["delegate", "question"],
            ["delegate", "statement", "No"],
        ):
            with (
                self.subTest(labels=labels),
                patch.dict(sys.modules, runtime=runtime, torch=MagicMock()),
                patch.object(worker, "classify", side_effect=labels),
            ):
                actual = worker.infer_plan(None, None, prompt, selecting=True)
                self.assertEqual(actual, {"intent": "unclear"})

    def test_selection_preserves_real_changes_and_never_runs_on_general_plans(self):
        runtime = MagicMock()
        prompt = [{"role": "user", "content": "가상 변경 발화"}]
        change = {"intent": "change", "exclude": ["가상 부품"]}
        runtime.generate.return_value = dumps(change)
        with (
            patch.dict(sys.modules, runtime=runtime, torch=MagicMock()),
            patch.object(worker, "classify", return_value="edit") as classify,
        ):
            self.assertEqual(
                worker.infer_plan(None, None, prompt, selecting=False), change
            )
            classify.assert_not_called()
            self.assertEqual(
                worker.infer_plan(None, None, prompt, selecting=True), change
            )
            classify.assert_called_once()

    def test_v5_and_custom_run_match_backend_and_blind_evaluation(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(worker, "DATA", Path(folder) / "intent-v1"),
            patch.object(worker, "check"),
        ):
            for dataset in worker.DATASETS:
                data = Path(folder) / f"intent-{dataset}"
                data.mkdir()
                (data / "manifest.json").write_text(
                    dumps({"dataset": data.name}), "utf8"
                )
                name = "try_2-9"
                self.assertEqual(
                    worker.resolve_run(dataset, name), (data, data / "runs" / name)
                )
                self.assertEqual(
                    blind.local_env(f"{dataset}/{name}")["BUILDWISE_PC_EXPECTED_RUN"],
                    f"{dataset}/{name}",
                )
            for dataset, name in (
                ("v6", "work"),
                ("v5", "../bad"),
                ("v5", ""),
                ("v5", "a" * 57),
            ):
                with self.assertRaises(ValueError):
                    worker.resolve_run(dataset, name)
                with self.assertRaises(ValueError):
                    blind.local_env(f"{dataset}/{name}")
            with (
                patch.object(blind, "DATA", worker.DATA),
                patch.object(blind, "check", return_value={"train": []}) as checked,
                patch.object(sys, "argv", ["blind", "--audit"]),
            ):
                blind.main()
                self.assertIn(
                    Path(folder) / "intent-v5",
                    [c.args[0] for c in checked.call_args_list],
                )

    def test_v5_development_excludes_train_test_and_route(self):
        sets = dict(evaluation.development_sets("v5"))
        self.assertEqual(set(sets), {"validation", "validation_new", "validation_v5"})
        groups = set()
        for rows in sets.values():
            self.assertEqual(len(rows), 100)
            for row in rows:
                self.assertEqual(row["task"], "plan")
                self.assertEqual(row["source"], "authored")
                bench.intent.Plan.model_validate(row["target"])
                self.assertNotIn(row["group"], groups)
                groups.add(row["group"])
        self.assertNotIn("validation_v5", dict(evaluation.development_sets("v4")))

    def test_resolve_only_the_selected_version(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(worker, "DATA", Path(folder) / "intent-v1"),
            patch.object(worker, "check") as check,
        ):
            root = Path(folder) / "intent-v4"
            root.mkdir()
            manifest = root / "manifest.json"
            manifest.write_text(dumps({"dataset": "intent-v4"}), "utf8")
            self.assertEqual(
                worker.resolve_run("v4", None), (root, root / "runs/pc-v4")
            )
            check.assert_called_once_with(root)
            with self.assertRaises(ValueError):
                worker.resolve_run("v4", "../other")
            manifest.write_text(dumps({"dataset": "intent-v3"}), "utf8")
            with self.assertRaises(ValueError):
                worker.resolve_run("v4", "pc-v4")

    def test_serving_separates_adapter_and_base(self):
        runtime, peft, serve = MagicMock(), MagicMock(), MagicMock()
        runtime.REV = "b" * 40
        checksum = worker.digest(Path(__file__))
        model = peft.PeftModel.from_pretrained.return_value.eval.return_value
        model.get_model_status.return_value.merged_adapters = []
        model.active_adapters = ["fixture"]
        runtime.encode_prompt.side_effect = lambda tok, prompt: range(
            1000 if len(prompt) > 2 else 32
        )
        runtime.generate.side_effect = [
            dumps({"intent": "accept"}),
            '{"decision":true}',
            '{"x":1,"x":2}',
        ]
        root = Path("intent-v4")
        with (
            patch.object(sys, "argv", ["serve", "--dataset", "v4"]),
            patch.object(sys, "path", sys.path.copy()),
            patch.dict(sys.modules, runtime=runtime, peft=peft, serve=serve),
            patch.object(
                worker, "resolve_run", return_value=(root, root / "runs/pc-v4")
            ),
            patch.object(worker, "verify", return_value=checksum) as verify,
        ):
            worker.main()
            reply = serve.serve_local.call_args.args[0]
            verify.assert_called_once_with(root / "runs/pc-v4", runtime.REV, root)
            with patch.object(
                bench.intent, "_worker", lambda data, **kw: reply(data)[0]
            ):
                identity = blind.identify("v4/pc-v4")
                self.assertEqual(identity.adapter_sha256, checksum)
                self.assertEqual(identity.revision, runtime.REV)
                with self.assertRaises(ValueError):
                    blind.identify("v1/different")
            runtime.generate.assert_not_called()
            body, info = reply({"turns": ["이전 요청", "답변", "진행해요"]})
            self.assertEqual(info["active"], ["fixture"])
            self.assertEqual(json.loads(body)["plan"], {"intent": "accept"})
            self.assertEqual(json.loads(body)["model"], "v4/pc-v4")
            prompt = runtime.generate.call_args.args[2]
            self.assertEqual([m["content"] for m in prompt[1:]], ["진행해요"])
            model.disable_adapter.assert_not_called()
            request = {
                "task": "structured",
                "instructions": "test",
                "schema": {"type": "object"},
                "input": "{}",
            }
            body, info = reply(request)
            self.assertEqual(info["active"], [])
            self.assertTrue(json.loads(json.loads(body)["text"])["decision"])
            model.disable_adapter.assert_called_once()
            with self.assertRaises(ValueError):
                reply(request)
            with self.assertRaises(ValueError):
                reply({"task": "unknown"})

    def test_v12_writes_only_chat_and_restores_v5_on_failure(self):
        runtime, peft, serve = MagicMock(), MagicMock(), MagicMock()
        runtime.REV = "a" * 40
        model = peft.PeftModel.from_pretrained.return_value.eval.return_value
        model.get_model_status.return_value.merged_adapters = []
        model.active_adapters = ["default"]
        model.set_adapter.side_effect = lambda name: setattr(
            model, "active_adapters", [name]
        )

        @contextmanager
        def disable():
            active = model.active_adapters
            model.active_adapters = []
            try:
                yield
            finally:
                model.active_adapters = active

        model.disable_adapter.side_effect = disable
        doc = {
            "chunk_key": "fixture",
            "origin": "가상 제조사",
            "title": "가상 문서",
            "text": "가상 부품은 DDR5 지원",
        }
        env = {
            "BUILDWISE_PC_REPLY_RUN": worker.REPLY_V12,
            "BUILDWISE_PC_PROVIDER": "local-qlora",
            "BUILDWISE_PC_EXPECTED_RUN": "v5/pc-v5",
        }

        def answer(_, tok, prompt, **options):
            self.assertEqual(model.active_adapters, ["reply_v12"])
            self.assertIn(doc["text"], prompt[-1]["content"])
            self.assertIn("이전 발화", str(prompt))
            self.assertEqual(options["max_new_tokens"], 128)
            return "가상 부품은 DDR5를 지원합니다."

        def select(labels):
            self.assertEqual(model.active_adapters, [])
            return labels[0]

        runtime.generate.side_effect = answer
        with (
            patch.dict(os.environ, env),
            patch.dict(
                sys.modules, runtime=runtime, peft=peft, serve=serve, torch=MagicMock()
            ),
            patch.object(worker, "verify_reply"),
            patch.object(bench.advisor, "_retrieve", return_value=("exact", [doc])),
            patch.object(structured, "TokenStream") as stream,
        ):
            stream.return_value.choose.side_effect = select
            worker.serve_model("v5", Path("pc-v5"), "b" * 64)
            reply = serve.serve_local.call_args.args[0]
            body, _ = reply({"task": "identity", "reply_run": worker.REPLY_V12})
            self.assertEqual(json.loads(body)["model"], worker.REPLY_V12)
            self.assertEqual(
                json.loads(reply({"task": "identity"})[0])["model"], "v5/pc-v5"
            )
            with patch.object(
                bench.intent, "_worker", lambda data, **kw: reply(data)[0]
            ):
                history = [{"role": "user", "text": "이전 발화"}]
                got = bench.advisor.advise("가상 부품 메모리는?", {}, history)
                self.assertEqual(got["text"], "가상 부품은 DDR5를 지원합니다.")
                self.assertEqual(got["model"], worker.REPLY_V12)
                self.assertEqual(got["sources"], [doc])
                self.assertEqual(model.active_adapters, ["default"])
                runtime.generate.side_effect = ValueError("합성 오류")
                with self.assertRaises(bench.advisor.AdvisorError):
                    bench.advisor.advise("가상 부품 메모리는?", {}, history)
                self.assertEqual(model.active_adapters, ["default"])
            with self.assertRaises(ValueError):
                reply(
                    {
                        "task": "plan",
                        "reply_run": worker.REPLY_V12,
                        "turns": ["가상 질문"],
                    }
                )
            with self.assertRaises(ValueError):
                reply(
                    {
                        "task": "structured",
                        "reply_run": worker.REPLY_V12,
                        "input": "{}",
                        "schema": {"properties": {"steps": {}}},
                        "instructions": "설계",
                    }
                )
            with patch.object(worker, "infer_plan", return_value={"intent": "spec"}):
                _, info = reply({"turns": ["가상 질문"]})
                self.assertEqual(info["active"], ["default"])

    def test_development_counts_errors_and_uses_only_questions(self):
        rows = [
            next(iter(evaluation.validation_plans())),
            next(iter(evaluation.validation_plans())),
        ]
        plan = rows[0]["target"]
        hint = bench.intent.Hint(
            intent=plan["intent"],
            ask=plan.get("ask"),
            query="",
            plan=plan,
            model="v3/test",
        )
        with patch.object(
            bench.intent,
            "predict",
            side_effect=[hint, bench.advisor.AdvisorError("test")],
        ) as predict:
            report = evaluation.evaluate_plans(rows)
            self.assertEqual(predict.call_args.args[0], rows[-1]["turns"][-1])
            self.assertEqual(report["failures"], 1)
            self.assertEqual(report["metrics"]["exact_match"], 0.5)

    def test_retrieving_does_not_count_as_citing(self):
        def advise(question, context, history):
            bench.advisor._retrieve(question, context)
            return {"sources": []}

        with (
            patch.object(
                bench.advisor,
                "_retrieve",
                return_value=("test", [{"chunk_key": "source"}]),
            ),
            patch.object(bench.advisor, "advise", advise),
        ):
            counts = evaluation.evaluate_retrieval(
                [
                    {"question": "test", "gold": ["source"]},
                    {"question": "test", "gold": []},
                ]
            )
        self.assertEqual(counts["retrieved"], 1)
        self.assertEqual(counts["cited"], 0)
        self.assertEqual(counts["no_citation"], 1)
        self.assertEqual(counts["misses"], ["test"])

    def test_changed_adapter_stops_development_before_reporting(self):
        model = blind.Worker(
            model="v5/custom", revision="b" * 40, adapter_sha256="c" * 64
        )
        other = model.model_copy(update={"adapter_sha256": "e" * 64})
        with (
            patch.object(evaluation, "evaluate_plans", return_value={}),
            patch.object(evaluation, "identify", return_value=other),
            self.assertRaisesRegex(ValueError, "워커"),
        ):
            next(evaluation.reports(model, retrieval=False))

    def test_skipped_worker_cannot_pass_local_benchmark(self):
        with (
            patch.object(sys, "argv", ["benchmark", "--live", "--mode", "local"]),
            patch.object(bench.advisor, "_start_index") as start,
            patch.object(bench, "create_app"),
            patch.object(bench, "TestClient"),
            patch.object(
                bench,
                "evaluate",
                side_effect=lambda c, n, r, *args: r.update(stage="completed"),
            ),
            patch.object(bench, "emit") as emit,
            self.assertRaises(SystemExit) as exit_result,
        ):
            start.return_value[1].result.return_value = ([], None, None)
            bench.main()
        self.assertEqual(exit_result.exception.code, 1)
        self.assertEqual(emit.call_args.kwargs["completed"], 0)
        self.assertEqual(emit.call_args.kwargs["calls"].total(), 0)
