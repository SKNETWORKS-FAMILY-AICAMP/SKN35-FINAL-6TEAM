import { describe, expect, it, vi } from "vitest";
import {
  acceptRecommendation,
  delegatesBuild,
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
    ["네가 추천해 준 CPU로 골라줘", "AMD Ryzen 7"],
    ["추천해 주는 CPU로 선택하자", "AMD Ryzen 7"],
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
  it("부품을 지정하지 않은 추천 요청은 상담에 전달하고 CPU를 지정하면 그 부품을 선택한다", () => {
    const choose = vi.fn((name: string) => name);
    const run = (text: string) =>
      chooseShown(
        text,
        shown,
        (x) => x,
        choose,
        "CPU",
        (x) => x === shown[0],
        true,
      );
    expect(run("너가 추천해주는걸로 해줘")).toBeUndefined();
    expect(choose).not.toHaveBeenCalled();
    expect(run("추천해 주는 CPU로 해줘")).toBe(shown[0]);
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

it.each([
  "AI가 추천한 걸로 고르자.",
  "네가 추천해 준 구성으로 골라 주세요",
  "니가 추천해준걸로 골라줘",
  "추천해 준 것으로 고를게요",
  "추천한 조합으로 하자",
  "AI가 추천해주는걸로 선택하자",
  "추천해 주는 구성으로 고르자",
  "추천한 구성으로 선택할게요",
  "추천하는 조합으로 진행하자",
])("추천 선택 요청 %s는 제품명 검색이나 구매 승인으로 넘어가지 않는다", (utterance) => {
  const text = commandText(utterance);
  expect(acceptRecommendation.test(text)).toBe(true);
  expect(chooseShown(text, [], String, () => "", "CPU")).toBeUndefined();
  expect(approval.test(text) || payment.test(text)).toBe(false);
});

it.each([
  "추천한 걸로 고르지 마",
  "추천한 걸로 골라도 돼?",
  "추천한 걸로 골라주면 얼마야?",
  "추천해 주는 걸로 선택하지 마",
  "추천해 주는 걸로 선택하자고 한 거야?",
  "부품을 추천해 줘",
])("%s는 추천을 수락하지 않는다", (text) =>
  expect(acceptRecommendation.test(commandText(text))).toBe(false),
);

it("부품 선택의 위임은 견적 확인이나 결제로 확대하지 않는다", () => {
  for (const text of [
    "뭐 없어 나머지는다 너가 알아서 해줘 나 이런거 잘 몰라",
    "그것도 다 알아서 맞춰서 해줘",
  ]) {
    expect(delegatesBuild(text)).toBe(true);
    expect(approval.test(text) || payment.test(text)).toBe(false);
  }
  for (const text of ["어어 그래", "알아서 결제해줘", "알아서 하지 마", "알아서 해줘도 돼?"])
    expect(delegatesBuild(text)).toBe(false);
});
