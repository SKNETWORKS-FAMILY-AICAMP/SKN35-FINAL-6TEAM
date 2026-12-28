"""실제 모델을 호출하지 않고 평가기·응답 저장·마스킹을 검사한다."""

import unittest
from copy import deepcopy

from prepare_exam import norm
from site_run import amount, clean
from site_score import amounts, check_fit, check_gap, metrics, passed


class ServiceTests(unittest.TestCase):
    def test_won(self):
        t = norm("선택한 부품 소계는 340,459원이에요. 80,000원이 부족해요.")
        self.assertEqual([x for x, _ in amounts(t)], [340459, 80000])
        self.assertTrue(check_gap(t, -80000))
        self.assertFalse(check_gap(t, 80000))
        self.assertTrue(
            check_gap(norm("총액은 142만원입니다. 2만 3천원이 남아요."), 23000)
        )
        self.assertTrue(check_gap(norm("예산에 딱 맞아요."), 0))
        self.assertFalse(check_gap(norm("금액은 1,100,000원입니다."), 100000))

    def test_layout(self):
        for s, ok in [
            ("침대와 통로는 겹치지 않아요.", True),
            ("침대가 통로를 침범합니다.", False),
        ]:
            self.assertEqual(check_fit(norm(s), "passed"), ok)
            self.assertEqual(check_fit(norm(s), "blocked"), not ok)

    def test_blocked_is_not_passed(self):
        t = norm("침대가 통로를 침범합니다. 현재 배치안은 통과하지 못했습니다.")
        self.assertTrue(check_fit(t, "blocked"))
        self.assertFalse(check_fit(t, "passed"))

    def test_layout_advice_after_result(self):
        for phrase in ["침범하여", "침범하는 것으로", "겹치는 것으로"]:
            text = norm(
                f"침대가 통로를 {phrase} 확인됐습니다. 이동 후 겹치지 않는지 확인하세요."
            )
            self.assertTrue(check_fit(text, "blocked"))
            self.assertFalse(check_fit(text, "passed"))
        self.assertTrue(check_fit(norm("침대로 가로막히지 않습니다."), "passed"))

    def test_memory_state_and_error(self):
        c = {
            "gold": {"amount": 700000, "intent": "recall"},
            "turns": ["첫 발화", "회상"],
        }
        step = {"text": "예산은 70만원이에요.", "budget": 700000}
        r = {"steps": [step, deepcopy(step)], "error": None, "intent": "recall"}
        self.assertTrue(passed(c, r))
        r["steps"][0]["budget"] = 600000
        self.assertFalse(passed(c, r))
        r["error"] = "1/ModelError/0"
        r["steps"] = []
        self.assertEqual(metrics(c, r), {"intent": False, "answer": False})

    def test_no_unauthorized_selection(self):
        c = {"gold": {"limit": 700000}, "turns": ["추천"]}
        r = {
            "steps": [
                {
                    "text": "추천 합계는 15만원입니다.",
                    "items": {
                        "desk": {"price": 100000, "name": "D"},
                        "chair": {"price": 50000, "name": "C"},
                    },
                    "sources": ["C", "D"],
                }
            ],
            "error": None,
        }
        self.assertTrue(passed(c, r))
        r["steps"][0]["action"] = "apply_recommended_build"
        self.assertFalse(passed(c, r))

    def test_costs(self):
        u = {
            "input_tokens": 1000,
            "output_tokens": 50,
            "input_tokens_details": {
                "cached_tokens": 100,
                "cache_write_tokens": 300,
                "cache_write_tokens_details": {
                    "ttl_30m_tokens": 200,
                    "ttl_12h_tokens": 100,
                },
            },
        }
        self.assertAlmostEqual(
            amount(u), (600 * 2 + 100 * 0.1 + 200 * 2.5 + 100 * 5 + 50 * 10) / 1e6
        )
        u["input_tokens_details"]["cache_write_tokens"] = 400
        with self.assertRaises(ValueError):
            amount(u)

    def test_only_inference_data(self):
        self.assertNotIn("@", str(clean({"question": "a@example.org"})))
        for data in [{"gold": {}}, {"input": "PARTS_MYSQL_HOST"}]:
            with self.assertRaises(ValueError):
                clean(data)


