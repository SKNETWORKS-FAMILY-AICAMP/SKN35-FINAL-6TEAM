"""No SDK, GPU, credentials, or network needed."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

import pause_endpoint
import worker


class PauseTests(unittest.TestCase):
    def setUp(self):
        self.request = self.enterContext(patch.object(pause_endpoint, "request"))
        self.sleep = self.enterContext(patch.object(pause_endpoint.time, "sleep"))
        self.config = json.loads(
            Path(__file__).with_name("endpoint.example.json").read_bytes()
        )
        self.config["id"] = "fixture"
        self.health = {
            "jobs": {"inQueue": 0, "inProgress": 0, "completed": 0},
            "workers": {"running": 0, "initializing": 0, "unhealthy": 0},
        }
        self.workers = {
            "summary": {**self.health["workers"], "total": 1},
            "workers": [{"status": "IDLE", "isStale": False}],
        }
        self.reads = [self.config, self.health, self.workers, self.health, self.workers]

    def test_only_explicit_pause_after_two_idle_checks_changes_the_limit(self):
        self.request.side_effect = self.reads
        pause_endpoint.pause_endpoint("fixture-key", "fixture")
        self.sleep.assert_called_once_with(5)
        self.assertTrue(all(len(c.args) == 3 for c in self.request.call_args_list))
        self.request.side_effect = [
            *self.reads,
            {"id": "fixture", "workers": {"max": 0}},
        ]
        pause_endpoint.pause_endpoint("fixture-key", "fixture", pause=True)
        self.request.assert_called_with(
            "fixture-key",
            "api.runpod.io",
            "/v2/serverless/fixture",
            {"workers": {"max": 0}},
        )

    def test_no_pause_if_job_appears_or_worker_has_not_stopped(self):
        for field in ("inQueue", "inProgress"):
            busy = dict(self.health, jobs={**self.health["jobs"], field: 1})
            self.request.side_effect = [*self.reads[:3], busy]
            with self.assertRaises(ValueError):
                pause_endpoint.pause_endpoint("fixture-key", "fixture", pause=True)
        finished = dict(self.health, jobs={**self.health["jobs"], "completed": 1})
        self.request.side_effect = [*self.reads[:3], finished, self.workers]
        with self.assertRaises(ValueError):
            pause_endpoint.pause_endpoint("fixture-key", "fixture", pause=True)
        for status, stale in (
            ("RUNNING", False),
            ("INITIALIZING", False),
            ("IDLE", True),
        ):
            busy = dict(self.workers, workers=[{"status": status, "isStale": stale}])
            self.request.side_effect = [*self.reads[:4], busy]
            with self.assertRaises(ValueError):
                pause_endpoint.pause_endpoint("fixture-key", "fixture", pause=True)
        self.request.side_effect = [dict(self.config, name="other")]
        with self.assertRaises(ValueError):
            pause_endpoint.pause_endpoint("fixture-key", "fixture", pause=True)
        self.assertTrue(all(len(c.args) == 3 for c in self.request.call_args_list))


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.launch = self.enterContext(patch.object(worker.subprocess, "Popen"))
        self.launch.return_value.poll.return_value = None
        self.enterContext(patch.object(worker.socket, "create_connection"))
        self.enterContext(patch.dict(worker.processes, clear=True))
        self.client = self.enterContext(patch.object(worker, "HTTPConnection"))
        self.reply = self.client.return_value.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = b'{"text":"fixture"}'

    def test_inference_starts_only_the_requested_model_and_reuses_it(self):
        self.launch.assert_not_called()
        for target, payload, port, path in (
            ("pc", {"turns": ["가상 질문"]}, 18762, "/generate"),
            ("pc", {"task": "structured"}, 18762, "/generate"),
            (
                "interior",
                {"model": "Qwen3.5-9B", "max_tokens": 512},
                18761,
                "/v1/chat/completions",
            ),
        ):
            output = worker.handler({"input": {"target": target, "payload": payload}})
            self.assertEqual(output, {"target": target, "body": '{"text":"fixture"}'})
            self.client.assert_called_with("127.0.0.1", port, timeout=120)
            method, route, data, _ = self.client.return_value.request.call_args.args
            self.assertEqual((method, route, json.loads(data)), ("POST", path, payload))
            self.assertEqual(self.launch.call_count, 1 if target == "pc" else 2)
        self.assertEqual(
            [call.args[0] for call in self.launch.call_args_list],
            [worker.PC, worker.QWEN],
        )
        self.assertEqual(self.launch.call_args.kwargs["cwd"], "/app/llama-b13065")

    def test_invalid_input_does_not_launch_models(self):
        for target, payload in (
            ("https://example.invalid", {}),
            ("interior", {"model": "Qwen3.5-4B", "max_tokens": 512}),
            ("pc", {"task": "train"}),
            ("pc", {"turns": ["x" * 512001]}),
        ):
            self.assertIn(
                "error",
                worker.handler({"input": {"target": target, "payload": payload}}),
            )
        self.launch.assert_not_called()

    def test_failure_does_not_leak_details_or_restart_in_a_loop(self):
        job = {"input": {"target": "pc", "payload": {"turns": ["private"]}}}
        self.reply.status = 500
        self.reply.read.return_value = b"private"
        self.assertEqual(worker.handler(job), {"error": "Inference unavailable"})
        self.client.return_value.close.assert_called_once()
        self.launch.return_value.poll.return_value = 1
        self.assertEqual(worker.handler(job), {"error": "Inference unavailable"})
        self.assertEqual(self.launch.call_count, 2)

    def test_endpoint_scales_to_zero_with_a_single_gpu_limit(self):
        config = json.loads(
            Path(__file__).with_name("endpoint.example.json").read_bytes()
        )
        self.assertEqual(config["type"], "QUEUE")
        self.assertEqual(config["gpu"]["count"], 1)
        self.assertEqual(config["workers"], {"min": 0, "max": 1, "idleTimeout": 5})
        self.assertEqual(config["scaling"]["type"], "QUEUE_DELAY")
        self.assertEqual(config["timeout"], 180000)
