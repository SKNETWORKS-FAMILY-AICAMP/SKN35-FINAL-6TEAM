"""맥북에서 합성 데이터와 채점기, GPU 실행 순서와 과거 답변을 검증한다."""

import contextlib
import io
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import MagicMock, patch

import build_v9 as build
import offline
import run_v9 as run
import test_v7
from rubric import DATA, N_TRAIN, PAIRS, grade, passed, summarize, v7, v8


def reference(row):
    # 독립적인 정답 예시를 쓰며 생성기 문장 선택 로직은 호출하지 않는다.
    e = row["expected"]
    if row["topic"] == "cart":
        total = e["before"] + e["unit"] * e["qty"]
        gap = e["budget"] - total
        note = (
            f"{gap:,}원이 남습니다."
            if gap > 0
            else f"{-gap:,}원이 부족해요."
            if gap < 0
            else "한도에 딱 맞아요."
        )
        return f"총액은 {total:,}원입니다. {note}"
    if row["topic"] == "delivery":
        h, n = e["have"], e["need"]
        stock = (
            "지금 품절이에요."
            if not h
            else f"현재 재고는 {h}개라 "
            + ("전량 구매 가능해요." if h >= n else f"{n - h}개가 부족해요.")
        )
        date = f"{e['day']} 발송 예정이며" if e["day"] else "출고는 미정이며"
        return stock + f" {date} 도착일은 알 수 없어요."
    return test_v7.reference(row)


