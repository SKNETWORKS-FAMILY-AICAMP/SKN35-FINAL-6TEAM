import { describe, expect, it } from "vitest";
import {
  ANSWER_DELAY_MS,
  CONTINUATION_DELAY_MS,
  DEFAULT_DELAY_MS,
  FINAL_DELAY_MS,
  asksQuestion,
  endpointDelay,
  endpointDelayB,
  fixedEndpoint,
  isShortAnswer,
} from "./endpointPolicy";

describe("endpointDelay", () => {
  it.each([
    ["그래픽카드 추천해 주세요", "final"],
    ["노트북이 필요해요", "final"],
    ["이 조합이면 충분합니다", "final"],
    ["예산 안에서 맞춰 줘", "final"],
    ["그럼 그걸로 할게", "final"],
    ["이 조합으로 해", "final"],
    ["이 정도면 될까", "final"],
    ["파워가 부족하지 않을까요?", "final"],
    ["그럼 화이트 케이스로 하자", "final"],
  ])("ends quickly after a finished sentence: %s", (text, rule) => {
    expect(endpointDelay(text)).toEqual({ delayMs: FINAL_DELAY_MS, rule });
  });

  it.each([
    ["예산은 백오십만 원인데 그래픽카드는", "continuation"],
    ["제가요 노트북을", "continuation"],
    ["게임도 하고 영상 편집도 하고", "continuation"],
    ["작업용으로 쓰려면 아무래도 그러니까", "filler"],
    ["그래픽카드는 음", "filler"],
    ["게임할 때 렉이 걸려서", "continuation"],
  ])("waits longer when more is coming: %s", (text, rule) => {
    expect(endpointDelay(text)).toEqual({ delayMs: CONTINUATION_DELAY_MS, rule });
  });

  it.each([
    ["견적서 한 장 보여 주실 견적서", "default"],
    ["이 그래픽카드 재고 없어", "default"],
    ["다음 달이 미래", "default"],
    ["16기가는 꼭 필요", "default"],
    ["좋아요", "short"],
    ["그걸로 할게", "short"],
    ["보고서 순서", "short"],
    ["네", "short"],
  ])("uses the middle value when unsure: %s", (text, rule) => {
    expect(endpointDelay(text)).toEqual({ delayMs: DEFAULT_DELAY_MS, rule });
  });

  it("looks at the last word only and ignores trailing punctuation", () => {
    expect(endpointDelay("제가요, 노트북을요 바꾸고 싶어요...").rule).toBe("final");
    expect(endpointDelay("그래픽카드 추천해 주세요~ ").rule).toBe("final");
    expect(endpointDelay("   ").rule).toBe("short");
  });

  it("can be replaced by a fixed delay", () => {
    expect(fixedEndpoint(1000)("아무 말")).toEqual({ delayMs: 1000, rule: "default" });
  });
});

describe("B4 의 짧은 답", () => {
  it.each(["네", "예.", "응", "네 맞아요", "네, 맞습니다", "아니요", "아뇨", "괜찮아요"])(
    "%s 는 예·아니요 답이다",
    (text) => {
      expect(isShortAnswer(text)).toBe(true);
    },
  );

  it.each([
    "두 번째요",
    "두번째",
    "1번이요",
    "3 번",
    "첫 번째 거요",
    "마지막 거요",
    "둘 다요",
    "네, 두 번째요",
  ])("%s 는 보기 고르기 답이다", (text) => {
    expect(isShortAnswer(text)).toBe(true);
  });

  it.each([
    "",
    "아니",
    "그래",
    "네 그런데",
    "두 번째 모델 가격이 얼마예요",
    "노트북 추천해 줘",
    "네 그리고 하나 더",
  ])("%s 는 짧은 답이 아니다", (text) => {
    expect(isShortAnswer(text)).toBe(false);
  });

  it("상담원 말이 질문으로 끝났는지 마지막 문장으로 본다", () => {
    expect(asksQuestion(["이 모델로 견적을 낼까요?"])).toBe(true);
    expect(asksQuestion(["RTX 5080 말씀이세요"])).toBe(true);
    expect(asksQuestion(["어느 쪽인지 첫 번째, 두 번째처럼 말씀해 주세요."])).toBe(true);
    expect(asksQuestion(["어떤 용도로 쓰실 건가요"])).toBe(true);
    expect(asksQuestion(["괜찮으신가요"])).toBe(true);
    expect(asksQuestion(["원하시는 쪽을 골라주세요"])).toBe(true);
    // 단정문과 답을 청하지 않는 부탁은 질문이 아닙니다.
    expect(asksQuestion(["구매 전에 판매가를 확인해 주세요."])).toBe(false);
    expect(asksQuestion(["가격은 매일 올라가요."])).toBe(false);
    expect(asksQuestion(["두 제품은 성능 차이가 크게 나요."])).toBe(false);
    expect(asksQuestion(["자세한 사양은 화면을 참고하세요."])).toBe(false);
    expect(asksQuestion(["질문이 있으신가요?", "자세한 내용은 화면에 적어 드렸어요."])).toBe(false);
    expect(asksQuestion(["추천 조합을 화면에 띄웠습니다."])).toBe(false);
    expect(asksQuestion([])).toBe(false);
  });

  it("질문 뒤의 짧은 답만 바로 받고, 나머지는 기본 규칙과 같다", () => {
    const asked = { listening: true, askedQuestion: true };
    expect(endpointDelayB("네", asked)).toEqual({ delayMs: ANSWER_DELAY_MS, rule: "answer" });
    expect(endpointDelayB("두 번째요", asked)).toEqual({
      delayMs: ANSWER_DELAY_MS,
      rule: "answer",
    });
    expect(endpointDelayB("네", {})).toEqual(endpointDelay("네"));
    expect(endpointDelayB("네", { listening: true, askedQuestion: false })).toEqual(
      endpointDelay("네"),
    );
    for (const text of ["그래픽카드 추천해 주세요", "게임도 하는데", "음", "RTX 4070", "얼마예요"])
      expect(endpointDelayB(text, asked)).toEqual(endpointDelay(text));
  });

  it("답을 기다리며 듣는 말에는 B4 도 기본 규칙을 쓴다", () => {
    for (const text of ["네", "노트북을", "그런데"])
      expect(endpointDelayB(text, { listening: false, askedQuestion: true })).toEqual(
        endpointDelay(text),
      );
  });

  it("접속 부사나 '-데'로 끝나면 이어질 말로 본다(B4 만)", () => {
    for (const text of ["그런데", "네 그런데", "하지만", "게임용으로 쓸 건데", "다 좋은데"])
      expect(endpointDelayB(text, { listening: true })).toEqual({
        delayMs: CONTINUATION_DELAY_MS,
        rule: "continuation",
      });
    expect(endpointDelayB("그건 좀 비싼데요", { listening: true }).rule).toBe("final");
  });

  it("짧은 말이라도 조사나 연결어미로 끝나면 이어질 말로 본다(기본 규칙은 짧은 말로 둔다)", () => {
    for (const text of ["노트북을", "가격은", "게임도", "맞는데"]) {
      expect(endpointDelay(text).rule).toBe("short");
      expect(endpointDelayB(text, { listening: true })).toEqual({
        delayMs: CONTINUATION_DELAY_MS,
        rule: "continuation",
      });
    }
    expect(endpointDelayB("이거요", { listening: true }).rule).toBe("short");
  });

  it("기본 규칙(A)은 앞뒤 사정을 보지 않는다", () => {
    expect(endpointDelay("네", { askedQuestion: true })).toEqual(endpointDelay("네"));
  });
});
