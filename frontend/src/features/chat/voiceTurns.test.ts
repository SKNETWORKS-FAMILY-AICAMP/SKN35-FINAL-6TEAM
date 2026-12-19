/** 답을 기다리는 동안 듣기, 서버로 보내지 않고 바로 처리하는 짧은 말, 스피커 소리 거르기. */
import { describe, expect, it } from "vitest";
import { endpointDelay } from "./endpointPolicy";
import {
  CANCEL_NOTICE,
  CANCEL_TEXT,
  NOTHING_TO_REPEAT,
  PROGRESS_SENTENCES,
  QUEUE_NOTICE,
  QUEUE_TEXT,
  REPEAT_WAIT_NOTICE,
  SPEECH_OFF_REPEAT,
  THANKS_TEXT,
  createVoiceReducer,
  hears,
  heardWhileWaiting,
  initialVoiceState,
  isWaitListening,
  type VoiceAction,
  type VoiceState,
} from "./voiceState";

const reduce = createVoiceReducer(endpointDelay);
const SENTENCES = ["첫 문장이에요.", "둘째 문장이에요."];

function apply(state: VoiceState, ...actions: VoiceAction[]) {
  return actions.reduce(reduce, state);
}

function ready(speech = true) {
  return apply(
    initialVoiceState(),
    { type: "mic", enabled: true },
    { type: "speech", enabled: speech },
  );
}

function heard(state: VoiceState, text: string, interim = "", now = 100) {
  return apply(state, {
    type: "result",
    recognitionId: state.recognitionId,
    finalText: text,
    interimText: interim,
    now,
  });
}

/** 말이 끝났다고 판정합니다. echo 는 훅이 방금 읽은 문장과 견준 결과입니다. */
function end(state: VoiceState, echo = false) {
  return apply(state, {
    type: "silence",
    recognitionId: state.recognitionId,
    deadline: state.silenceAt ?? 0,
    now: state.silenceAt ?? 0,
    echo,
  });
}

function say(state: VoiceState, text: string, echo = false) {
  return end(heard(state, text), echo);
}

/** 화면이 말로 한 결제·승인을 다시 묻고 답을 기다리는 동안 이 말을 듣고 말이 끝났다고 판정합니다. */
function answerConfirm(state: VoiceState, text: string) {
  const spoken = heard(state, text);
  return apply(spoken, {
    type: "silence",
    recognitionId: spoken.recognitionId,
    deadline: spoken.silenceAt ?? 0,
    now: spoken.silenceAt ?? 0,
    confirming: true,
  });
}

/** 첫 질문을 보내고 답을 기다리는 상태(즉시 반응은 하지 않음). */
function waiting(speech = true) {
  return say(ready(speech), "그래픽카드 추천해 주세요");
}

/** 첫 질문의 답을 다 읽고 다시 듣는 상태. */
function answered() {
  let state = apply(waiting(), { type: "reply", text: "답", sentences: SENTENCES });
  for (let index = 0; index < SENTENCES.length; index += 1)
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
  return state;
}

