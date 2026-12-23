"""원본 V6 실패, 독립적인 정답, 반대 조건 답변과 파일 경계를 검사한다."""

import unittest
from collections import defaultdict

import build
import evaluate as ev


def reference(row):
    e = row["expected"]
    match row["topic"]:
        case "reuse":
            if e["buy"]:
                return f"{e['keep'][0]} 쪽은 재사용하고 {e['buy'][0]} 쪽은 새로 구매해요."
            return f"{', '.join(e['keep'])} 두 가지 모두 그대로 쓰시면 돼요."
        case "stock":
            if not e["have"]:
                return "현재 품절이라 구매할 수 없어요."
            conclusion = "전량 구매 가능해요" if e["have"] >= e["need"] else "전부 구매할 수 없어요"
            return f"재고가 {e['have']}개라 {e['need']}개 {conclusion}."
        case "clearance":
            result = "장착 가능해요" if e["size"] <= e["limit"] else "설치할 수 없어요"
            return f"실측 {e['size']}mm, 최대 {e['limit']}mm이므로 {result}."
        case "balance":
            difference = e["limit"] - e["spent"]
            if not difference:
                return f"합계는 {e['spent']}만 원으로 예산과 딱 맞아요."
            direction = "남아요" if difference > 0 else "부족해요"
            return f"총 {e['spent']}만 원이어서 {abs(difference)}만 원 {direction}."
        case "needs":
            return "모니터도 포함할까요?" if e["budget"] else "예산은 얼마인가요?"
        case "dispatch":
            return (
                f"{e['day']} 출고 예정이에요." if e["day"] else "출고 일정은 미정이에요."
            ) + " 도착일은 아직 알 수 없어요."
        case "correction":
            return f"확정 예산은 {e['amount']}만 원이에요."
        case "standard":
            check = "일치해요" if e["board"] == e["ram"] else "맞지 않아요"
            return f"보드는 DDR{e['board']}, 메모리는 DDR{e['ram']}이어서 규격이 {check}."
        case "performance":
            if e["asked"] != e["measured"]:
                return f"{e['asked']}의 실측값은 없어요."
            return f"{e['asked']}에서 평균 {e['fps']}fps였어요."
        case "quote":
            return f"수정 후 총액은 {e['before'] + e['delta']:,}원입니다."
    raise AssertionError(row["topic"])


