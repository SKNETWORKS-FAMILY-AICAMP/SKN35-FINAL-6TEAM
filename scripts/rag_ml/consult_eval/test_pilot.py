"""모의 값만으로 사전 시험의 전송 범위, 집계, 재사용을 확인한다."""

import json
import unittest
from unittest.mock import Mock, patch

import pilot_pod as pod
from pilot_report import fees, fields_only, projections, relaxed, timing
from pilot_sol import MODEL, extract


class PilotTests(unittest.TestCase):
    def test_uncharged_estimates_not_used(self):
        call = {
            "tier": "default",
            "usage": {
                "input_tokens": 50,
                "output_tokens": 10,
                "input_tokens_details": {"cached_tokens": 0},
            },
        }
        self.assertAlmostEqual(fees(call), 0.0002)
        call["usage"]["input_tokens_details"]["cached_tokens"] = 3
        with self.assertRaises(ValueError):
            fees(call)

    def test_projection_weights(self):
        rows = [
            {
                "cell": k,
                "gpu_single": v if i < 4 else None,
                "gpu_batch": v / 10 if i >= 4 else None,
                "api_usd": v / 100,
            }
            for k, v in [("pc/info", 1), ("pc/memory", 2)]
            for i in range(20)
        ]
        pred = projections(rows, {"pc/info": 1000, "pc/memory": 10000})
        self.assertEqual(pred["gpu_single"], 21000)
        self.assertEqual(pred["gpu_batch"], 2100)
        self.assertEqual(pred["api_usd"], 210)
        with self.assertRaises(ValueError):
            projections(rows[:-1], {"pc/info": 1000, "pc/memory": 10000})
        self.assertEqual(timing([0.1, 0.5, 0.4, 0.2])["p95_s"], 0.5)

    def test_receipt_must_match(self):
        question = {"id": "a", "domain": "pc", "input_hash": "x"}
        stages = [
            {**question, "stage": s, "text": "", "share_seconds": 1, "seconds": 1}
            for s in pod.STAGES
        ]
        pod.verify_receipt(stages, [question])
        for bad in [
            stages[:1],
            [stages[0], stages[0]],
            [stages[0], {**stages[1], "domain": "interior"}],
        ]:
            with self.assertRaises(ValueError):
                pod.verify_receipt(bad, [question])

    def test_keep_semantics_does_not_add_fields(self):
        self.assertEqual(
            json.loads(relaxed('{"intent":"spec","keep":[],"items":[],"new":12}')),
            {"intent": "spec", "new": 12},
        )
        self.assertEqual(relaxed('{"intent":3,"intent":4}'), '{"intent":3,"intent":4}')
        self.assertEqual(json.loads(relaxed('{"keep":["책상"]}')), {"keep": ["책상"]})

    def test_incomplete(self):
        response = {
            "model": MODEL,
            "usage": {},
            "status": "incomplete",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "일부"}],
                }
            ],
        }
        self.assertEqual(extract(response)["text"], "")
        with self.assertRaises(ValueError):
            extract({**response, "model": "other"})

    def test_independent_intent(self):
        g = {"plan": {"intent": "price"}, "evidence": None}
        self.assertTrue(
            fields_only({}, g, '{"intent":"price","keep":[]}')["intent_field"]
        )
        self.assertFalse(
            fields_only({}, g, '{"intent":"spec","intent":"price"}')["intent_field"]
        )
        self.assertFalse(fields_only({}, g, '{"intent":"recall"}')["intent_field"])
        self.assertFalse(fields_only({}, g, "not JSON")["intent_field"])

    def test_guard(self):
        for field, value in [("name", "wrong"), ("image", "wrong"), ("id", "other")]:
            mock = Mock(
                return_value={
                    "id": "abc",
                    "name": pod.NAME,
                    "image": pod.IMAGE,
                    field: value,
                }
            )
            with (
                patch.object(pod, "api", mock),
                patch.object(
                    pod, "metadata", return_value={"id": "abc", "name": pod.NAME}
                ),
                self.assertRaises(ValueError),
            ):
                pod.current()
            mock.assert_called_once_with("pods/abc")
