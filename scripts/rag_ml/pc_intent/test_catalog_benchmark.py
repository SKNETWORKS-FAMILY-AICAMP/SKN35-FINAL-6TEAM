"""가상 응답으로 평가기가 조건부 추천·견적을 성공으로 집계하지 않는지 확인한다."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[3] / "backend"), *sys.path]
):
    import catalog_benchmark as bench


def validation(status="PASS", check="PASS"):
    return {
        "basis": "api",
        "status": status,
        "checks": [{"code": "fixture", "status": check}],
        "workflow_status": "completed",
        "workflow_reason": None,
    }


class BenchmarkTests(unittest.TestCase):
    def test_live_command_fails_for_unfinished_cases(self):
        def incomplete(client, name, result, note, manual):
            result["stage"] = "ram"
            raise bench.Stopped("검증을 끝내지 못한 테스트 응답")

        with (
            patch.object(sys, "argv", ["benchmark", "--live"]),
            patch.dict(bench.os.environ),
            patch.object(bench.designer, "enabled", return_value=True),
            patch.object(bench.advisor, "_start_index") as start,
            patch.object(bench, "create_app"),
            patch.object(bench, "TestClient"),
            patch.object(bench, "evaluate", side_effect=incomplete),
            patch.object(bench, "emit") as emit,
            self.assertRaises(SystemExit) as exit_result,
        ):
            start.return_value[1].result.return_value = ([], None, None)
            bench.main()
        self.assertEqual(exit_result.exception.code, 1)
        self.assertEqual(emit.call_args.kwargs["completed"], 0)
        self.assertEqual(emit.call_args.kwargs["requested"], len(bench.DEFAULT_CASES))

    def test_mid_selection_allows_only_unfinished_dependencies(self):
        bench.require_pass(validation(check="PENDING"), partial=True)
        for status in ("CONDITIONAL", "FAIL", "UNKNOWN"):
            for value in (validation(status=status), validation(check=status)):
                with self.subTest(value=value), self.assertRaises(bench.Stopped):
                    bench.require_pass(value, partial=True)

    def test_completed_requires_every_check_and_the_workflow_to_pass(self):
        line = {"role": "test", "id": 1, "key": "fixture", "price": 10}
        item = {
            "category": "test",
            "part_id": 1,
            "source_key": "fixture",
            "unit_price": 10,
            "quantity": 1,
        }
        quote = {
            "status": "DRAFT",
            "currency": "KRW",
            "total_amount": 10,
            "items": [item],
        }

        def run(value, result):
            with patch.object(
                bench, "post", return_value=dict(quote, validation=value)
            ):
                bench.check_quote(None, "/test", {"budget": 10}, {}, None, result)

        for value in (
            validation(status="CONDITIONAL"),
            validation(check="CONDITIONAL"),
            validation(check="PENDING"),
            validation(check="UNKNOWN"),
            validation() | {"workflow_status": "needs_revision"},
            validation() | {"checks": []},
            validation() | {"basis": "demo"},
        ):
            result = {"lines": [line]}
            with self.subTest(value=value), self.assertRaises(bench.Stopped):
                run(value, result)
            self.assertNotEqual(result["stage"], "completed")
        result = {"lines": [line]}
        run(validation(), result)
        self.assertEqual(result["stage"], "completed")
