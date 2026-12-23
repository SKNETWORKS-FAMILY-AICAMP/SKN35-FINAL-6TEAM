"""Local decoding tests. Inputs, model decisions and product roles are synthetic."""

import sys
import unittest
from unittest.mock import MagicMock, call, patch

import structured
from structured import SchemaDecoder, TokenStream


class StructuredTests(unittest.TestCase):
    def test_order_and_model_decisions_are_independent(self):
        role = {"type": "string", "enum": ["first", "second", "third"]}
        step = {
            "type": "object",
            "properties": {
                "category": role,
                "reason": {"type": "string"},
                "budget_weight": {"type": "integer", "minimum": 1, "maximum": 999},
            },
        }
        array = {
            "type": "array",
            "minItems": 2,
            "maxItems": 2,
            "items": {"$ref": "#/$defs/Unit"},
        }
        root = {
            "type": "object",
            "$defs": {"Unit": step},
            "properties": {"steps": array},
        }
        stream = MagicMock()
        stream.choose.side_effect = lambda choices: choices[0]
        stream.string.side_effect = ["테스트 이유 A", "테스트 이유 B"]
        stream.integer.side_effect = [8, 25]
        order = ["third", "first"]
        out = SchemaDecoder(stream, root, {"order": order}).read(root)["steps"]
        self.assertEqual([row["category"] for row in out], order)
        self.assertEqual([row["budget_weight"] for row in out], [8, 25])
        self.assertEqual(out[1]["reason"], "테스트 이유 B")
        self.assertEqual(len(role["enum"]), 3)
        for invalid in (["first"], ["first", "first"], ["first", "missing"]):
            with self.assertRaises(ValueError):
                SchemaDecoder(stream, root, {"order": invalid}).read(root)

    def test_empty_optional_string_and_nullable_value_are_different(self):
        stream = MagicMock()
        stream.string.return_value = ""
        stream.prefer_null.return_value = True
        schema = {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "amount": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            },
        }
        result = SchemaDecoder(stream, schema, {}).read(schema)
        self.assertEqual(result, {"question": "", "amount": None})
        stream.string.assert_called_once_with(nonempty=False)
        stream.integer.assert_not_called()

    def test_citations_follow_grounding_and_available_sources(self):
        stream = MagicMock()
        stream.choose.side_effect = lambda values: values[0]
        citations = {"type": "array", "items": {"type": "string", "enum": ["source_B"]}}
        props = {
            "grounding": {"enum": ["documents", "catalog"]},
            "citations": citations,
        }
        root = {"type": "object", "properties": props}
        decoder = SchemaDecoder(stream, root, {})
        self.assertEqual(
            decoder.read(root), {"grounding": "documents", "citations": ["source_B"]}
        )
        citations["maxItems"] = 0
        self.assertEqual(decoder.read(root), {"grounding": "catalog", "citations": []})
        self.assertEqual(stream.choose.call_args, call([' "catalog"']))
        with self.assertRaises(ValueError):
            decoder.array({**citations, "minItems": 1}, "citations")

    def test_string_consumes_only_through_the_unescaped_closing_quote(self):
        stream = TokenStream.__new__(TokenStream)
        stream.tok = MagicMock()
        stream.pending = []
        stream.stop = set()
        tokens = ["테스트", '\\"', "문장", '",']
        stream.tok.decode.side_effect = lambda ids, **_: "".join(tokens[i] for i in ids)
        stream.pick = MagicMock(side_effect=range(len(tokens)))
        stream.push = MagicMock()
        self.assertEqual(stream.string(nonempty=True), '테스트"문장')
        self.assertEqual(stream.push.call_args, call('"'))

    def test_multitoken_choice_uses_model_only_for_the_branch(self):
        stream = TokenStream.__new__(TokenStream)
        stream.tok = MagicMock()
        stream.tok.encode.side_effect = lambda s, **_: list(s.encode())
        stream.pending = []
        stream.pick = MagicMock(return_value=ord("B"))
        self.assertEqual(stream.choose([' "testA"', ' "testB"']), ' "testB"')
        self.assertEqual(bytes(stream.pending), b' "testB"')
        stream.pick.assert_called_once_with([ord("A"), ord("B")])
        with self.assertRaises(ValueError):
            stream.choose([])

    def test_extra_requirements_are_model_decisions_with_no_document_leakage(self):
        data = {
            "survey": {"problemNote": "테스트 조건"},
            "documents": ["unrelated evidence"],
        }
        prop = {"type": "array", "items": {"type": "string"}}
        with patch.object(structured, "TokenStream") as cls:
            stream = cls.return_value
            stream.choose.side_effect = ["generic", "specific", "]"]
            stream.string.return_value = "테스트 조건"
            self.assertEqual(structured.extra_requirements(None, None, data, prop), [])
            self.assertEqual(
                structured.extra_requirements(None, None, data, prop), ["테스트 조건"]
            )
            self.assertNotIn("unrelated evidence", str(cls.call_args))
            self.assertIn("테스트 조건", str(cls.call_args))

    def test_chat_uses_roles_and_rejects_an_echo(self):
        runtime = MagicMock()
        data = {
            "history": [{"role": "user", "text": "가상 질문"}],
            "question": "추가 질문",
        }
        runtime.generate.side_effect = ["가상 답변", "가상 질문"]
        with patch.dict(sys.modules, runtime=runtime):
            self.assertEqual(
                structured.answer_text(None, None, "지침", data), "가상 답변"
            )
            messages = runtime.generate.call_args.args[2]
            self.assertEqual([m["role"] for m in messages], ["system", "user", "user"])
            self.assertTrue(messages[-1]["content"].endswith(data["question"]))
            with self.assertRaises(ValueError):
                structured.answer_text(None, None, "지침", data)

    def test_condition_writer_uses_current_facts_and_retries_without_inventing_text(
        self,
    ):
        state = {
            "customer_conditions": {"uses": ["가상 작업"], "budget_krw": 1_234_500},
            "condition_update": {"before": {"prefer": ["가상 선호"]}, "after": {}},
        }
        data = {
            "current": state,
            "history": [{"role": "assistant", "text": "이전 가상 제품"}],
            "question": "이전 선호는 취소해요.",
        }
        runtime = MagicMock()
        with patch.dict(sys.modules, runtime=runtime):
            for bad in (
                data["question"] + " 반영할게요.",
                "예산은 320만 원이에요.",
                "사양은 77GB입니다.",
            ):
                response = "예산은 1,234,500원으로 유지해요."
                runtime.generate.reset_mock()
                runtime.generate.side_effect = [bad, response]
                self.assertEqual(
                    structured.answer_text(None, None, "지침", data), response
                )
                self.assertEqual(runtime.generate.call_count, 2)
                first, second = (c.args[2] for c in runtime.generate.call_args_list)
                self.assertNotEqual(first, second)
                self.assertIn("가상 선호", str(first))
                self.assertIn("가상 작업", str(first))
                self.assertNotIn("이전 가상 제품", str(first))
            runtime.generate.side_effect = ["1만 원", "2만 원"]
            with self.assertRaises(ValueError):
                structured.answer_text(None, None, "지침", data)

    def test_new_budget_must_be_acknowledged_and_repetition_gets_one_retry(self):
        change = {"budget_krw": 1_256_000}
        current = {
            "customer_conditions": change,
            "condition_update": {"before": {}, "after": change},
        }
        runtime = MagicMock()
        with patch.dict(sys.modules, runtime=runtime):
            answer = "예산 상한은 125.6만 원이에요."
            for bad in (
                "용도를 알려주세요.",
                "예산은 125.6만 원, 1,256,000원이 맞나요?",
            ):
                runtime.generate.side_effect = [bad, answer]
                self.assertEqual(
                    structured.condition_answer(None, None, current, "가상 예산 요청"),
                    answer,
                )
            runtime.generate.side_effect = ["가상 확인", "가상 설명"]
            with self.assertRaises(ValueError):
                structured.condition_answer(None, None, current, "가상 예산 요청")

    def test_superseded_limit_cannot_be_used_as_a_current_budget(self):
        update = {
            "before": {"budget_krw": 850_000, "items": ["이전 부품"]},
            "after": {"budget_krw": 1_150_000, "items": ["다른 부품"]},
        }
        notes = structured.condition_notes(
            {"customer_conditions": update["after"], "condition_update": update}
        )
        self.assertEqual(structured.figures(notes), structured.figures("115만 원"))
        self.assertIn("이전 부품", notes)
        self.assertIn("다른 부품", notes)
        self.assertEqual(update["before"]["budget_krw"], 850_000)

    def test_scenario_and_confirmed_budget_are_separate(self):
        current = {
            "customer_conditions": {"budget_krw": 1_410_000},
            "scenario": {"trial_budget_krw": 2_670_000},
        }
        facts = structured.condition_notes(current)
        confirmed, trial = facts.splitlines()
        self.assertEqual(
            structured.figures(confirmed), structured.figures("1,410,000원")
        )
        self.assertEqual(structured.figures(trial), structured.figures("267만원"))
        self.assertNotEqual(structured.figures("267원"), structured.figures(trial))
        self.assertTrue(structured.condition_turn(current))
        for key in ("policy_status", "survey", "checks", "selected", "budget_plan"):
            self.assertFalse(structured.condition_turn({**current, key: "fixture"}))

    def test_product_question_with_a_condition_still_uses_sources(self):
        data = {
            "current": {
                "condition_update": {"before": {}, "after": {"uses": ["가상 작업"]}}
            },
            "question": "가상 제품 사양 질문",
            "history": [{"role": "user", "text": "이전 질문"}],
            "evidence": [{"chunk_key": "synthetic-doc"}],
        }
        runtime = MagicMock()
        runtime.generate.return_value = "가상 설명"
        with (
            patch.dict(sys.modules, runtime=runtime),
            patch.object(
                structured, "classify", side_effect=["conversation", "lookup"]
            ) as decide,
        ):
            self.assertFalse(structured.need_documents(None, None, data))
            self.assertEqual(decide.call_args.args[3], data["question"])
            self.assertTrue(structured.need_documents(None, None, data))
            structured.answer_text(None, None, "기존 자료 지침", data)
            messages = runtime.generate.call_args.args[2]
            self.assertIn("기존 자료 지침", messages[0]["content"])
            self.assertIn("synthetic-doc", messages[-1]["content"])
            self.assertIn("이전 질문", str(messages))

    def test_reference_selection_does_not_hide_policy_or_compatibility_evidence(self):
        request = {
            "current": {"customer_conditions": {"uses": ["가상 작업"]}},
            "evidence": [{"chunk_key": "synthetic-doc"}],
            "history": [],
            "question": "가상 질문",
        }
        with patch.object(
            structured, "classify", side_effect=["conversation", "lookup"]
        ):
            self.assertFalse(structured.need_documents(None, None, request))
            self.assertTrue(structured.need_documents(None, None, request))
            for key in ("policy_status", "checks"):
                data = {**request, "current": {**request["current"], key: "fixture"}}
                self.assertTrue(structured.need_documents(None, None, data))

    def test_budget_question_recheck_is_a_model_decision_on_the_latest_message(self):
        payload = {"current": {}, "question": "가상 고객 요청", "history": []}
        schema = {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "grounding": {"enum": ["clarification"]},
                "citations": {"type": "array", "items": {"type": "string"}},
                "intent": {"enum": ["ask_gpu_budget", "chat"]},
                "amount": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            },
        }
        with (
            patch.dict(sys.modules, torch=MagicMock()),
            patch.object(structured, "TokenStream") as cls,
            patch.object(structured, "answer_text", return_value="가상 답변"),
            patch.object(structured, "classify", side_effect=["no", "yes"]) as decide,
        ):
            cls.return_value.choose.side_effect = lambda labels: labels[0]
            for expected in ("chat", "ask_gpu_budget"):
                result = structured.generate_object(
                    None,
                    None,
                    [{"content": "가상 지침"}, {"content": ""}],
                    schema,
                    payload,
                )
                self.assertEqual(result["intent"], expected)
                self.assertEqual(result["text"], "가상 답변")
                self.assertIsNone(result["amount"])
                self.assertEqual(decide.call_args.args[3], payload["question"])

    def test_filter_classification_never_grants_delegation(self):
        with patch.object(
            structured, "classify", side_effect=["other", "filter", "clarify"]
        ):
            choices = [
                structured.preference_fields(None, None, {"question": "가상 요청"})
                for _ in range(3)
            ]
        for choice in choices:
            self.assertNotIn("apply_recommended_build", choice)
        self.assertEqual(
            choices[0], {"category": None, "requirement": "", "clarification": ""}
        )
        self.assertNotIn("category", choices[1])
        self.assertNotIn("clarification", choices[2])

    def test_design_cannot_promote_a_reference_to_a_customer_constraint(self):
        schema = {
            "type": "object",
            "properties": {
                "extra_requirements": {"type": "array", "items": {"type": "string"}},
                "required_gpu_chipset": {
                    "anyOf": [{"type": "string"}, {"type": "null"}]
                },
            },
        }
        payload = {"survey": {"problemNote": "가상 요청"}, "documents": ["예시 칩셋"]}
        with (
            patch.dict(sys.modules, torch=MagicMock()),
            patch.object(structured, "TokenStream") as cls,
            patch.object(
                structured, "extra_requirements", side_effect=[[], ["가상 칩셋"]]
            ),
        ):
            stream = cls.return_value
            stream.choose.side_effect = lambda values: values[0]
            stream.prefer_null.return_value = False
            stream.string.return_value = "가상 칩셋"
            base = structured.generate_object(
                None, None, [{"content": ""}], schema, payload
            )
            custom = structured.generate_object(
                None, None, [{"content": ""}], schema, payload
            )
        self.assertIsNone(base["required_gpu_chipset"])
        self.assertEqual(custom["required_gpu_chipset"], "가상 칩셋")
        self.assertIn("problemNote", payload["survey"])
        self.assertIn("anyOf", schema["properties"]["required_gpu_chipset"])

    def test_integer_recovers_from_an_invalid_token_and_respects_a_limit(self):
        stream = TokenStream.__new__(TokenStream)
        stream.tok = MagicMock()
        stream.tok.decode.side_effect = lambda ids: str(ids[0])
        stream.tok.convert_tokens_to_ids.side_effect = lambda values: list(
            map(int, values)
        )
        stream.pending = []
        stream.push = MagicMock()
        stream.pick = MagicMock(side_effect=["null", 3])
        self.assertEqual(stream.integer({"minimum": 1, "maximum": 4}), 3)
        stream.pick.assert_called_with([1, 2, 3, 4])
        stream.pick = MagicMock(side_effect=[123, "000", 456, ","])
        self.assertEqual(stream.integer({}), 123000456)
