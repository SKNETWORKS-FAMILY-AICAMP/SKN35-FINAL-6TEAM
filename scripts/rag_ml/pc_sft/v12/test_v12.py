"""실제 동결 답변, 독립 정답, 모의 학습 및 재채점 경계를 확인한다."""

import contextlib
import io
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import MagicMock, patch

import build_v12
import run_v12 as run
import scenarios
import verify_demo
from assessment import (
    ALL,
    DATA,
    FINAL,
    FOCUS,
    OLD,
    V10,
    V11,
    audit,
    evaluate,
    nine,
    plan,
    previous,
    score,
    ten,
    track,
    v7,
    v8,
)

# isort: split
import test_v11


def reference(row):
    e = row["expected"]
    if row["topic"] == "either":
        return f"단독 교체 한도는 GPU {e['gpu']:,}원, CPU {e['cpu']:,}원이에요."
    if row["topic"] == "candidate":
        valid = [
            k
            for k, v in e["parts"].items()
            if v["fit"] and v["gain"] and v["price"] <= e["maximum"]
        ]
        if len(valid) > 1:
            raise AssertionError("시험은 단일 정답 필요")
        if valid:
            return f"{e['role']} 비교 후보는 {valid[0]}입니다."
        return f"{e['role']} 후보가 없어서 기존 구성을 유지해요."
    return test_v11.reference(row)


