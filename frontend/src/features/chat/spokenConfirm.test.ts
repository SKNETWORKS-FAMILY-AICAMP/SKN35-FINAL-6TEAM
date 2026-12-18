import { describe, expect, it } from "vitest";
import { splitSentences } from "./sentenceSplitter";
import { FIXED_PHRASES } from "./useVoiceConsultation";
import {
  SPOKEN_CONFIRM_TEXTS,
  SPOKEN_CONFIRM_TTL_MS,
  awaitingSpokenConfirm,
  confirmQuestion,
  readConfirmAnswer,
  settleSpokenConfirm,
  spokenConfirmKind,
  type SpokenConfirm,
} from "./spokenConfirm";

const scope = {};
const pay: SpokenConfirm = { command: "결제할게", kind: "payment", scope, askedAt: 1_000 };
const save: SpokenConfirm = { command: "견적 저장해 줘", kind: "approval", scope, askedAt: 1_000 };
const at = (text: string, extra: Partial<{ chip: boolean; now: number; scope: object }> = {}) => ({
  text,
  chip: false,
  now: 2_000,
  scope,
  ...extra,
});

describe("말로 한 승인과 결제를 한 번 더 묻는다", () => {
  it("화면이 실행하는 승인·결제 명령만 묻는다", () => {
    expect(spokenConfirmKind("결제할게")).toBe("payment");
    expect(spokenConfirmKind("이 금액으로 결제해 줘.")).toBe("payment");
    expect(spokenConfirmKind("이 견적 승인할게")).toBe("approval");
    expect(spokenConfirmKind("견적 저장해 줘")).toBe("approval");
    expect(spokenConfirmKind("결제하지 마")).toBeNull();
    expect(spokenConfirmKind("결제할까?")).toBeNull();
    expect(spokenConfirmKind("조건에 동의할게")).toBeNull();
    expect(spokenConfirmKind("그래픽카드 바꿔 줘")).toBeNull();
  });

  it("질문은 말한 동작을 그대로 묻는다", () => {
    expect(confirmQuestion("payment", "결제할게")).toBe("정말 이 견적으로 결제할까요?");
    expect(confirmQuestion("approval", "견적 저장해 줘")).toBe("정말 이 견적을 저장할까요?");
    expect(confirmQuestion("approval", "확정할게")).toBe("정말 이 견적을 확정할까요?");
    expect(confirmQuestion("approval", "이 견적 승인할게")).toBe("정말 이 견적을 승인할까요?");
  });

  it("읽는 문장에는 답 낱말이 없다(되돌아온 스피커 소리가 답으로 잡히지 않게)", () => {
    expect(SPOKEN_CONFIRM_TEXTS).toHaveLength(16);
    for (const text of SPOKEN_CONFIRM_TEXTS) {
      expect(text).not.toMatch(/네|예|응|그래|맞아|좋아|오케이/);
      expect(readConfirmAnswer(text, "payment")).not.toBe("yes");
      expect(readConfirmAnswer(text, "approval")).not.toBe("yes");
    }
  });

  it("엔진이 읽는 고정 문장과 그 끝 낱말은 승낙이 아니다(되돌아온 스피커 소리가 확인을 풀지 않게)", () => {
    const lines = [...FIXED_PHRASES, ...SPOKEN_CONFIRM_TEXTS].flatMap((text) =>
      splitSentences(text),
    );
    for (const line of lines) {
      const last =
        line
          .replace(/[.,!?~]/g, "")
          .trim()
          .split(/\s+/)
          .pop() ?? "";
      for (const kind of ["payment", "approval"] as const) {
        expect(readConfirmAnswer(line, kind), line).not.toBe("yes");
        expect(readConfirmAnswer(last, kind), last).not.toBe("yes");
      }
    }
  });

  it.each([
    "네",
    "네.",
    "네~",
    "넵",
    "예",
    "응",
    "네네",
    "그래",
    "맞아요",
    "좋아요",
    "OK",
    "네, 결제해 주세요",
    "응 결제해",
    "네 그럼 결제할게요",
    "진행해 주세요",
    "그렇게 해 주세요",
    "결제할게요",
    "이 견적으로 결제할게요",
    "네 결제해줘요",
    "어 결제해",
    "네 결제 진행해 주세요",
    "네 그렇게 해요",
    "그렇게 해 줘요",
    "네 부탁해요",
    "네 결제하기",
    "네 결제",
    "결제해 주세요 네",
    "내",
    "녜",
  ])("결제 확인에 '%s'는 승낙이다", (text) => {
    expect(readConfirmAnswer(text, "payment")).toBe("yes");
  });

  it.each([
    "아니요",
    "아뇨",
    "네 아니요",
    "잠깐만요",
    "잠시만요",
    "괜찮아요",
    "취소해 줘",
    "하지 마세요",
    "안 할래요",
    "결제하지 마",
    "나중에 할게요",
    "그만",
    "그만 읽어 주세요",
    "멈춰",
    "조용히 해 줘",
    "아직이요",
    "다음에 할게요",
    "필요 없어요",
    "네 잠시만요",
  ])("결제 확인에 '%s'는 거절이다", (text) => {
    expect(readConfirmAnswer(text, "payment")).toBe("no");
  });

  it.each([
    "네?",
    "결제할까요",
    "그래픽카드 바꿔 줘",
    "승인할게",
    "음",
    "어",
    "결제",
    "진행",
    "고마워요",
    "네 알겠어요",
    "알겠어요",
    "네 확인할게요",
    "얼마예요",
    "",
  ])("결제 확인에 '%s'는 답이 아니다", (text) => {
    expect(readConfirmAnswer(text, "payment")).toBe("other");
  });

  it("승인 확인에는 승인 쪽 동사만 승낙으로 본다", () => {
    expect(readConfirmAnswer("네 저장해 주세요", "approval")).toBe("yes");
    expect(readConfirmAnswer("견적 저장해 줘", "approval")).toBe("yes");
    expect(readConfirmAnswer("결제할게", "approval")).toBe("other");
    expect(readConfirmAnswer("네 결제해 주세요", "approval")).toBe("other");
  });

  it("분명한 승낙이면 물을 때 받은 명령을 실행한다", () => {
    expect(settleSpokenConfirm(pay, at("네"))).toEqual({ type: "run", command: "결제할게" });
    expect(settleSpokenConfirm(save, at("네"))).toEqual({
      type: "run",
      command: "견적 저장해 줘",
    });
  });

  it("거절하면 실행하지 않고 그렇게 답한다", () => {
    expect(settleSpokenConfirm(pay, at("아니요"))).toEqual({
      type: "reply",
      text: "결제하지 않았어요. 결제하려면 다시 말씀해 주세요.",
    });
    expect(settleSpokenConfirm(save, at("잠깐만요"))).toEqual({
      type: "reply",
      text: "저장하지 않았어요. 저장하려면 다시 말씀해 주세요.",
    });
  });

  it("시간이 지났거나 화면이 바뀌었으면 '네'로도 실행하지 않는다", () => {
    expect(settleSpokenConfirm(pay, at("네", { now: 1_000 + SPOKEN_CONFIRM_TTL_MS }))).toEqual({
      type: "run",
      command: "결제할게",
    });
    expect(settleSpokenConfirm(pay, at("네", { now: 1_001 + SPOKEN_CONFIRM_TTL_MS }))).toEqual({
      type: "reply",
      text: "확인 시간이 지나 결제하지 않았어요. 결제하려면 다시 말씀해 주세요.",
    });
    expect(settleSpokenConfirm(pay, at("네", { scope: {} }))).toEqual({
      type: "reply",
      text: "화면이 바뀌어 결제하지 않았어요. 지금 견적을 확인하고 다시 말씀해 주세요.",
    });
  });

  it("물은 뒤 시간이 지나기 전까지만 답을 기다린다(음성 엔진이 짧은 말을 답으로 보내는 동안)", () => {
    expect(awaitingSpokenConfirm(null, 2_000)).toBe(false);
    expect(awaitingSpokenConfirm(pay, 2_000)).toBe(true);
    expect(awaitingSpokenConfirm(pay, 1_000 + SPOKEN_CONFIRM_TTL_MS)).toBe(true);
    expect(awaitingSpokenConfirm(pay, 1_001 + SPOKEN_CONFIRM_TTL_MS)).toBe(false);
  });

  it("다른 말, 선택지, 기다리는 확인이 없을 때는 평소처럼 처리한다", () => {
    expect(settleSpokenConfirm(pay, at("그래픽카드 바꿔 줘"))).toEqual({ type: "none" });
    expect(settleSpokenConfirm(pay, at("네", { chip: true }))).toEqual({ type: "none" });
    expect(settleSpokenConfirm(null, at("네"))).toEqual({ type: "none" });
  });
});