describe("답을 기다리는 동안 듣기", () => {
  it("보낸 뒤에도 듣고, 들은 말은 보내는 중 상태로 받는다", () => {
    const state = waiting();
    expect(state).toMatchObject({ phase: "sending", awaitingReply: true, finalText: "" });
    expect(isWaitListening(state)).toBe(true);
    expect(hears(state)).toBe(true);
    const talking = heard(state, "", "취소");
    expect(talking).toMatchObject({ phase: "sending", interimText: "취소" });
    expect(heardWhileWaiting(talking)).toBe(true);
  });

  it("마이크가 꺼져 있으면 기다리는 동안 듣지 않는다", () => {
    const typed = apply(ready(), { type: "mic", enabled: false }, { type: "manual_send" });
    expect(isWaitListening(typed)).toBe(false);
    expect(heard(typed, "취소")).toBe(typed);
  });

  it("맞장구와 인사는 넘기고, 답이 오면 그대로 읽는다", () => {
    for (const text of ["음", "네네", "고마워요"]) {
      const after = say(waiting(), text);
      expect(after).toMatchObject({ phase: "sending", awaitingReply: true, finalText: "" });
      expect(after.request?.text).toBe("그래픽카드 추천해 주세요");
      expect(after.dropped).toBe(1);
      const reply = apply(after, { type: "reply", text: "답", sentences: SENTENCES });
      expect(reply).toMatchObject({ phase: "speaking", speakingText: SENTENCES[0] });
    }
  });

  it("'다시 말해 줘'는 답이 오면 읽겠다고만 알린다", () => {
    const after = say(waiting(), "다시 말해 줘");
    expect(after).toMatchObject({
      phase: "sending",
      notice: REPEAT_WAIT_NOTICE,
      silentReply: false,
    });
  });

  it("'취소'면 짧게 답하고, 온 답은 화면에만 둔 채 다시 듣는다", () => {
    let state = say(waiting(), "취소");
    expect(state).toMatchObject({
      phase: "speaking",
      speakingKind: "ack",
      speakingText: CANCEL_TEXT,
      speakingTurn: null,
      silentReply: true,
      notice: CANCEL_NOTICE,
    });
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    expect(state.phase).toBe("sending");
    expect(isWaitListening(state)).toBe(true);
    state = apply(state, { type: "reply", text: "답", sentences: SENTENCES });
    expect(state).toMatchObject({ phase: "listening", awaitingReply: false, speakingText: "" });
    expect(state.lastReply).toEqual(SENTENCES);
  });

  it("'그만'도 기다리는 동안에는 취소와 같다", () => {
    expect(say(waiting(), "그만해")).toMatchObject({ silentReply: true, notice: CANCEL_NOTICE });
  });

  it("읽기가 꺼져 있으면 취소를 화면 안내로만 알린다", () => {
    const state = say(waiting(false), "취소할게요");
    expect(state).toMatchObject({ phase: "sending", silentReply: true, notice: CANCEL_NOTICE });
  });

  it("새 질문이면 앞 답은 읽지 않고, 답이 오는 대로 그 질문을 보낸다", () => {
    let state = say(waiting(), "그럼 메모리는요");
    expect(state).toMatchObject({
      speakingText: QUEUE_TEXT,
      speakingKind: "ack",
      silentReply: true,
      notice: QUEUE_NOTICE,
    });
    expect(state.queued?.text).toBe("그럼 메모리는요");
    expect(state.request?.id).toBe(1);
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    // 하나 더 말하면 이어 붙입니다(고객 말을 버리지 않음).
    state = say(state, "예산은 이백만 원이에요");
    expect(state.queued?.text).toBe("그럼 메모리는요 예산은 이백만 원이에요");
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    const sent = apply(state, { type: "reply", text: "앞 답", sentences: SENTENCES });
    expect(sent).toMatchObject({
      phase: "sending",
      turnId: 2,
      awaitingReply: true,
      silentReply: false,
      ackFor: null,
      queued: null,
      notice: null,
    });
    expect(sent.request).toEqual({
      id: 2,
      text: "그럼 메모리는요 예산은 이백만 원이에요",
      queued: true,
    });
    expect(sent.sentEndpoint?.turnId).toBe(2);
    // 줄 세운 질문의 답은 평소처럼 읽습니다.
    const reply = apply(sent, { type: "reply", text: "새 답", sentences: ["새 답이에요."] });
    expect(reply).toMatchObject({
      phase: "speaking",
      speakingText: "새 답이에요.",
      speakingTurn: 2,
    });
  });

  it("'이어서 볼게요'를 읽는 중에 앞 답이 오면 그 말은 끝까지 읽고, 다 읽은 뒤 기다리며 듣는다", () => {
    const queued = say(waiting(), "그럼 메모리는요");
    const sent = apply(queued, { type: "reply", text: "앞 답", sentences: SENTENCES });
    expect(sent).toMatchObject({
      phase: "speaking",
      speakingText: QUEUE_TEXT,
      speechId: queued.speechId,
      awaitingReply: true,
      queued: null,
    });
    expect(sent.request).toEqual({ id: 2, text: "그럼 메모리는요", queued: true });
    const after = apply(sent, { type: "speech_ended", speechId: sent.speechId });
    expect(after).toMatchObject({ phase: "sending", awaitingReply: true, speakingText: "" });
    expect(isWaitListening(after)).toBe(true);
  });

  it("줄 세운 뒤 마이크를 꺼도 그 질문은 앞 답이 오면 보낸다(이미 이어서 보겠다고 답함)", () => {
    let state = say(waiting(), "그럼 메모리는요");
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    state = apply(state, { type: "mic", enabled: false });
    const sent = apply(state, { type: "reply", text: "앞 답", sentences: SENTENCES });
    expect(sent.request).toEqual({ id: 2, text: "그럼 메모리는요", queued: true });
    expect(sent.micEnabled).toBe(false);
    expect(isWaitListening(sent)).toBe(false);
  });

  it("맞장구와 인사만 이어진 말, 군말이 붙은 취소도 가린다", () => {
    for (const text of ["어 네", "네 알겠습니다", "네 감사합니다", "네네네네", "아니요"]) {
      const after = say(waiting(), text);
      expect(after).toMatchObject({ phase: "sending", queued: null, silentReply: false });
      expect(after.dropped).toBe(1);
    }
    for (const text of ["아니 취소", "취소 취소", "그만 그만", "네 취소", "잠깐만 취소"])
      expect(say(waiting(), text)).toMatchObject({
        silentReply: true,
        cancelled: true,
        notice: CANCEL_NOTICE,
      });
  });

  it("그만 읽기로 즉시 반응만 끈 턴은 취소가 아니다(확인 질문은 화면에 보임)", () => {
    const sent = waiting();
    let state = apply(sent, { type: "ack_due", turnId: sent.turnId, text: "네, 잠시만요." });
    expect(state.phase).toBe("speaking");
    state = apply(state, { type: "stop_reading" });
    expect(state).toMatchObject({ phase: "sending", silentReply: true, cancelled: false });
    // 다음 턴을 보내면 취소 표지를 지웁니다.
    const cancelled = say(waiting(false), "취소");
    expect(cancelled.cancelled).toBe(true);
    const next = apply(cancelled, { type: "reply", text: "답", sentences: SENTENCES });
    expect(next.cancelled).toBe(false);
  });

  it("짝이 되는 답 없이 요청이 끝나도 줄 세운 질문을 보낸다", () => {
    const state = say(waiting(), "그럼 메모리는요");
    const sent = apply(state, { type: "reply_missing" });
    expect(sent.request).toEqual({ id: 2, text: "그럼 메모리는요", queued: true });
  });

  it("'취소'는 줄 세운 질문도 거둔다", () => {
    let state = say(waiting(), "그럼 메모리는요");
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    state = say(state, "아니 됐어요");
    expect(state.queued).toBeNull();
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    expect(apply(state, { type: "reply", text: "답", sentences: SENTENCES }).request).toBeNull();
  });

  it("줄 세운 말이 500자를 넘으면 자르지 않고 이용 제한으로 알린다", () => {
    let state = say(waiting(false), "가".repeat(300));
    state = say(state, "나".repeat(250));
    expect(state).toMatchObject({ phase: "error", errorKind: "limit", queued: null });
  });

  it("글로 보내거나 실패하면 줄 세운 질문을 버린다", () => {
    const state = say(waiting(false), "그럼 메모리는요");
    expect(apply(state, { type: "manual_send" }).queued).toBeNull();
    expect(apply(state, { type: "failed", source: "send", error: "x" }).queued).toBeNull();
  });

  it("고객이 말하는 동안에는 즉시 반응과 진행 안내를 읽지 않는다", () => {
    const talking = heard(waiting(), "", "그럼");
    const ack = apply(talking, { type: "ack_due", turnId: talking.turnId, text: "네, 잠시만요." });
    expect(ack).toMatchObject({ phase: "sending", ackFor: null, interimText: "그럼" });
    const progress = apply(talking, { type: "progress_due", turnId: talking.turnId });
    expect(progress.phase).toBe("sending");
    expect(progress.speakingText).toBe("");
  });

  it("화면에만 둘 답에는 진행 안내를 하지 않는다", () => {
    let state = say(waiting(), "취소");
    state = apply(state, { type: "speech_ended", speechId: state.speechId });
    const progress = apply(state, { type: "progress_due", turnId: state.turnId });
    expect(progress.speakingText).not.toBe(PROGRESS_SENTENCES[0]);
    expect(progress.notice).toBe(CANCEL_NOTICE);
  });

  it("기다리며 듣던 말은 마이크를 끄면 보내지 않고 버린다", () => {
    const talking = heard(waiting(), "그럼 메모리");
    const off = apply(talking, { type: "mic", enabled: false });
    expect(off).toMatchObject({ phase: "sending", finalText: "", micEnabled: false });
  });
});

