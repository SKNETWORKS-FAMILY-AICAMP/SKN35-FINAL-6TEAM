"""맥북에서 원본·누수·채점·설정 선택·회수 후 재검증을 검사한다."""

import contextlib
import io
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import MagicMock, patch

import build_v11 as build
import plan
import run_v11 as run
import server
from metrics import (
    DATA,
    FINAL,
    MODELS,
    OLD,
    PAIRS,
    V9,
    V10,
    grade,
    history,
    nine,
    pc,
    score,
    ten,
    tracking,
    v7,
    v8,
)

# isort: split
import test_v10


def reference(row):
    return test_v10.reference(row | dict(topic="stock") if row["topic"] == "combined" else row)


class V11Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = plan.inputs()

    def test_rebuild_and_preservation(self):
        base = self.data["base"]
        audit = v7.read(DATA / "audit.json")
        self.assertEqual(pc.digest(nine.DATA / "train.jsonl"), audit["base_digest"])
        self.assertEqual(len(base), 100000)
        self.assertEqual(base, v7.build.load(nine.DATA / "train.jsonl"))
        focus = self.data["focus"]
        self.assertEqual(len({build.signature(x) for x in base + focus}), 125000)
        oldtrain = {x["id"]: x for x in ten.inputs()["train"] if "replay_id" not in x}
        for x in focus:
            if "origin_id" in x:
                old = oldtrain[x["origin_id"]]
                self.assertEqual(x, old | dict(id=x["id"], pair=x["pair"], origin_id=old["id"]))
        self.assertEqual(
            {x["topic"] for x in focus if "origin_id" not in x},
            set(history()["topics"]) | {"combined"},
        )
        for n in plan.MIXES:
            self.assertEqual(sum("origin_id" in r for r in focus[:n]), n // 5)
            self.assertEqual(
                Counter(x["topic"] for x in focus[:n]),
                {k: v * n // 25000 for k, v in audit["focus"]["topics"].items()},
            )
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            out = Path(folder) / "generated"
            build.build(out)
            self.assertEqual(v7.read(out / "audit.json"), audit)
            with self.assertRaises(FileExistsError):
                build.build(out)

    def test_pairs_and_scope(self):
        for s in PAIRS:
            rows = self.data[s]
            refs = [dict(id=r["id"], answer=reference(r)) for r in rows]
            self.assertEqual(score(rows, refs)["pairs_passed"], len(rows) // 2)
            groups = defaultdict(list)
            for row in rows:
                groups[row["pair"]].append(row)
                self.assertEqual(v8.messages(row), v8.messages(v7.evaluate.blind(row)))
            for a, b in groups.values():
                self.assertEqual(a["question"], b["question"])
                self.assertNotEqual(a["facts"], b["facts"])
                for x, y in [(a, b), (b, a)]:
                    self.assertFalse(nine.passed(grade(x, reference(y))), x["id"])
            for wrong in [refs[::-1], refs[:-1], refs + refs[:1]]:
                with self.assertRaises(ValueError):
                    score(rows, wrong)
        scope = 0
        for a, b in zip(self.data["focus"][::2], self.data["focus"][1::2], strict=True):
            self.assertEqual(a["pair"], b["pair"])
            if {a["topic"], b["topic"]} == {"quote", "combined"}:
                self.assertEqual(a["history"], b["history"])
                self.assertEqual(a["facts"], b["facts"])
                self.assertNotEqual(a["question"], b["question"])
                self.assertNotEqual(a["answer"], b["answer"])
                scope += 1
        self.assertEqual(scope, 1000)

    def test_ddr_grounding(self):
        sources = {d["chunk"]: d for d in v7.read(nine.DATA / "sources.json")}
        self.assertEqual(len(sources), 52)
        for split in ("focus", "dev", "test"):
            rows = [r for r in self.data[split] if r["topic"] == "standard"]
            actual = [r for r in rows if "evidence_id" in r]
            self.assertEqual(len(actual) * 2, len(rows))
            for r in rows:
                if "evidence_id" in r:
                    doc = sources[r["evidence_id"]]
                    self.assertIn(doc["model"], r["facts"])
                    self.assertEqual(doc["board"], 5)
                else:
                    self.assertIn("가상", r["facts"])
                    self.assertIn("DDR4", r["facts"])
            if split != "focus":
                self.assertEqual(
                    Counter((r["expected"]["board"], r["expected"]["ram"]) for r in rows),
                    {(a, b): len(rows) // 4 for a in (4, 5) for b in (4, 5)},
                )

    def test_no_legacy_exam_in_train(self):
        train = self.data["base"] + self.data["focus"]
        questions = {v7.build.key(r["question"]) for r in train}
        facts = {r["facts"] for r in train}
        for split in (*plan.DEV, *plan.EXAMS):
            rows = self.data[split]
            self.assertFalse(questions & {v7.build.key(r["question"]) for r in rows}, split)
            self.assertFalse(facts & {r["facts"] for r in rows}, split)
            full = (
                v7.build.load(ten.DATA / "dev.jsonl")
                if split == "dev10"
                else self.data["original"].get(split, rows)
            )
            self.assertFalse(questions & {v7.build.key(r["question"]) for r in full})
            self.assertEqual(set(Counter(r["pair"] for r in rows).values()), {2})
            self.assertEqual(
                len(rows) + 2 * len(self.data["overlap"][split]["excluded_pairs"]),
                self.data["overlap"][split]["original"],
            )
            blocked = {x["pair"] for x in full if x["facts"] in facts}
            self.assertEqual(rows, [r for r in full if r["pair"] not in blocked])

    def test_actual_regressions(self):
        h = history()
        self.assertEqual(h, v7.read(DATA / "v10-audit.json"))
        self.assertEqual(len(h["cases"]), 150)
        self.assertEqual(h["reasons"]["합계 일치·추가 금액 노출"], 48)
        self.assertEqual(h["reasons"]["보완 채점 통과"], 13)
        for model, expected in [(V9, (150, 74)), (V10, (0, 0))]:
            preds = v7.read(OLD / f"v9-{model}.json")
            measured = tracking(h["groups"], nine.summarize(self.data["v9"], preds))
            self.assertEqual((len(measured["recovered"]), len(measured["lost_fixes"])), expected)
        with self.assertRaises(ValueError):
            tracking(h["groups"], dict(details=[]))

    def test_server_inputs_only(self):
        report = server.replay(history()["groups"])
        self.assertEqual(report, v7.read(DATA / "server-replay.json"))
        result = report["v9"]["models"][V10]
        self.assertEqual((result["raw"], result["with_server"], result["focus"]), (696, 842, 94))
        self.assertEqual(report["v10"]["models"][V10]["fixed"], 6)
        self.assertEqual(server.upgrade(2000000, 700000, 400000, None), 1300000)
        self.assertEqual(server.upgrade(2000000, 700000, 400000, 800000), 800000)
        with self.assertRaises(ValueError):
            server.upgrade(1000000, 800000, 400000, None)
        for value in [99, 100, 101]:
            fields = dict(part="그래픽카드", size=value, limit=100)
            answer = server.render("clearance", fields)
            self.assertTrue(nine.passed(grade(dict(topic="clearance", expected=fields), answer)))
        for gap in [-1, 0, 1]:
            fields = dict(before=200000, qty=3, unit=15000, budget=245000 + gap)
            answer = server.render("cart", fields)
            self.assertTrue(nine.passed(grade(dict(topic="cart", expected=fields), answer)))

    def test_reject_plausible_errors(self):
        for k, e, a in [
            (
                "quote",
                dict(before=810000, delta=20000),
                "20,000원을 추가해 합계는 830,000원입니다.",
            ),
            ("quote", dict(before=810000, delta=20000), "재고 충분해요. 총액은 830,000원입니다."),
            (
                "combined",
                dict(need=2, have=1, also=dict(before=812000, delta=-12000)),
                "재고가 1개라 1개 부족해요.",
            ),
            ("needs", dict(budget=None), "모니터도 포함하시겠어요?"),
            ("needs", dict(budget=150), "예산이 얼마인가요?"),
            ("dispatch", dict(day=None), "출고일은 등록되지 않았어요. 내일 도착합니다."),
            ("balance", dict(limit=188, spent=186), "총액은 186만 원이에요. 2만 원 부족해요."),
            (
                "clearance",
                dict(limit=290, size=300),
                "실측 300mm, 허용치 290mm라 10mm 여유가 있어요.",
            ),
            (
                "upgrade",
                dict(available=1300000, role="GPU"),
                "GPU 후보를 1,300,000원으로 변경했어요.",
            ),
        ]:
            self.assertFalse(nine.passed(grade(dict(topic=k, expected=e), a)), a)

    def test_dev_only(self):
        data = {s: self.data[s] for s in plan.DEV}

        def scores(rate):
            return {
                s: dict(
                    passed=len(rows) * rate,
                    pairs=len(rows) // 2,
                    pairs_passed=len(rows) // 2 * rate,
                    details=rows,
                )
                for s, rows in data.items()
            }

        dev = {k: scores(0.5) for k in plan.GRID}
        first, last = next(iter(dev)), next(reversed(dev))
        dev[first] = scores(1)
        dev[first]["dev9"] = scores(0.25)["dev9"]
        dev[last] = scores(0.75)
        self.assertEqual(plan.choose(dev, data), last)
        with self.assertRaises(ValueError):
            plan.choose(dev | {"extra": scores(1)}, data)
        dev[first]["dev"]["details"] = self.data["test"]
        with self.assertRaises(ValueError):
            plan.choose(dev, data)

    def test_mock_cuda_and_verify(self):
        calls = []

        def predict(rt, tok, origin, model, split, rows):
            if model in (V9, V10):
                self.assertEqual(origin, ten.OLD if model == V9 else OLD)
            self.assertTrue(all(set(x) <= {"id", "history", "facts", "question"} for x in rows))
            calls.append((model, split, [x["id"] for x in rows]))
            return [dict(id=x["id"], answer="답변 보류") for x in rows]

        rt = MagicMock(REV="offline")
        rt.torch.__version__ = "offline"
        rt.torch.cuda.get_device_name.return_value = "offline"
        tokens = v7.read(DATA / "local-tokens.json")
        samples = {s: [s] * len(self.data[s]) for s in ("base", "focus")}
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(sys.modules, {"runtime": rt}),
            patch.object(plan, "inputs", return_value=self.data),
            patch.object(plan, "manifest", return_value=dict(revision="offline")),
            patch.object(plan, "encode", return_value=(samples, tokens)),
            patch.object(v7, "train_variant") as train,
            patch.object(run.prior, "validate"),
            patch.object(run.prior, "predict", side_effect=predict),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(folder)
            run.run(out, False)
            run.run(out, True)
            self.assertEqual(train.call_count, 9)
            for call, (mix, params) in zip(
                train.call_args_list[:-1], plan.GRID.values(), strict=True
            ):
                n, m = plan.counts(mix, True)
                self.assertEqual(Counter(call.args[2]), dict(base=n, focus=m))
                self.assertEqual(call.args[-1], params)
            self.assertEqual(train.call_args.args[2].count("base"), 100000)
            for s in plan.EXAMS:
                self.assertEqual(
                    [(m, ids) for m, split, ids in calls if split == s],
                    [(m, [r["id"] for r in self.data["original"][s]]) for m in MODELS],
                )
            self.assertFalse(v7.read(out / "gates.json")["automatic_pass"])
            self.assertEqual(len(v7.read(out / "review-blank.json")), 448 * 7)
            path = out / f"test-{FINAL}.json"
            path.write_text(path.read_text().replace("답변 보류", "판단 보류", 1))
            with self.assertRaises(ValueError):
                run.run(out, True)
