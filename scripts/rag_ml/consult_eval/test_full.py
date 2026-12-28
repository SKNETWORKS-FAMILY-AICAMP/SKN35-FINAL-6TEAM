"""외부 호출 없이 본시험의 입력 보호와 응답 회수, 중복 방지를 검사한다."""

import base64
import gzip
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import full_batch
import full_inputs
import full_results
from full_gpu import execute
from full_inputs import encode, prompts
from full_results import blocks_received, check, collect
from full_score import safe


class FullTests(unittest.TestCase):
    def setUp(self):
        self.q = {
            "id": "pc-1",
            "input_hash": "h",
            "plan": ["의도"],
            "answer": ["가상 상담"],
        }
        self.rows = execute([self.q], lambda group, stage: [("응답", 1, 3)])
        self.plan = [[("pc-1", "h")]]

    def test_both_stages_only(self):
        jobs = list(prompts(self.q | {"gold": "정답"}))
        self.assertEqual([r["custom_id"] for r in jobs], ["pc-1-plan", "pc-1-answer"])
        self.assertNotIn("정답", str(jobs))
        self.assertFalse(any(r["body"]["store"] for r in jobs))
        with self.assertRaises(ValueError):
            execute([self.q], lambda group, stage: [])

    def test_protect_input(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(full_inputs, "FULL", Path(d)),
        ):
            f = Path(d) / "input"
            f.write_bytes(b"abc")
            (Path(d) / "inputs.json").write_bytes(
                encode({"sha": {"input": full_inputs.sha(f)}})
            )
            self.assertEqual(full_inputs.verified("input"), f)
            f.write_bytes(b"abcd")
            with self.assertRaises(ValueError):
                full_inputs.verified("input")

    def test_resume(self):
        stream = io.BytesIO(encode(self.rows) + b"[{")
        self.assertEqual(blocks_received(stream, self.plan), 1)
        self.assertEqual(stream.getvalue(), encode(self.rows))
        for invalid in [
            [],
            self.rows * 2,
            [self.rows[0] | {"input_hash": "other"}],
            [self.rows[0] | {"plan_seconds": 0}],
        ]:
            with self.assertRaises(ValueError):
                check(invalid, self.plan[0])

    def test_bad_transfer_not_committed(self):
        stream = io.BytesIO()
        blob = gzip.compress(encode(self.rows[0]))
        raw = base64.b64encode(blob).decode()
        for received in ["", "wrong " + raw]:
            with (
                patch("full_results.remote", return_value=received),
                self.assertRaises(ValueError),
            ):
                collect(stream, self.plan, 0, 1)
            self.assertEqual(stream.getvalue(), b"")
        received = hashlib.sha256(blob).hexdigest() + " " + raw
        with patch("full_results.remote", return_value=received):
            self.assertEqual(collect(stream, self.plan, 0, 1), 1)
        self.assertEqual(json.loads(stream.getvalue()), self.rows)

    def test_watch_resumes_at_last_saved_block(self):
        starts = []

        def interrupted(file, plan, start, end):
            starts.append(start)
            file.write(encode(self.rows))
            file.flush()
            if len(starts) == 1:
                raise RuntimeError("전송 중단")
            return end

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(full_results, "FULL", Path(d)),
            patch.object(full_results, "RECEIPT", Path(d) / "received"),
            patch.object(full_results, "expected", return_value=self.plan * 2),
            patch.object(
                full_results.ctl, "current", return_value={"status": "RUNNING"}
            ),
            patch.object(full_results.ctl, "stop") as stop,
            patch.object(
                full_results,
                "remote",
                return_value=json.dumps({"exit": "0", "job": {"blocks": 2}}),
            ),
            patch.object(full_results, "collect", side_effect=interrupted),
            patch.object(full_results.time, "sleep"),
            patch("builtins.print"),
        ):
            full_results.watch()
            self.assertEqual(starts, [0, 1])
            stop.assert_called_once()

    def test_pending_no_second_submission(self):
        for item in [{"pending": True}, {"id": "sent"}]:
            with (
                patch.object(full_batch, "verified"),
                patch.object(full_batch, "call") as call,
            ):
                with self.assertRaises(ValueError):
                    full_batch.submit(None, {"0": item}, 0)
                call.assert_not_called()

    def test_csv(self):
        self.assertEqual(safe("  =SUM(A2:A3)"), "'  =SUM(A2:A3)")
        self.assertEqual(safe("답변"), "답변")
        self.assertEqual(safe(False), False)