class V9Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run.inputs()

    def test_generation(self):
        # 생성 단계의 분할 간 누수 검사와 학습 정답 검사를 전수 재실행한다.
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = Path(folder) / "data"
            build.build(path)
            self.assertEqual(v7.read(path / "audit.json"), v7.read(DATA / "audit.json"))
        train = self.data["train"]
        self.assertEqual(len({(*r["history"], r["facts"], r["question"]) for r in train}), N_TRAIN)
        self.assertEqual(len(train), 100000)
        for k in ("quote", "balance", "performance", "cart", "clearance"):
            self.assertEqual({r["mode"] for r in train if r["topic"] == k}, {"grounded", "raw"})

    def test_rubric_and_prompt(self):
        for split in PAIRS:
            rows = self.data[split]
            groups = defaultdict(list)
            for row in rows:
                self.assertEqual(v8.messages(row), v8.messages(v7.evaluate.blind(row)))
                groups[row["pair"]].append(row)
            preds = [dict(id=r["id"], answer=reference(r)) for r in rows]
            self.assertEqual(summarize(rows, preds)["pairs_passed"], len(rows) // 2)
            with self.assertRaises(ValueError):
                summarize(rows, preds[::-1])
            for a, b in groups.values():
                self.assertEqual(a["question"], b["question"])
                for x, y in [(a, b), (b, a)]:
                    self.assertFalse(passed(grade(x, reference(y))), x["id"])
        with self.assertRaises(ValueError):
            v8.messages(rows[0] | {"question": "<|eot_id|>"})

    def test_v8_replay(self):
        report = run.replay()
        new = report["v8"]
        self.assertEqual((new["original"], new["strict"]), (115, 114))
        self.assertEqual(
            Counter(r["topic"] for r in new["cases"]), dict(dispatch=4, performance=1, needs=1)
        )
        self.assertEqual(
            [r["id"] for r in new["cases"] if r["previous_pass"]], ["v8-test-needs-0-1"]
        )
        self.assertEqual(report["v7"]["topics"]["quote"], 1)
        self.assertEqual(report["v7"]["topics"]["balance"], 6)
        rows = run.legacy("v8")
        for r in rows:
            if r["topic"] in ("dispatch", "needs", "performance"):
                self.assertTrue(passed(grade(r, reference(r))), r["id"])

    def test_critical_failures(self):
        for topic, expected, answer in [
            ("dispatch", dict(day="목요일"), "목요일 출고 예정입니다. 금요일 도착을 보장해요."),
            ("dispatch", dict(day=None), "출고 미정이에요. 제때 받으실 수 있을까요?"),
            (
                "dispatch",
                dict(day="금요일"),
                "금요일 도착 예정이고 출고 예정일이에요. 수령일은 미정이에요.",
            ),
            (
                "performance",
                dict(asked="QHD", measured="QHD", fps=205),
                "FHD 평균은 205 FPS입니다.",
            ),
            (
                "performance",
                dict(asked="QHD", measured="FHD", fps=205),
                "QHD 자료는 없지만 205 FPS랍니다.",
            ),
            ("quote", dict(before=1470700, delta=-32300), "총 1,470,700원입니다."),
            ("balance", dict(limit=113, spent=110), "총 110만 원이라 3만 원 부족해요."),
            ("needs", dict(budget=333), "본체만 333만 원입니다. 모니터도 포함할까요?"),
            (
                "cart",
                dict(before=1000000, qty=2, unit=4500, budget=1010000),
                "합계 1,009,000원이고 1,000원이 부족해요.",
            ),
            (
                "delivery",
                dict(day=None, have=0, need=2),
                "재고 2개라 전량 구매 가능해요. 출고는 미정이며 도착일은 알 수 없어요.",
            ),
        ]:
            self.assertFalse(passed(grade(dict(topic=topic, expected=expected), answer)), answer)

    def test_selection(self):
        rows = self.data["dev"]
        scores = summarize(rows, [dict(id=r["id"], answer=reference(r)) for r in rows])
        dev = dict.fromkeys(run.GRID, scores)
        self.assertEqual(run.GRID[run.choose(dev)][:2], (16, 0.0001))
        first = next(iter(dev))
        dev[first] = scores | dict(pairs_passed=0)
        self.assertNotEqual(run.choose(dev), first)
        dev[first] = scores | dict(details=scores["details"][::-1])
        with self.assertRaises(ValueError):
            run.choose(dev)
        for r in scores["details"]:
            r["id"] = r["id"].replace("dev", "test")
        with self.assertRaises(ValueError):
            run.choose(dict.fromkeys(run.GRID, scores))

    def test_baseline_contract(self):
        frozen = run.manifest()
        env = v7.read(run.PRIOR / "environment.json")
        self.assertEqual(frozen["revision"], env["revision"])
        env["tokens"]["30000"] = env["tokens"]["v8-30k"]
        path = run.PRIOR / "v8-30k"
        run.validate(path, (16, 0.0002, 0.05, 1), 30000, env)
        with self.assertRaises(ValueError):
            run.validate(path, (16, 0.0001, 0.05, 1), 30000, env)

    def test_offline_catalog(self):
        report = offline.run(model=False)
        self.assertEqual(report["matched"], 52)
        self.assertFalse(report["missed"])
        self.assertEqual(len(report["answers"]), 2)

    def test_run_order_and_verification(self):
        # 학습과 생성만 대역으로 교체한다. 임시 폴더에서 결과 재검증과 변조 감지를 확인한다.
        calls = []

        def record(rt, tok, samples, folder, params):
            calls.append((folder.name, len(samples), params))

        def predictions(rt, tok, out, name, split, rows):
            if split != "dev":
                self.assertEqual(calls[-1][0], run.FINAL)
            return [
                dict(id=r["id"], answer=reference(r) if split == "dev" else "답변 보류")
                for r in rows
            ]

        runtime = MagicMock(REV="test")
        runtime.torch.__version__ = "test"
        runtime.torch.cuda.get_device_name.return_value = "test"
        tokens = v7.read(DATA / "local-tokens.json")
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(sys.modules, {"runtime": runtime}),
            patch.object(run, "inputs", side_effect=lambda: dict(self.data)),
            patch.object(run, "manifest", return_value={"revision": "test"}),
            patch.object(run, "encode_all", return_value=(range(N_TRAIN), tokens)),
            patch.object(v7, "train_variant", side_effect=record),
            patch.object(run, "validate"),
            patch.object(run, "predict", side_effect=predictions),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(temp)
            run.run(out, False)
            run.run(out, True)
            self.assertEqual(calls[:-1], [(k, 12000, v) for k, v in run.GRID.items()])
            self.assertEqual(calls[-1], (run.FINAL, N_TRAIN, (16, 0.0001, 0.05, 1)))
            self.assertEqual(set(v7.read(out / "comparison.json")), {*run.BASELINES, run.FINAL})
            self.assertEqual(len(v7.read(out / "review-blank.json")), 5040)
            self.assertEqual(len(v7.read(out / "v8-changes.json")["still_missed"]), 120)
            (out / "comparison.json").write_text("{}")
            with self.assertRaises(ValueError):
                run.run(out, True)
