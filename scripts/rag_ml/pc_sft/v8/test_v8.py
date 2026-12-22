"""학습 코드에 GPU를 연결하기 전에 재현성, 정답 유출, 판정, 선택을 확인한다."""

import unittest
from collections import Counter, defaultdict

import prepare
import run_v8 as run
import test_v7
from grounding import board_evidence, facts, offline_boards, reviewed_documents, totals
from score import DATA, ROOT, grade, passed, replay, summarize, v7


def reference(row):
    answer = test_v7.reference(row)
    if "also" in row["expected"]:
        q = row["expected"]["also"]
        answer += f" 별도 견적은 {q['before'] + q['delta']:,}원입니다."
    return answer


class DataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run.inputs()
        cls.boards = offline_boards()

    def test_reproduce_files_and_nested_subsets(self):
        train = self.data["train"]
        self.assertEqual(v7.read(DATA / "sources.json"), self.boards)
        for split, boards in (("dev", self.boards[-6:-3]), ("test", self.boards[-3:])):
            self.assertEqual(self.data[split], prepare.evaluation(split, boards))
        reserved = {x["facts"] for split in ("dev", "test") for x in self.data[split]}
        for actual, regenerated in zip(
            train, prepare.training(self.boards[:-6], reserved), strict=True
        ):
            self.assertEqual(actual, regenerated)
        audit = v7.read(DATA / "audit.json")
        for n in prepare.SIZES:
            report = prepare.stats(train[:n])
            self.assertEqual(audit[str(n)], report)
            self.assertEqual(set(report["topics"].values()), {n // 10})
        self.assertEqual(len({str(run.messages(r)) for r in train}), len(train))

    def test_held_out_inputs_and_blind_prompts(self):
        seen = set()
        for rows in self.data.values():
            keys = set()
            for r in rows:
                keys.add(("q", prepare.key(r["question"])))
                keys.add(("e", r["facts"]))
                if "evidence_id" in r:
                    keys.add(("source", r["evidence_id"]))
                turns = run.messages(r)
                self.assertEqual(turns, run.messages(v7.evaluate.blind(r)))
                self.assertEqual([t["content"] for t in turns[1:-1]], r["history"])
            self.assertFalse(seen & keys)
            seen.update(keys)
        for bad in (dict(history=["오류"]), dict(question="<|eot_id|>")):
            with self.assertRaises(ValueError):
                run.messages(self.data["train"][0] | bad)

    def test_both_sides_of_all_pairs(self):
        for split in ["dev", "test"]:
            pairs = defaultdict(list)
            rows = self.data[split]
            preds = []
            for r in rows:
                pairs[r["pair"]].append(r)
                ans = reference(r)
                self.assertTrue(passed(grade(r, ans)), (r, ans))
                preds.append(dict(id=r["id"], answer=ans))
            for a, b in pairs.values():
                self.assertEqual(a["question"], b["question"])
                self.assertFalse(passed(grade(a, reference(b))), a)
                self.assertFalse(passed(grade(b, reference(a))), b)
            self.assertEqual(summarize(rows, preds)["pairs_passed"], 60)
            with self.assertRaises(ValueError):
                summarize(rows, preds[::-1])

    def test_company_model_conflict_and_lost_evidence(self):
        review = next(
            v for v in reviewed_documents.catalog_fit().values() if v["category"] == "motherboard"
        )
        points = reviewed_documents.manufacturer_points()
        part = dict(
            company_id=1,
            source_key=review["source_key"],
            category="motherboard",
            model_number=review["match_model"],
            specs=review["specs"],
        )
        self.assertEqual(board_evidence(part, points)["board"], 5)
        for change in [
            dict(company_id=2),
            dict(model_number="비슷한 모델"),
            dict(specs={"ram_type": "DDR4"}),
        ]:
            self.assertIsNone(board_evidence(part | change, points))
        self.assertIsNone(board_evidence(part, []))
        self.assertIsNone(
            board_evidence(
                part, [p for p in points if p.payload["source_url"] != review["source_url"]]
            )
        )

    def test_known_pricing_and_fit(self):
        self.assertIn(
            "1,438,400원", facts("quote", dict(before=1470700, delta=-32300, part="웹캠"))
        )
        self.assertEqual(totals(800000, [(2, 200000), (1, 210000)])["remaining_krw"], 190000)
        with self.assertRaises(ValueError):
            totals(100, [(-1, 1)])
        for part in ("쿨러", "그래픽카드"):
            for n, outcome in ((166, "여유 3mm"), (169, "동일"), (172, "초과 3mm")):
                self.assertIn(outcome, facts("clearance", dict(size=n, limit=169, part=part)))

    def test_old_errors_and_scope(self):
        scores = replay()
        self.assertEqual(v7.read(DATA / "v7-replay.json"), scores)
        details = {int(d["id"][-4:]): d for d in scores["v7-e"]["details"]}
        for i in [3, 6, 29, 40, 98, 99]:
            self.assertEqual(details[i]["fact"], "fail", i)
        for i in [20, 65, 85, 91]:
            self.assertEqual(details[i]["style"], "review", i)
        self.assertEqual(details[49]["fact"], "pass")
        self.assertEqual((details[21]["fact"], details[21]["instruction"]), ("pass", "fail"))
        corrections = [
            (r["fact"], r["instruction"]) for r in details.values() if r["topic"] == "correction"
        ]
        self.assertEqual(corrections, [("pass", "fail")] * 12)
        for key in ["dev-04", "dev-11"]:
            topic, e = v7.evaluate.LEGACY[key]
            preds = v7.build.load(ROOT / "reply-v7/regression-v7-e.jsonl")
            answer = next(p["answer"] for p in preds if p["id"] == key)
            self.assertEqual(grade(dict(topic=topic, expected=e), answer)["fact"], "pass")

    def test_adversarial_examples(self):
        cases = [
            ("stock", dict(have=8, need=10), "8개라 10개 사면 2개 남습니다."),
            (
                "correction",
                dict(amount=151, old=140),
                "151만 원은 취소했어요. 한도는 140만 원이에요.",
            ),
            ("quote", dict(before=1240000, delta=10000), "총 -1,250,000원입니다."),
            ("standard", dict(board=5, ram=5), "보드와 램이 DDR5로 일치해 무조건 정상 작동해요."),
            ("dispatch", dict(day="목요일"), "목요일 출고 예정이고 도착은 무조건 보장해요."),
            ("needs", dict(budget=None), "모니터 포함 여부랑 예산은 얼마인가요?"),
            ("performance", dict(asked="4K", measured="FHD", fps=144), "4K도 평균 144fps예요."),
            ("clearance", dict(size=166, limit=169), "166mm가 169mm보다 3mm 더 커요."),
        ]
        for k, e, answer in cases:
            self.assertFalse(passed(grade(dict(topic=k, expected=e), answer)), answer)

    def test_dev_only_and_review(self):
        rows = self.data["dev"]
        answers = [dict(id=r["id"], answer=reference(r)) for r in rows]
        report = summarize(rows, answers)
        scores = {k: report for k in run.TRIALS}
        self.assertEqual(run.choose(scores), "v8-3k")
        scores["v8-3k"] = {**report, "pairs_passed": 59}
        self.assertEqual(run.choose(scores), "v8-10k")
        scores["v8-3k"] = {**report, "details": self.data["test"]}
        with self.assertRaises(ValueError):
            run.choose(scores)
        sheet, key = run.blind_review(rows, {"A": answers, "B": answers})
        self.assertEqual(Counter(key.values()), {"A": 120, "B": 120})
        for r in sheet:
            self.assertNotIn("expected", r)
            self.assertNotIn("model", r)
            self.assertIsNone(r["naturalness"])
            self.assertIn(r["code"], key)