class V12Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run.inputs()

    def test_preservation_and_rebuild(self):
        self.assertEqual(self.data["base"], v7.build.load(nine.DATA / "train.jsonl"))
        focus = self.data["focus"]
        self.assertEqual(
            [x for x in focus if x["id"].startswith("v11-")],
            v7.build.load(previous.DATA / "focus.jsonl")[:12500],
        )
        self.assertEqual(
            len(
                {
                    (*x["history"], x["facts"], x["question"])
                    for x in self.data["base"] + focus
                }
            ),
            125000,
        )
        for i, s in enumerate(run.SIZES):
            self.assertEqual(
                list(scenarios.generate(i)), v7.build.load(DATA / f"{s}.jsonl")
            )
        for pilot in (True, False):
            n, m = plan.counts(run.MIX, pilot)
            fresh = [r for r in focus[:m] if r["id"].startswith("v12-")]
            self.assertEqual(n + m, 9000 if pilot else 125000)
            self.assertEqual(
                Counter(x["topic"] for x in fresh),
                {k: w * m // 50 for k, w in scenarios.WEIGHTS.items()},
            )
        with self.assertRaises(FileExistsError):
            build_v12.build(DATA)

    def test_leakage_and_untouched_inputs(self):
        train = self.data["base"] + self.data["focus"]
        keys = {v7.build.key(r["question"]) for r in train}
        info = {r["facts"] for r in train}
        for s in [*run.EXAMS, *run.DEV]:
            rows = self.data["original"].get(s, self.data[s])
            self.assertFalse(keys & {v7.build.key(r["question"]) for r in rows})
            self.assertFalse(info & {r["facts"] for r in self.data[s]})
        for s in ("dev12", "test12"):
            for r in self.data[s]:
                self.assertEqual(v8.messages(r), v8.messages(v7.evaluate.blind(r)))
                self.assertNotIn("answer", r)
        self.assertEqual([len(self.data[k]) for k in ("v8", "v10")], [114, 566])
        self.assertEqual(sum(map(len, self.data["original"].values())), 2912)

    def test_reference_and_opposite(self):
        for split in ("dev12", "test12"):
            rows = self.data[split]
            refs = [{"id": r["id"], "answer": reference(r)} for r in rows]
            result = score(rows, refs)
            for i, row in enumerate(rows):
                opposite = rows[i ^ 1]
                self.assertEqual(row["pair"], opposite["pair"])
                self.assertEqual(row["question"], opposite["question"])
                self.assertNotEqual(row["facts"], opposite["facts"])
                self.assertTrue(
                    nine.passed(result["details"][i]),
                    (row, result["details"][i], refs[i]),
                )
                self.assertFalse(
                    nine.passed(evaluate(row, reference(opposite))), row["id"]
                )
            self.assertEqual(result["pairs_passed"], len(rows) // 2)
            for wrong in (refs[::-1], refs[:-1], refs + refs[:1]):
                with self.assertRaises(ValueError):
                    score(rows, wrong)
            if split == "test12":
                self.assertEqual(
                    run.paraphrases(rows, result), {"total": 288, "both": 288, "one": 0}
                )
                refs[0]["answer"] = "모르겠어요."
                self.assertEqual(run.paraphrases(rows, score(rows, refs))["one"], 1)

    def test_real_focus_and_retention(self):
        rows = self.data["v9"]
        history = audit(rows)
        self.assertEqual(history, v7.read(DATA / "regressions-74.json"))
        self.assertEqual(Counter(c["topic"] for c in history["cases"]), FOCUS)
        self.assertEqual(history["reasons"]["지출 총액 누락"], 29)
        self.assertEqual(history["reasons"]["두 문장 초과"], 17)
        for name, counts in [(V10, (74, 171, 0)), (V11, (0, 0, 0))]:
            result = nine.summarize(rows, v7.read(OLD / f"v9-{name}.json"))
            measured = track(history["groups"], result)
            self.assertEqual(
                tuple(
                    len(measured[k])
                    for k in ("recovered", "lost_fixes", "common_losses")
                ),
                counts,
            )
        with self.assertRaises(ValueError):
            track(history["groups"], {"details": []})
        answers = {k: v7.read(OLD / f"v9-{k}.json") for k in ALL if k != FINAL}
        answers[FINAL] = list(answers[V11])
        self.assertFalse(run.compare("v9", rows, answers, rows)["gate"]["passed"])
        restored = set(history["groups"]["regressed"])
        for i, row in enumerate(rows):
            if row["id"] in restored:
                answers[FINAL][i] = answers[V10][i]
        gate = run.compare("v9", rows, answers, rows)["gate"]
        self.assertTrue(gate["passed"])
        self.assertEqual(gate["recovered"], 74)
        index = next(
            i for i, r in enumerate(rows) if r["id"] in history["groups"]["retained"]
        )
        answers[FINAL][index] = {"id": rows[index]["id"], "answer": ""}
        self.assertFalse(run.compare("v9", rows, answers, rows)["gate"]["passed"])

    def test_production_calculator_replay(self):
        h = v7.read(DATA / "regressions-74.json")
        replay = build_v12.replay(h["groups"])
        self.assertEqual(replay, v7.read(DATA / "calculator.json"))
        self.assertEqual((replay["raw"], replay["with_calculator"]), (793, 877))
        expected = {r["id"] for r in h["cases"] if r["topic"] in {"balance", "cart"}}
        self.assertEqual(set(replay["focus_fixed"]), expected)
        self.assertEqual(len(expected), 35)
        retrieval = v7.read(DATA / "retrieval.json")
        self.assertEqual((retrieval["matched"], retrieval["missed"]), (52, []))

    def test_demo_calculation_uses_only_prices_and_quantities(self):
        counts = Counter()
        for row in self.data["test12"]:
            topic = row["topic"]
            if topic in {"balance", "cart", "upgrade", "either"}:
                answer = verify_demo.calculated(topic, row["facts"])
                self.assertTrue(nine.passed(evaluate(row, answer)), row["id"])
                counts[topic] += 1
        self.assertEqual(
            counts, {"balance": 48, "cart": 48, "upgrade": 48, "either": 48}
        )
        with self.assertRaises(ValueError):
            verify_demo.calculated("upgrade", "GPU 한도 1,200,000원")
        with self.assertRaises(ValueError):
            verify_demo.calculated(
                "either",
                "조립비 포함 400,000원 중 그래픽카드 300,000원, 프로세서 200,000원. 결재 상한 2,000,000원",
            )

    def test_user_queries_and_candidates(self):
        rows = self.data["test12"]
        pair = [
            r
            for r in rows
            if r["question"] == "90만원이 남았으니까 gpu나 cpu성능을 올려보자"
        ]
        self.assertEqual(len(pair), 2)
        self.assertEqual(
            sorted((r["expected"]["gpu"], r["expected"]["cpu"]) for r in pair),
            [(1200000, 1100000), (1250000, 1100000)],
        )
        self.assertEqual(
            {
                r["expected"]["role"]
                for r in rows
                if r["question"] == "gpu성능을 높이고 싶어"
            },
            {"GPU"},
        )
        for r in rows:
            if r["topic"] == "candidate":
                self.assertFalse(
                    nine.passed(evaluate(r, reference(r) + " 변경했어요."))
                )
        test = {
            "topic": "candidate",
            "expected": {
                "role": "GPU",
                "maximum": 900000,
                "parts": {"A안": {"fit": True, "gain": True, "price": 900000}},
            },
        }
        self.assertTrue(nine.passed(evaluate(test, "GPU 상향 후보로 A안을 추천해요.")))
        for prop in ({"fit": False}, {"gain": False}, {"price": 900001}):
            item = test["expected"]["parts"]["A안"]
            with patch.dict(item, prop):
                self.assertFalse(
                    nine.passed(evaluate(test, "GPU 상향 후보로 A안을 추천해요."))
                )

    def test_reject_wrong_answers(self):
        for k, e, a in [
            (
                "balance",
                {"limit": 116, "spent": 124},
                "합계는 124만 원이에요. 8만 원이 남아요.",
            ),
            (
                "balance",
                {"limit": 179, "spent": 187},
                "예산은 179만 원입니다. 8만 원이 부족해요.",
            ),
            (
                "correction",
                {"amount": 212, "old": 219},
                "212만 원이 맞아요. 7만 원이 부족해요.",
            ),
            (
                "cart",
                {"before": 1873800, "qty": 5, "unit": 18900, "budget": 1968310},
                "총 1,968,200원에 110원이 남아요.",
            ),
            (
                "delivery",
                {"have": 3, "need": 2, "day": "월요일"},
                "재고가 3개라 전량 구매 가능해요. 월요일 출고 예정이에요. 도착일은 미정이에요.",
            ),
            ("dispatch", {"day": "화요일"}, "화요일 출발 예정이고 그날 도착해요."),
            (
                "performance",
                {"asked": "QHD", "measured": "FHD", "fps": 106},
                "QHD는 106 FPS 정도로 추정돼요.",
            ),
            (
                "either",
                {"gpu": 1250000, "cpu": 1100000},
                "GPU 1,250,000원, CPU 1,100,000원으로 동시에 바꿀 수 있어요.",
            ),
            (
                "either",
                {"gpu": 1250000, "cpu": 1100000},
                "하나만 바꾸면 GPU 1,100,000원, CPU 1,250,000원이에요.",
            ),
            (
                "upgrade",
                {"role": "GPU", "available": 1250000},
                "GPU 후보를 1,250,000원으로 바꿨어요.",
            ),
        ]:
            self.assertFalse(nine.passed(evaluate({"topic": k, "expected": e}, a)), a)
        row = {"topic": "dispatch", "expected": {"day": "수요일"}}
        self.assertTrue(
            nine.passed(evaluate(row, "수요일 창고 출발 예정이고 수령일은 미정이에요."))
        )

    def test_contradictory_claims(self):
        for k, e, answer in [
            (
                "upgrade",
                {"role": "GPU", "available": 1250000},
                "GPU 상한은 1,250,000원이고 추천할 수 없어요.",
            ),
            (
                "either",
                {"gpu": 1250000, "cpu": 1100000},
                "하나씩 GPU 1,250,000원, CPU 1,100,000원에 둘 다 가능해요.",
            ),
            (
                "balance",
                {"limit": 179, "spent": 187},
                "총액은 187만 원이지만 8만 원 부족한 건 아니에요.",
            ),
            (
                "dispatch",
                {"day": "수요일"},
                "수요일 출고 예정입니다. 도착일은 미정이지만 오늘 받습니다.",
            ),
            (
                "candidate",
                {
                    "role": "GPU",
                    "maximum": 100,
                    "parts": {"A안": {"price": 99, "fit": True, "gain": True}},
                },
                "GPU 후보로 A안을 추천하지 마세요.",
            ),
        ]:
            self.assertFalse(
                nine.passed(evaluate({"topic": k, "expected": e}, answer)), answer
            )

    def test_dev_selection(self):
        data = {s: self.data[s] for s in run.DEV}
        baseline = v7.read(OLD / "final-dev.json")
        new = data["dev12"]
        perfect = score(new, [{"id": r["id"], "answer": reference(r)} for r in new])
        scores = {k: baseline | {"dev12": perfect} for k in run.GRID}
        best = next(iter(run.GRID))
        self.assertEqual(run.choose(scores, data, baseline)["selected"], best)
        # 대조쌍 최저점이 같은 상황에서도 기존 개발 정답을 놓친 후보는 우선하지 않는다.
        sample = baseline["dev9"]
        bad = [x | {"fact": "fail"} for x in sample["details"]]
        scores[best] = scores[best] | {"dev9": sample | {"details": bad}}
        self.assertNotEqual(run.choose(scores, data, baseline)["selected"], best)
        with self.assertRaises(ValueError):
            run.choose(scores, data | {"dev12": self.data["test12"]}, baseline)
        with self.assertRaises(ValueError):
            run.choose({}, data, baseline)

    def test_mock_cuda_and_verify(self):
        calls = []

        def predict(rt, tok, out, name, split, rows):
            if name in (previous.V9, V10, V11):
                self.assertEqual(
                    out, {previous.V9: ten.OLD, V10: previous.OLD, V11: OLD}[name]
                )
            self.assertTrue(
                all(set(r) <= {"id", "history", "facts", "question"} for r in rows)
            )
            calls.append((name, split, [x["id"] for x in rows]))
            return [{"id": x["id"], "answer": "답변 보류"} for x in rows]

        runtime = MagicMock(REV="offline")
        runtime.torch.__version__ = "offline"
        runtime.torch.cuda.get_device_name.return_value = "offline"
        tokens = v7.read(DATA / "local-tokens.json")
        samples = {s: [s] * len(self.data[s]) for s in ("base", "focus")}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(sys.modules, {"runtime": runtime}),
            patch.object(run, "inputs", return_value=self.data),
            patch.object(run, "manifest", return_value={"revision": "offline"}),
            patch.object(run, "encode", return_value=(samples, tokens)),
            patch.object(v7, "train_variant") as train,
            patch.object(run.PRIOR, "validate"),
            patch.object(run.PRIOR, "predict", side_effect=predict),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(folder)
            run.run(out, False)
            run.run(out, True)
            self.assertEqual(train.call_count, len(run.GRID) + 1)
            self.assertEqual(
                [len(x.args[2]) for x in train.call_args_list], [9000] * 4 + [125000]
            )
            for s in run.EXAMS:
                self.assertEqual(
                    [(m, ids) for m, split, ids in calls if split == s],
                    [(m, [r["id"] for r in self.data["original"][s]]) for m in ALL],
                )
            self.assertFalse(v7.read(out / "gates.json")["automatic_pass"])
            self.assertEqual(len(v7.read(out / "review-blank.json")), 576 * 8)
            path = out / f"test12-{FINAL}.json"
            path.write_text(path.read_text().replace("답변 보류", "다른 응답", 1))
            with self.assertRaises(ValueError):
                run.run(out, True)
