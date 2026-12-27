"""확대 시험의 분리, 반대 조건 채점, 부분 결과와 SSH 분리 실행 검증."""

import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import expanded
import pod_eval
import pod_job
import test_v12


class ExpandedTests(unittest.TestCase):
    def test_fresh_questions_and_reference(self):
        rows = list(expanded.groups())
        stats = expanded.validate(rows)
        self.assertEqual(
            (stats["rows"], stats["pairs"], stats["questions"]), (12500, 6250, 432)
        )
        self.assertEqual(len(stats["topics"]), 12)
        self.assertLessEqual(
            max(stats["topics"].values()) - min(stats["topics"].values()), 4
        )
        refs = [{"id": r["id"], "answer": test_v12.reference(r)} for r in rows]
        known = {expanded.evidence_key(rows[0])}
        report = expanded.summarize(rows, refs, known)
        self.assertEqual(report["passed"], 12500)
        subset = report["outside_v12_evidence"]
        self.assertEqual(subset["passed"], subset["total"])
        self.assertEqual(
            subset["total"], sum(expanded.evidence_key(r) not in known for r in rows)
        )
        self.assertLess(subset["total"], report["passed"])
        self.assertEqual(report["pairs_passed"], 6250)
        self.assertEqual(report["expressions"]["both"], 6250)
        wrong = [
            {"id": r["id"], "answer": refs[i ^ 1]["answer"]} for i, r in enumerate(rows)
        ]
        self.assertEqual(expanded.summarize(rows, wrong)["passed"], 0)
        with self.assertRaises(ValueError):
            expanded.summarize(rows, refs[:-1])

    def test_evidence_excludes_only_context(self):
        train = {
            "id": "v12-train-0",
            "topic": "balance",
            "facts": "실습용. 예산 상한 150만 원",
        }
        exam = {
            "id": "blind-0",
            "topic": "balance",
            "facts": "공방 업무용. 사용 가능액 150만 원",
        }
        key = expanded.evidence_key
        self.assertEqual(key(train), key(exam))
        self.assertNotEqual(key(train), key(dict(exam, topic="correction")))
        self.assertNotEqual(
            key(train), key(dict(train, origin_id="original", id="v11-train-0"))
        )
        self.assertNotEqual(
            key(train), key(dict(exam, facts="공방 업무용. 사용 가능액 151만 원"))
        )

    def test_common_order_and_checks(self):
        blocks = list(pod_eval.batches())
        self.assertEqual(set(pod_eval.ORDER), set(expanded.ALL))
        self.assertEqual(len(blocks), 40)
        self.assertEqual(len({name for _, _, name in blocks}), 40)
        self.assertEqual(pod_eval.BLOCK % 4, 0)
        self.assertEqual(pod_eval.BLOCK % pod_eval.BATCH, 0)
        ids = ["a", "b"]
        block = {"run": "local", "answers": [{"id": i, "answer": "예시"} for i in ids]}
        pod_eval.validate(block, ids, "local")
        for expected, key in [(ids, "other"), (ids[::-1], "local"), (ids[:1], "local")]:
            with self.assertRaises(ValueError):
                pod_eval.validate(block, expected, key)

    def test_recovered_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "results").mkdir()
            sums = root / "SHA256SUMS"
            sums.write_text("local")
            m, start, filename = next(pod_eval.batches())
            block = {
                "run": pod_eval.sha(sums),
                "model": m,
                "start": start,
                "answers": [{"id": "test", "answer": "예시"}],
            }
            path = root / "results" / filename
            pod_eval.save(path, block)
            (root / "results.sha256").write_text(
                f"{pod_eval.sha(path)}  results/{filename}\n"
            )
            rows = [{"id": "test"}]
            answers, _ = expanded.read_blocks(root, rows)
            self.assertEqual(answers[m], block["answers"])
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "해시"):
                expanded.read_blocks(root, rows)

    def test_session_and_stop(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            chdir(folder),
            patch.dict(
                os.environ, {"RUNPOD_POD_ID": "fixture", "RUNPOD_API_KEY": "dummy"}
            ),
            patch("pod_job.time.time", return_value=100),
        ):
            with (
                patch("pod_job.Path.cwd", return_value=Path("/workspace/example")),
                patch("pod_job.subprocess.Popen") as proc,
            ):
                pod_job.launch(["true"], 200)
                self.assertTrue(proc.call_args.kwargs["start_new_session"])
                self.assertEqual(
                    proc.call_args.kwargs["stdin"], pod_job.subprocess.DEVNULL
                )
                self.assertTrue(proc.call_args.kwargs["pass_fds"])
                with self.assertRaises(ValueError):
                    pod_job.launch(["true"], 50)
            with (
                patch("pod_job.time.sleep"),
                patch("pod_job.os.sync"),
                patch("pod_job.stop") as stop,
                patch("pod_job.subprocess.run") as run,
            ):
                for code in (0, 1):
                    run.return_value.returncode = code
                    self.assertEqual(pod_job.worker(["true"], 200), code)
                    self.assertNotIn("RUNPOD_API_KEY", run.call_args.kwargs["env"])
                    self.assertEqual(
                        json.loads(Path("status.json").read_text())["state"],
                        "failed" if code else "verified",
                    )
                run.side_effect = pod_job.subprocess.TimeoutExpired("cmd", 1)
                self.assertEqual(pod_job.worker(["cmd"], 200), 124)
                self.assertEqual(stop.call_count, 3)
        with (
            patch("pod_job.HTTPSConnection") as conn,
            patch.dict(
                os.environ, {"RUNPOD_POD_ID": "demo", "RUNPOD_API_KEY": "dummy"}
            ),
        ):
            conn.return_value.getresponse.return_value.status = 204
            pod_job.stop()
            call = conn.return_value.request.call_args
            self.assertEqual(call.args, ("POST", "/v2/pods/demo/action"))
            self.assertEqual(json.loads(call.kwargs["body"]), {"action": "stop"})
