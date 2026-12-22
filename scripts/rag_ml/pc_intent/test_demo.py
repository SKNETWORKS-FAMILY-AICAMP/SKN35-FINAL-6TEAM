"""Serving and scoring with synthetic outputs only. No credentials, GPU or customer records."""

import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[3] / "backend"), *sys.path]
):
    import blind
    import demo


def worker(run):
    return blind.Worker(
        model=run,
        revision="b" * 40,
        adapter_sha256=hashlib.sha256(run.encode()).hexdigest(),
    )


def record(rows, name, wrong):
    return {
        "worker": worker(name).model_dump(),
        "suite": blind.fingerprint(rows),
        "predictions": {
            row["group"]: None if i in wrong else row["target"]
            for i, row in enumerate(rows)
        },
    }


class BlindTests(unittest.TestCase):
    def setUp(self):
        self.rows = blind.bank()
        self.first = "v1/fixture"
        self.last = "v2/fixture"

    def test_confirmed_terms_and_shape_leakage(self):
        blind.audit(self.rows, [])
        with self.assertRaises(ValueError):
            blind.audit(
                self.rows, [{"turns": [self.rows[0]["turns"][0].replace("113", "119")]}]
            )
        with self.assertRaises(ValueError):
            blind.audit(self.rows, [{"turns": [self.rows[-1]["turns"][-1]]}])

    def test_only_turns_reach_worker_and_errors_are_kept(self):
        rows = self.rows[:2]

        def reply(data, **kwargs):
            if data.get("task") == "identity":
                return worker(self.first).model_dump_json()
            self.assertEqual(set(data), {"turns"})
            self.assertIn(data["turns"], [row["turns"] for row in rows])
            if data["turns"] == rows[-1]["turns"]:
                return "{"
            return json.dumps(
                {
                    "model": self.first,
                    "plan": {"intent": "spec"},
                    "intent": "spec",
                    "ask": None,
                    "query": "",
                }
            )

        with (
            patch.dict(os.environ, blind.local_env(self.first)),
            patch.object(demo.intent, "_worker", reply),
        ):
            snapshot = blind.measure(rows, self.first)
        self.assertEqual(blind.metrics(rows, snapshot, self.first)["valid"], 0.5)
        self.assertIsNone(snapshot["predictions"][rows[-1]["group"]])

    def test_abort_switch_and_disconnection(self):
        with (
            patch.object(
                blind, "identify", side_effect=[worker(self.first), worker(self.last)]
            ),
            patch.object(blind, "plan_output", return_value={"intent": "support"}),
            self.assertRaises(ValueError),
        ):
            blind.measure(self.rows, self.first)
        with (
            patch.object(demo.intent, "_worker", side_effect=ConnectionRefusedError),
            self.assertRaises(ValueError),
        ):
            blind.measure(self.rows, self.first)

    def test_compare_uses_paired_inputs_and_does_not_hide_regressions(self):
        rows = self.rows[:3]
        first = record(rows, self.first, {0, 1})
        last = record(rows, self.last, {2})
        report = blind.comparison(rows, first, last, self.first, self.last)
        self.assertIn("+33.3%p", report)
        self.assertIn("회귀 문항 " + rows[2]["group"], report)
        worse = blind.comparison(
            rows, record(rows, self.first, set()), last, self.first, self.last
        )
        self.assertIn("-33.3%p", worse)
        for damaged in (
            last | {"suite": "changed"},
            last | {"predictions": {}},
            last | {"worker": first["worker"]},
        ):
            with self.assertRaises(ValueError):
                blind.comparison(rows, first, damaged, self.first, self.last)
        with self.assertRaises(ValueError):
            blind.comparison(rows, first, last, "v3/fixture", "v4/fixture")

    def test_cli_creates_only_requested_comparison_and_preserves_files(self):
        with (
            TemporaryDirectory() as temp,
            patch.object(blind, "OUTPUT", Path(temp) / "var"),
            patch.object(blind, "REPORTS", Path(temp) / "docs"),
            patch.object(sys, "argv", ["blind", "--compare", self.first, self.last]),
        ):
            for name in (self.first, self.last):
                folder = blind.OUTPUT / name
                folder.mkdir(parents=True)
                (folder / "blind.json").write_text(
                    json.dumps(record(self.rows, name, {0})), encoding="utf8"
                )
            blind.main()
            report = blind.REPORTS / self.last / "v1-final.md"
            self.assertIn(self.first, report.read_text("utf8"))
            self.assertNotIn(b"\r", report.read_bytes())
            self.assertEqual(list(blind.REPORTS.rglob("*.*")), [report])
            self.assertFalse(list(blind.OUTPUT.rglob("*.md")))
            with self.assertRaises(FileExistsError):
                blind.main()