describe("서버로 보내지 않고 바로 처리하는 짧은 말", () => {
  it("'다시 말해 줘'는 방금 답을 다시 읽는다", () => {
    const state = say(answered(), "다시 말해 줘");
    expect(state).toMatchObject({
      phase: "speaking",
      speakingKind: "content",
      speakingText: SENTENCES[0],
      speechQueue: SENTENCES.slice(1),
      speakingTurn: null,
      turnId: 1,
    });
    expect(state.request).toBeNull();
  });

  it("다시 읽을 답이 없거나 읽기가 꺼져 있으면 안내만 한다", () => {
    expect(say(ready(), "다시 말해 줘")).toMatchObject({
      phase: "listening",
      notice: NOTHING_TO_REPEAT,
      turnId: 0,
    });
    const quiet = apply(answered(), { type: "speech", enabled: false });
    expect(say(quiet, "뭐라고요")).toMatchObject({ phase: "listening", notice: SPEECH_OFF_REPEAT });
  });

  it("'그만'은 보내지 않고 멈춘 상태로 둔다", () => {
    const state = say(answered(), "그만");
    expect(state).toMatchObject({ phase: "listening", interruption: "stopped", turnId: 1 });
    expect(state.request).toBeNull();
  });

  it("화면이 결제·승인을 다시 묻는 동안에는 '잠깐만요', '그만', '고마워요'도 그 답으로 보낸다", () => {
    for (const text of ["잠깐만요", "그만", "고마워요"]) {
      const state = answerConfirm(answered(), text);
      expect(state).toMatchObject({ phase: "sending", interruption: null });
      expect(state.request?.text).toBe(text);
    }
    // 묻는 중이 아니면 지금처럼 바로 처리합니다.
    expect(say(answered(), "잠깐만요").request).toBeNull();
  });

  it("다시 묻는 동안에도 '다시 말해 줘'는 질문을 다시 읽는다", () => {
    const state = answerConfirm(answered(), "다시 말해 줘");
    expect(state.request).toBeNull();
    expect(state).toMatchObject({ phase: "speaking", speakingText: SENTENCES[0] });
  });

  it("누르고 말하기(서버 받아쓰기)로 한 답도 같다", () => {
    const spoken = (confirming?: boolean): VoiceAction => ({
      type: "spoken",
      text: "잠깐만요",
      now: 5_000,
      confirming,
    });
    expect(apply(answered(), spoken(true)).request?.text).toBe("잠깐만요");
    expect(apply(answered(), spoken()).request).toBeNull();
  });

  it("'고마워'에는 바로 답한다", () => {
    const state = say(answered(), "고마워요");
    expect(state).toMatchObject({
      phase: "speaking",
      speakingKind: "content",
      speakingText: THANKS_TEXT,
      notice: THANKS_TEXT,
      turnId: 1,
    });
    expect(say(ready(false), "감사합니다")).toMatchObject({
      phase: "listening",
      notice: THANKS_TEXT,
    });
  });

  it("평소에는 '네', '취소'도 상담 서버로 보낸다(앞 질문의 답일 수 있음)", () => {
    expect(say(answered(), "네").request?.text).toBe("네");
    expect(say(answered(), "취소").request?.text).toBe("취소");
  });

  it("누르고 말하기로 받은 짧은 말도 같은 규칙을 따른다", () => {
    const pushed = apply(answered(), { type: "mic", enabled: false });
    const again = apply(pushed, { type: "spoken", text: "한 번 더 말해 줘", now: 0 });
    expect(again).toMatchObject({ phase: "speaking", speakingText: SENTENCES[0] });
    expect(again.request).toBeNull();
    const sent = apply(pushed, { type: "spoken", text: "메모리 추천해 줘", now: 0 });
    expect(sent.request?.text).toBe("메모리 추천해 줘");
    expect(sent.finalText).toBe("");
  });

  it("화면이 먼저 알린 말도 다시 읽을 수 있다", () => {
    const announced = apply(ready(), { type: "announce", sentences: ["후보가 나왔어요."] });
    expect(announced.lastReply).toEqual(["후보가 나왔어요."]);
  });
});

describe("스피커 소리", () => {
  it("훅이 스피커 소리로 본 말은 보내지 않고 다시 듣는다", () => {
    const before = answered();
    const state = say(before, "둘째 문장이에요", true);
    expect(state).toMatchObject({ phase: "listening", finalText: "", turnId: 1 });
    expect(state.request).toBeNull();
    expect(state.dropped).toBe(before.dropped + 1);
    expect(state.recognitionId).toBeGreaterThan(before.recognitionId);
  });

  it("기다리는 동안 들린 스피커 소리는 새 질문으로 보지 않는다", () => {
    const state = say(waiting(), "네 잠시만요", true);
    expect(state).toMatchObject({ phase: "sending", silentReply: false, queued: null });
  });
});
