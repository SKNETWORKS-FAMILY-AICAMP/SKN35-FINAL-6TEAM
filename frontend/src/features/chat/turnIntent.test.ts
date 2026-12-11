import { describe, expect, it } from "vitest";
import { compactSpeech, onlyReaction, turnIntent } from "./turnIntent";

describe("짧은 말 판정", () => {
  it("띄어쓰기와 문장 부호를 지운 꼴로 견준다", () => {
    expect(compactSpeech(" 다시 말해 줘요? ")).toBe("다시말해줘요");
    expect(turnIntent("네, 네.")).toBe("backchannel");
    expect(turnIntent("다시 한 번 말씀해 주세요.")).toBe("repeat");
  });

  it.each([
    ["음", "backchannel"],
    ["아 네", "backchannel"],
    ["그렇군요", "backchannel"],
    ["알겠어요", "backchannel"],
    ["취소", "cancel"],
    ["취소해 주세요", "cancel"],
    ["아니에요, 됐어요", "cancel"],
    ["그만", "stop"],
    ["그만 읽어 줘", "stop"],
    ["잠깐만요", "stop"],
    ["다시 말해 줘", "repeat"],
    ["뭐라고요?", "repeat"],
    ["한 번 더 읽어 주세요", "repeat"],
    ["고마워요", "thanks"],
    ["감사합니다", "thanks"],
    ["수고하세요", "thanks"],
    // 앞의 군말, 되풀이, 맞장구끼리 이어진 말
    ["어 네", "backchannel"],
    ["음 네", "backchannel"],
    ["네네네네", "backchannel"],
    ["네 알겠습니다", "backchannel"],
    ["아 그렇구나", "backchannel"],
    ["잠시만요", "stop"],
    ["아니 취소", "cancel"],
    ["아뇨, 취소할게요", "cancel"],
    ["취소 취소", "cancel"],
    ["취소취소", "cancel"],
    ["그만 그만", "stop"],
    ["음 그만 읽어 줘", "stop"],
    ["네 취소", "cancel"],
    ["네 그만 읽어 줘", "stop"],
    ["아니 아니 취소", "cancel"],
    ["잠깐만 취소", "cancel"],
    ["그만 취소해 줘", "cancel"],
    ["다시 말해 줘 다시 말해 줘", "repeat"],
    ["아니 다시 말해 줘", "repeat"],
    ["네 다시 말해 주세요", "repeat"],
  ] as const)("%s 는 %s", (text, intent) => {
    expect(turnIntent(text)).toBe(intent);
  });

  it.each([
    "",
    "네, 5070 Ti로 해 주세요",
    "네 감사합니다",
    "취소 정책 알려 줘",
    "견적 취소해 줘",
    "그만한 가격이면 괜찮아요",
    "다시 골라 줘",
    "다시",
    "CPU 다시 고를래",
    "고마워요 그럼 메모리는요",
    "괜찮아요",
    "좋아요 그걸로 할게요",
    "아니",
    "아니 그거 말고 사무용으로",
    "음 그래픽카드는요",
    "아니요",
    "아니 고마워요",
    "아니 다시 골라 줘",
    "음 취소 정책 알려 줘",
    "그만 보고 싶어요",
    "네 그래픽카드요",
  ])("다른 말이 붙거나 뜻이 갈리는 말은 고르지 않는다: %s", (text) => {
    expect(turnIntent(text)).toBeNull();
  });

  it("맞장구, 인사, 아니라는 말만으로 된 말을 따로 가린다(답을 기다리는 동안에만 넘긴다)", () => {
    expect(turnIntent("네 감사합니다")).toBeNull();
    expect(onlyReaction("네 감사합니다")).toBe(true);
    expect(onlyReaction("아 네, 고마워요")).toBe(true);
    expect(onlyReaction("아니요")).toBe(true);
    expect(onlyReaction("네 아니요")).toBe(true);
    expect(onlyReaction("아니 그거 말고")).toBe(false);
    expect(onlyReaction("네 그럼 메모리는요")).toBe(false);
    expect(onlyReaction("")).toBe(false);
  });
});