class DemoTests(unittest.TestCase):
    def test_only_unconditional_qvl_with_an_original_link_passes(self):
        source = {"title": "가상 QVL 원문", "url": "https://example.test/fixture"}
        memory = {"code": "RAM_QVL", "status": "PASS", "sources": [source]}
        validation = {"basis": "api", "status": "PASS", "checks": [memory]}
        self.assertEqual(demo.memory_evidence(validation), memory)
        for checks in (
            [memory | {"status": "CONDITIONAL"}],
            [memory, memory],
            [memory, {"code": "OTHER", "status": "PENDING"}],
            [memory | {"sources": []}],
            [memory | {"sources": [source | {"url": "https://"}]}],
            [memory | {"sources": [source | {"title": " "}]}],
            [memory | {"code": "OTHER"}],
        ):
            with self.subTest(checks=checks), self.assertRaises(demo.bench.Stopped):
                demo.memory_evidence(validation | {"checks": checks})

    def test_v5_guest_state_across_turns_and_isolated_sessions(self):
        # 가상 워커 응답을 순서대로 주입한다. 검수 정답은 워커에 전달하지 않는다.
        model = worker("v5/rehearsal")
        plans = iter(
            [
                {"intent": "build", "budget_krw": 1630000, "uses": ["문서 작업"]},
                {"intent": "what_if", "trial_budget_krw": 2190000},
                {"intent": "change", "budget_krw": 1870000},
                {"intent": "recall", "budget_krw": 2190000},
                {
                    "intent": "build",
                    "uses": ["코딩"],
                    "prefer": ["저소음"],
                    "budget_krw": 1720000,
                },
                {"intent": "change", "uses": ["코딩"]},
                {"intent": "upgrade", "items": ["그래픽카드"], "keep": ["SSD"]},
                {"intent": "change", "items": ["메모리"], "keep": ["SSD"]},
                {"intent": "build", "ask": "budget", "uses": ["사진 편집"]},
                {"intent": "build", "budget_krw": 1930000, "uses": ["사진 편집"]},
            ]
        )
        lengths = []

        def reply(data, **kwargs):
            if data.get("task") == "identity":
                return model.model_dump_json()
            if "turns" in data:
                self.assertEqual(set(data), {"turns"})
                lengths.append(len(data["turns"]))
                plan = next(plans)
                return json.dumps(
                    {
                        "model": model.model,
                        "plan": plan,
                        "query": "",
                        "intent": plan["intent"],
                        "ask": plan.get("ask"),
                    }
                )
            if "apply_recommended_build" in data["schema"]["properties"]:
                result = {
                    "apply_recommended_build": False,
                    "category": None,
                    "requirement": "",
                    "clarification": "",
                }
            else:
                result = {
                    "text": "가상 답변입니다.",
                    "intent": "chat",
                    "amount": None,
                    "citations": [],
                    "grounding": "clarification",
                }
            return json.dumps({"model": model.model, "text": json.dumps(result)})

        with (
            patch.dict(os.environ, blind.local_env(model.model)),
            patch.object(demo.intent, "_worker", reply),
            patch.object(demo.advisor, "_retrieve", return_value=("test", [])),
            demo.TestClient(
                demo.create_app(), headers={"X-Buildwise-Customer-Session": "guest"}
            ) as client,
        ):
            for turns in demo.dialogues().values():
                trace = []
                self.assertTrue(
                    demo.review_dialogue(client, model, turns, trace.append), trace
                )
                self.assertEqual(len(trace), len(turns))
        self.assertEqual(lengths, [1, 3, 5, 5, 1, 3, 1, 3, 1, 3])

    def test_offline_and_switched_worker_never_finish_a_quote(self):
        for identity in [TimeoutError(), json.dumps(worker("v2/fixture").model_dump())]:
            trace = []
            with (
                patch.object(demo.intent, "_worker", side_effect=[identity]),
                patch.object(demo.bench, "evaluate_survey") as evaluate,
            ):
                self.assertFalse(
                    demo.execute(
                        None, "v1/fixture", demo.Request(case="case"), {}, trace.append
                    )
                )
                evaluate.assert_not_called()
                self.assertEqual([e["event"] for e in trace], ["start", "error"])

    def test_guest_conversation_traces_observed_events_and_keeps_history(self):
        run = "v1/fixture"
        turns = []

        def reply(data, **kwargs):
            if data.get("task") == "identity":
                return worker(run).model_dump_json()
            if "turns" in data:
                turns.append(data["turns"])
                return json.dumps(
                    {
                        "model": run,
                        "intent": "spec",
                        "plan": {"intent": "spec", "items": ["검수용 부품"]},
                        "ask": None,
                        "query": "검수용 부품",
                    }
                )
            output = {
                "text": "가상 상담 응답",
                "intent": "chat",
                "amount": None,
                "citations": [],
                "grounding": "clarification",
            }
            if "apply_recommended_build" in data["schema"]["properties"]:
                output = {
                    "apply_recommended_build": False,
                    "category": None,
                    "requirement": "",
                    "clarification": "",
                }
            return json.dumps({"model": run, "text": json.dumps(output)})

        with (
            patch.dict(os.environ, blind.local_env(run)),
            patch.object(demo.intent, "_worker", reply),
            patch.object(demo.advisor, "_retrieve", return_value=("test", [])),
            demo.TestClient(
                demo.create_app(), headers={"X-Buildwise-Customer-Session": "guest"}
            ) as client,
        ):
            session = None
            for question in ("이 부품이 뭔가요?", "다시 설명해 주세요."):
                events = []
                self.assertTrue(
                    demo.execute(
                        client,
                        run,
                        demo.Request(question=question, session=session),
                        {},
                        events.append,
                    ),
                    events,
                )
                self.assertEqual(events[-1]["event"], "done")
                self.assertEqual(events[-1]["counts"]["plan"], 1)
                self.assertGreater(events[-1]["counts"]["search"], 0)
                self.assertGreater(events[-1]["counts"]["structured"], 0)
                for event in events:
                    if event["event"] in {"plan", "generation", "search"}:
                        self.assertGreaterEqual(event["seconds"], 0)
                    if event["event"] == "search":
                        self.assertTrue(event["query"])
                session = events[-1]["session"]
            self.assertEqual(turns[-1], [turns[0][0], "가상 상담 응답", question])

    def test_dialogue_detects_incorrect_answer_and_lost_conditions(self):
        client = Mock()
        model = worker("v4/fixture")
        turns = demo.dialogues()["예산 가정과 확정"][:2]
        guest = client.app.state.pc_sessions.read.return_value
        session = str(demo.UUID(int=1))
        sequence = iter(enumerate(turns))

        def synthetic(client, run, request, cases, send, **kwargs):
            index, turn = next(sequence)
            guest.conditions = dict(turn["state"])
            if not index:
                guest.conditions["resolution"] = "FHD"
            else:
                guest.conditions["exclude"] = ["가상 제조사"]
            send({"event": "plan", "plan": turn["plan"], "history": 2 * index})
            send(
                {
                    "event": "done",
                    "session": session,
                    "elapsed": 1,
                    "text": "예산을 300만원으로 변경했습니다."
                    if index
                    else "가상 응답",
                }
            )
            return True

        trace = []
        with patch.object(demo, "execute", synthetic):
            self.assertFalse(demo.review_dialogue(client, model, turns, trace.append))
        self.assertIn("응답 예산 불일치", trace[-1]["errors"])
        self.assertIn("기존 조건 변경 resolution", trace[-1]["errors"])
        self.assertIn("요청하지 않은 조건 exclude", trace[-1]["errors"])
