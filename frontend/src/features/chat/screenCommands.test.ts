import { describe, expect, it, vi } from "vitest";
import {
  acceptRecommendation,
  approval,
  chooseShown,
  commandText,
  consent,
  payment,
} from "./screenCommands";

describe("현재 화면의 선택과 동의", () => {
  const shown = ["AMD Ryzen 7", "AMD Ryzen 5"];
  it.each([
    ["두 번째 CPU로 하자", "AMD Ryzen 5"],
    ["1번 선택할게", "AMD Ryzen 7"],
    ["두 번째 CPU", "AMD Ryzen 5"],
    ["첫 번째요", "AMD Ryzen 7"],
    ["Ryzen 5", "AMD Ryzen 5"],
    ["Ryzen 5 고를게요", "AMD Ryzen 5"],
    ["Ryzen 5 고르자", "AMD Ryzen 5"],
    ["추천한 부품으로 하자", "AMD Ryzen 7"],
  ])("%s", (text, expected) => {
    const choose = vi.fn((name: string) => name);
    expect(
      chooseShown(
        text,
        shown,
        (x) => x,
        choose,
        "CPU",
        (x) => x === shown[0],
      ),
    ).toBe(expected);
    expect(choose).toHaveBeenCalledExactlyOnceWith(expected);
  });
  it.each([
    "2번 메인보드로 하자",
    "AMD로 하자",
    "3번 선택할게",
    "1번 말고 2번으로 하자",
    "1번과 2번 비교해줘",
  ])("%s는 한 제품을 확정하지 않는다", (text) => {
    const choose = vi.fn();
    chooseShown(text, shown, (x) => x, choose, "CPU");
    expect(choose).not.toHaveBeenCalled();
  });
  it.each([
    "결제하면 얼마야?",
    "아직 결제하지 마",
    "승인 말고 비교해줘",
    "결제할게 취소",
    "‘승인할게’라고 하면 돼?",
    "결제할게?",
    "확인",
    "견적 확인",
    "동의하지 않아요",
  ])("%s는 동의가 아니다", (text) => {
    expect([approval, consent, payment].some((rule) => rule.test(commandText(text)))).toBe(false);
  });
});

it("추천 구성 수락과 견적 저장은 명시적인 요청에만 반응한다", () => {
  expect(acceptRecommendation.test("네가 추천해 준 걸로 가자")).toBe(true);
  expect(acceptRecommendation.test("추천한 걸로 가자")).toBe(true);
  expect(acceptRecommendation.test("추천한 걸로 가자고 하면 돼?")).toBe(false);
  expect(approval.test("이 견적 저장해 줘")).toBe(true);
  expect(approval.test("이 견적 저장하지 마")).toBe(false);
});