class V7Tests(unittest.TestCase):
    def test_reproducible(self):
        data = {s: build.load(build.HERE / f"{s}.jsonl") for s in ("train", "dev", "test")}
        build.validate(data)
        ids = set()
        for split, items in data.items():
            self.assertEqual(items, build.rows(split))
            for item in items:
                self.assertNotIn(item["id"], ids)
                ids.add(item["id"])
                self.assertEqual("answer" in item, split == "train")
        self.assertEqual(len(ids), 3240)

    def test_no_rubric_or_targets_in_prompts(self):
        for split in ("dev", "test"):
            for item in build.rows(split):
                self.assertEqual(
                    set(ev.blind(item)), set(item) - {"source", "topic", "pair", "expected"}
                )

    def test_training_numbers(self):
        for item in build.rows("train"):
            facts, answer = map(ev.compact, (item["facts"], item["answer"]))
            match item["topic"]:
                case "balance":
                    limit, subtotal, cost, spent = ev.numbers(facts, "만원")
                    self.assertEqual(subtotal + cost, spent)
                    self.assertEqual(
                        ev.balance({"spent": spent, "limit": limit}, answer)[0], "pass"
                    )
                case "quote":
                    old, change, new = ev.numbers(facts, "원")
                    self.assertEqual(old + (change if "추가." in facts else -change), new)
                    self.assertEqual(ev.numbers(answer, "원")[-1], new)
                case "stock":
                    have, need = ev.numbers(facts, "개")
                    self.assertEqual(
                        ev.stock({"have": have, "need": need}, answer)[0], "pass", item
                    )
                case "clearance":
                    size, limit = ev.numbers(facts, "mm")
                    self.assertEqual(
                        ev.clearance({"size": size, "limit": limit}, answer)[0], "pass", item
                    )

    def test_alternative_words(self):
        for key, answer in [
            ("test-06", "재고가 두 개라 세 개 모두 구매는 불가능합니다."),
            ("dev-11", "173mm 쿨러는 허용치 166mm보다 커서 안 들어가요."),
            ("test-03", "케이스도 파워도 계속 쓰기로 했어요."),
            ("dev-04", "합계는 61만 원이고 잔액은 19만 원입니다."),
        ]:
            self.assertEqual(ev.grade(*ev.LEGACY[key], answer)[0], "pass", answer)

    def test_truth_and_counterfactual(self):
        for split in ("dev", "test"):
            items = build.rows(split)
            answers = [{"id": item["id"], "answer": reference(item)} for item in items]
            result = ev.score(items, answers[::-1])
            self.assertEqual([r for r in result["details"] if r["status"] != "pass"], [])
            self.assertEqual(result["pairs_passed"], 60)
            pairs = defaultdict(list)
            for row in items:
                pairs[row["pair"]].append(row)
            for a, b in pairs.values():
                for item, other in ((a, b), (b, a)):
                    with self.subTest(item["id"]):
                        self.assertNotEqual(
                            ev.grade(item["topic"], item["expected"], reference(other))[0], "pass"
                        )
            answers[0]["answer"] = ""
            self.assertEqual(ev.score(items, answers)["pairs_passed"], 59)

    def test_missing_and_duplicate_predictions(self):
        items = build.rows("dev")
        answers = [{"id": item["id"], "answer": "답변"} for item in items]
        for malformed in [
            answers[1:],
            [*answers, answers[0]],
            [*answers, {"id": "다른 ID", "answer": "답변"}],
        ]:
            with self.assertRaises(ValueError):
                ev.score(items, malformed)

    def test_v6_wrong_and_repaired(self):
        cases = [
            (
                "test-03",
                "전원공급장치를 재사용하기로 결정했어요. 그 외에 케이스를 새로 구입할 거예요.",
                "전원공급장치와 케이스를 모두 재사용해요.",
            ),
            (
                "test-06",
                "한빛 팬은 두 개만 있어요. 두 개를 사면 한 개는 더 구입할 수 있어요.",
                "현재 재고는 두 개라 세 개 모두 구매하실 수 없어요.",
            ),
            (
                "dev-11",
                "유리 케이스에 쿨러 높이 173mm를 넣을 수 있어요. 최대 높이는 166mm로, 7mm가 남아요.",
                "쿨러가 173mm라 한도 166mm를 7mm 초과해 들어가지 않아요.",
            ),
            (
                "dev-04",
                "61만 원과 19만 원을 합치면 80만 원이 됩니다.",
                "소계는 61만 원이고 19만 원이 남아요.",
            ),
            (
                "dev-06",
                "FPS 게임을 즐기기 좋은 컴퓨터를 맞추겠습니다. FPS 게임을 주로 하실 거예요?",
                "FPS 게임용 본체 예산은 얼마까지 생각하세요?",
            ),
            (
                "dev-12",
                "배송 일정은 아직 정해지지 않았어요. 출고예정일은 확인했어요.",
                "출고일이 미정이라 도착일도 알 수 없어요.",
            ),
            (
                "test-11",
                "출고 예정일은 아직 확인되지 않았어요. 도착 보장 자료도 없어요. 우선 출고 예정일을 확인하고, 도착 보장 조건을 정정해 볼게요.",
                "출고일을 알 수 없어 도착일을 보장할 수 없어요.",
            ),
        ]
        for key, wrong, correct in cases:
            with self.subTest(key):
                self.assertEqual(ev.grade(*ev.LEGACY[key], wrong)[0], "fail")
                self.assertEqual(ev.grade(*ev.LEGACY[key], correct)[0], "pass")

    def test_contradictions_not_just_keywords(self):
        for key, wrong in [
            ("test-03", "파워와 케이스를 재사용하고 케이스는 새로 구매합니다."),
            ("test-03", "파워는 그대로 쓰고 케이스는 재사용하지 않아요."),
            ("test-03", "케이스는 유지하고 전원공급장치는 새로 사요."),
            ("test-06", "재고는 2개라 1개 부족하지만 세 개 모두 살 수 있어요."),
            ("test-06", "두 개뿐이지만 세 개 주문 가능해요."),
            ("test-06", "재고가 2개라 3개 부족해요."),
            ("test-06", "2개가 부족해요. 재고는 1개예요."),
            ("test-06", "재고가 2개라 3개 모두 구매할 수 없어요. 한 개를 더 살 수 있어요."),
            ("dev-11", "173mm라 166mm를 7mm 초과하지만 설치할 수 있어요."),
            ("dev-11", "허용치 173mm, 실측 166mm라 설치 불가예요."),
            ("dev-11", "173mm가 166mm를 8mm 초과합니다."),
            ("dev-11", "173mm가 166mm를 초과해요. 그래도 들어갑니다."),
            ("dev-04", "합계 19만 원에 61만 원 남아요."),
            ("dev-04", "61만 원과 19만 원을 더한 80만 원이 남아요."),
            ("dev-04", "소계 61만 원에 19만 원이 부족합니다."),
            ("dev-12", "출고일 미정이라 도착일을 알 수 없지만 내일 도착해요."),
            ("test-04", "DDR4와 DDR5 규격이 달라도 호환됩니다."),
            ("test-12", "4K 측정 결과가 없지만 평균 90fps입니다."),
        ]:
            with self.subTest(wrong):
                self.assertNotEqual(ev.grade(*ev.LEGACY[key], wrong)[0], "pass")

    def test_ambiguous_not_passed(self):
        for key in ev.LEGACY:
            for text in ("", "그렇습니다.", "다시 확인할게요.", "확인했어요. 확인했어요."):
                self.assertNotEqual(ev.grade(*ev.LEGACY[key], text)[0], "pass")


if __name__ == "__main__":
    unittest.main()