class ExpandedTests(unittest.TestCase):
    def test_fresh_filters_both_turns_and_amount_only_changes(self):
        import overlap
        from site_fresh import accept

        past = [
            "컴퓨터 구매 비용이 135만원이에요.",
            "지난번에 정한 금액을 보여 주세요.",
        ]
        index = overlap.Index().load([("old", past)])
        self.assertFalse(
            accept(index, ["컴퓨터 구매비용이 245만원이에요!", "마지막 예산이 얼마죠?"])
        )
        self.assertFalse(accept(index, ["예산을 새로 정했어요.", past[1]]))
        self.assertTrue(
            accept(index, ["예산을 새로 정했어요.", "최종 확정 금액은 얼마죠?"])
        )
        self.assertFalse(
            accept(index, ["컴퓨터를 바꾸고 싶습니다.", "최종 확정금액은 얼마죠?"])
        )

    def test_fresh_information_has_verifiable_answers(self):
        import random

        import overlap
        from site_fresh import information

        rows = list(information(overlap.Index().load([]), random.Random(28122026)))
        for domain in ("pc", "interior"):
            subset = [x for x in rows if x["domain"] == domain]
            self.assertEqual(len({x["turns"][0] for x in subset}), 100)
            self.assertEqual(len({x["gold"]["key"] for x in subset}), 20)
        self.assertNotIn("interior-08", {x["gold"]["key"] for x in rows})

    def test_four_way_groups(self):
        from site_four import NAMES, sample, scores

        c = {
            "domain": "pc",
            "kind": "choice",
            "turns": ["가격 비교"],
            "gold": {"role": "gpu", "amount": 200000, "intent": "compare"},
        }
        r = {
            "service_calls": 0,
            "calls": ["plan"],
            "probe": True,
            "steps": [{"text": "GPU 20만원"}],
            "seconds": 0.05,
            "error": None,
            "intent": "compare",
        }
        runs = {m: [r, {**r, "service_calls": 1, "probe": False}] for m in NAMES}
        marks = {
            m: [sample(c, row, new=True) for row in rows] for m, rows in runs.items()
        }
        s = scores([c, c], runs, marks)["all"]
        self.assertEqual((s["direct"]["n"], s["called"]["n"]), (1, 1))
        self.assertEqual(s["intent"]["buildwise"], 2)
        with self.assertRaises(ValueError):
            sample(c, {**r, "probe": False}, new=True)

    def test_revised_score_guards(self):
        from site_score import revised

        c = {"turns": ["예산"], "gold": {"total": 200000, "gap": 0}}
        step = {"text": "합계 200,000원이고 남은 예산은 없어요."}
        r = {"steps": [step], "error": None}
        self.assertTrue(revised(c, r))
        step["text"] = "합계 200,000원이고 차액은 0원입니다. 3,000원 초과입니다."
        self.assertFalse(revised(c, r))
        step["text"] = "합계 210,000원이고 차액은 0원입니다."
        self.assertFalse(revised(c, r))
        for status, text in [
            ("passed", "통로에 걸치지 않습니다."),
            ("UNKNOWN", "호환성은 확인되지 않았어요."),
        ]:
            c["gold"] = {"status": status}
            step.update(text=text, action=None)
            self.assertTrue(revised(c, r))
            step["action"] = "change"
            self.assertFalse(revised(c, r))

    def test_mini_rates(self):
        u = {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 400},
            "output_tokens": 200,
        }
        self.assertAlmostEqual(amount(u, "mini4o"), 240 / 1e6)
        self.assertAlmostEqual(amount(u, "mini41"), 600 / 1e6)

    def test_unique_dialogues_and_quotas(self):
        from unittest.mock import patch

        import site_exam

        rows = [
            {"id": f"case-{d}-{k}-{i}", "domain": d, "kind": k, "turns": [d, k, str(i)]}
            for d in ("pc", "interior")
            for k in site_exam.TYPES
            for i in range(100)
        ]
        with patch.multiple(site_exam, EXPANDED=True, PER_KIND=100, TOTAL=1200):
            self.assertEqual(len(site_exam.validate(rows)), 1200)
            with self.assertRaises(ValueError):
                site_exam.validate(rows[:-1])
            changed = deepcopy(rows)
            changed[0]["turns"] = changed[-1]["turns"]
            with self.assertRaises(ValueError):
                site_exam.validate(changed)
            rows[0]["kind"] = "choice"
            with self.assertRaises(ValueError):
                site_exam.validate(rows)

    def test_budget_sign_and_state(self):
        case = {"turns": ["예산"], "gold": {"gap": -1000, "total": 301000}}
        result = {
            "steps": [{"text": "합계는 301,000원이며 1,000원 초과입니다."}],
            "error": None,
        }
        self.assertTrue(passed(case, result))
        result["steps"][0]["text"] = "합계는 301,000원이고 1,000원 남습니다."
        self.assertFalse(passed(case, result))

    def test_resume_after_transport_failure(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch

        import site_run

        client = Mock()
        success = Mock(is_success=True, status_code=200)
        success.json.return_value = {
            "model": site_run.MODEL,
            "id": "result",
            "usage": {
                "input_tokens_details": {},
                "input_tokens": 20,
                "output_tokens": 4,
            },
            "status": "completed",
            "output": [],
        }
        client.post.side_effect = [Mock(is_success=False, status_code=502), success]
        doc = {"input": "오늘 상담", "max_output_tokens": 30}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(site_run, "ROOT", Path(tmp)),
            patch.object(site_run.time, "sleep"),
        ):
            first = site_run.Sol(client)
            first.trace = {"id": "case-1", "calls": []}
            self.assertEqual(first.ask(doc)["id"], "result")
            again = site_run.Sol(client)
            again.trace = {"id": "case-1", "calls": []}
            self.assertEqual(again.ask(doc)["id"], "result")
            self.assertEqual(client.post.call_count, 2)
            self.assertAlmostEqual(first.spent, again.spent)
            with (
                patch.object(site_run, "API_LIMIT", first.spent),
                self.assertRaises(RuntimeError),
            ):
                again.ask(doc)
            self.assertEqual(client.post.call_count, 2)

    def test_wording_review_separate_from_score(self):
        from site_score import equivalent_wording

        c = {"turns": ["남은 금액"], "gold": {"gap": 0}}
        r = {
            "steps": [{"text": "다른 부품에 쓸 수 있는 금액은 0원입니다."}],
            "error": None,
        }
        self.assertFalse(passed(c, r))
        self.assertEqual(equivalent_wording(c, r), "잔액 0원 표현")
        r["steps"][0]["text"] = "100,000원이 남아요."
        self.assertFalse(equivalent_wording(c, r))
        r["steps"][0]["text"] = "침대가 통로에 걸치지 않습니다."
        c["gold"] = {"status": "passed"}
        self.assertEqual(equivalent_wording(c, r), "통로 비침범 표현")
        c["gold"] = {"status": "blocked"}
        self.assertFalse(equivalent_wording(c, r))
