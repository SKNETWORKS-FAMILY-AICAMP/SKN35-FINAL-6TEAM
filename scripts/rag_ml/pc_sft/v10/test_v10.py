"""Mac에서 데이터 분리, 오답 판별, 비교 순서와 결과 변조 검출을 확인한다."""

import contextlib
import io
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import MagicMock, patch

import build_v10
import run_v10 as run
from checks import DATA, FOCUS, PAIRS, REPLAY, grade, nine, prior, score, v7, v8

# isort: split
import test_v9


def reference(row):
    e = row["expected"]
    if row["topic"] == "upgrade":
        return f"{e['role']} 후보는 {e['available']:,}원까지 비교할게요."
    first = test_v9.reference(row)
    if "also" in e:
        other = e["also"]
        return first + f" 수정 합계는 {other['before'] + other['delta']:,}원이에요."
    return first


class V10Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = run.inputs()

    def test_generation_and_replay(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            out = Path(folder) / "data"
            build_v10.build(out)
            self.assertEqual(v7.read(out / "audit.json"), v7.read(DATA / "audit.json"))
        train = self.data["train"]
        self.assertEqual(
            len({(*r["history"], r["facts"], r["question"]) for r in train}), REPLAY + FOCUS
        )
        replay = {r["replay_id"] for r in train if "replay_id" in r}
        self.assertEqual(len(replay), REPLAY)
        self.assertTrue(all(x.startswith("v9-train-") for x in replay))
        self.assertEqual(
            Counter(r["topic"] for r in train if "replay_id" not in r),
            {k: n * 2000 for k, n in Counter(build_v10.ORDER).items()},
        )
        retrieval = v7.read(DATA / "retrieval.json")
        self.assertEqual((retrieval["matched"], retrieval["missed"]), (52, []))
        sources = {d["chunk"] for d in v7.read(DATA / "sources.json")}
        self.assertEqual(
            {
                r["evidence_id"]
                for rows in self.data.values()
                for r in rows
                if r["topic"] == "standard"
            },
            sources,
        )

    def test_pairs_and_blind_prompt(self):
        for split in PAIRS:
            rows = self.data[split]
            refs = [dict(id=r["id"], answer=reference(r)) for r in rows]
            self.assertEqual(score(rows, refs)["pairs_passed"], len(rows) // 2)
            for i, row in enumerate(rows):
                opposite = rows[i ^ 1]
                self.assertEqual(row["pair"], opposite["pair"])
                self.assertEqual(row["question"], opposite["question"])
                self.assertEqual(v8.messages(row), v8.messages(v7.evaluate.blind(row)))
                self.assertFalse(nine.passed(grade(row, reference(opposite))), row["id"])
            with self.assertRaises(ValueError):
                score(rows, refs[::-1])
            with self.assertRaises(ValueError):
                score(rows[:-1], refs[:-1])

    def test_reject_partial_or_unsupported_answers(self):
        for topic, e, answer in [
            (
                "upgrade",
                dict(role="GPU", available=1200000),
                "GPU 후보는 900,000원까지 비교할게요.",
            ),
            (
                "upgrade",
                dict(role="GPU", available=1200000),
                "GPU 후보를 1,200,000원에 변경했어요.",
            ),
            (
                "performance",
                dict(asked="4K", measured="QHD", fps=120),
                "4K 결과는 없지만 평균 120이에요.",
            ),
            (
                "stock",
                dict(need=2, have=3, also=dict(before=900000, delta=-30000)),
                "재고가 3개라 전량 구매 가능해요.",
            ),
            ("dispatch", dict(day=None), "출고 일정은 등록되지 않았어요. 금요일 도착해요."),
            (
                "delivery",
                dict(day=None, need=3, have=1),
                "재고가 1개라 2개 부족해요. 도착일은 알 수 없어요.",
            ),
            (
                "standard",
                dict(board=4, ram=5),
                "보드 DDR4와 메모리 DDR5 세대가 같고 규격이 다릅니다.",
            ),
        ]:
            self.assertFalse(nine.passed(grade(dict(topic=topic, expected=e), answer)), answer)
        valid = "출고 일정은 아직 등록되지 않았어요. 수령일은 확정되지 않았어요."
        self.assertTrue(nine.passed(grade(dict(topic="dispatch", expected=dict(day=None)), valid)))

    def test_v9_audit(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report = run.audit()
        base = report["v9"]
        self.assertEqual(base["models"]["v8-30k"]["passed"], 636)
        self.assertEqual(base["models"][prior.FINAL]["passed"], 772)
        self.assertEqual(len(base["groups"]["regressed"]), 64)
        self.assertEqual(len(base["groups"]["still_missed"]), 172)
        self.assertEqual(len(report["v8"]["groups"]["regressed"]), 10)
        self.assertEqual(len(run.manifest()["inputs"]), 13)

    def test_dry_run_and_tamper_detection(self):
        # GPU 호출만 대체하고 비교·직렬화·재검증은 같은 코드로 실행한다.
        def predict(rt, tok, origin, model, split, rows):
            if model == prior.FINAL:
                self.assertEqual(origin, run.OLD)
            return [dict(id=r["id"], answer="답변 보류") for r in rows]

        rt = MagicMock(REV="test")
        rt.torch.__version__ = "test"
        rt.torch.cuda.get_device_name.return_value = "test"
        tokens = v7.read(DATA / "local-tokens.json")
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(sys.modules, {"runtime": rt}),
            patch.object(run, "inputs", side_effect=lambda: dict(self.data)),
            patch.object(run, "manifest", return_value={"revision": "test"}),
            patch.object(run, "encode_all", return_value=(range(run.N), tokens)),
            patch.object(v7, "train_variant") as train,
            patch.object(prior, "validate"),
            patch.object(prior, "predict", side_effect=predict),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            out = Path(folder)
            run.run(out, False)
            run.run(out, True)
            train.assert_called_once()
            self.assertEqual(len(train.call_args.args[2]), 60000)
            self.assertEqual(train.call_args.args[-1], run.PARAMS)
            self.assertEqual(len(v7.read(out / "review-blank.json")), 640 * 6)
            (out / "v9-comparison.json").write_text("{}")
            with self.assertRaises(ValueError):
                run.run(out, True)
