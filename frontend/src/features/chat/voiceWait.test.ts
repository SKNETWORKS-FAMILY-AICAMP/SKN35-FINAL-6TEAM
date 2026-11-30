/** 11-30 추가: 대화 칸 잠김, 누르고 말하기, 늦은 답 안내, 음성 상담 끝내기. */
import { describe, expect, it } from "vitest";
import {
  END_NOTICE,
  LATE_TEXT,
  PROGRESS_TEXT,
  initialVoiceState,
  isListening,
  voiceReducer,
  type VoiceState,
} from "./voiceState";

function withVoice(): VoiceState {
  let state = voiceReducer(initialVoiceState(), { type: "speech", enabled: true });
  state = voiceReducer(state, { type: "mic", enabled: true });
  return state;
}

function sentVoiceTurn(): VoiceState {
  let state = withVoice();
  state = voiceReducer(state, {
    type: "result",
    recognitionId: state.recognitionId,
    finalText: "예산 200만 원으로 바꿔 줘",
    interimText: "",
    now: 0,
  });
  return voiceReducer(state, {
    type: "silence",
    recognitionId: state.recognitionId,
    deadline: state.silenceAt ?? 0,
    now: state.silenceAt ?? 0,
  });
}

describe("대화 칸 잠김(hold)", () => {
  it("듣던 말만 비우고 마이크·읽기 설정은 그대로 둔다", () => {
    let state = withVoice();
    state = voiceReducer(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "",
      interimText: "그래픽카드는",
      now: 0,
    });
    const held = voiceReducer(state, { type: "hold" });
    expect(held.micEnabled).toBe(true);
    expect(held.speechEnabled).toBe(true);
    expect(held.interimText).toBe("");
    expect(held.recognitionId).toBe(state.recognitionId + 1);
    expect(isListening(held)).toBe(true);
  });

  it("답을 기다리는 중이면 아무것도 바꾸지 않는다(설계 수정 중에 온 답도 읽는다)", () => {
    const state = sentVoiceTurn();
    expect(state.awaitingReply).toBe(true);
    expect(voiceReducer(state, { type: "hold" })).toBe(state);
    const reply = voiceReducer(state, {
      type: "reply",
      text: "예산을 200만 원으로 바꿨어요.",
      sentences: ["예산을 200만 원으로 바꿨어요."],
    });
    expect(reply.phase).toBe("speaking");
    expect(reply.speakingKind).toBe("content");
  });
});

describe("누르고 말하기(spoken)", () => {
  it("받은 글을 한 턴으로 보내고 즉시 반응을 허락한다", () => {
    const state = voiceReducer(withVoice(), { type: "spoken", text: " 견적 보여 줘 ", now: 50 });
    expect(state.phase).toBe("sending");
    expect(state.request).toEqual({ id: 1, text: "견적 보여 줘" });
    expect(state.sentEndpoint).toEqual({ turnId: 1, at: 50, rule: "push", delayMs: 0 });
    expect(state.ackFor).toBe(1);
  });

  it("빈 글이나 답을 기다리는 중에는 보내지 않는다", () => {
    const ready = withVoice();
    expect(voiceReducer(ready, { type: "spoken", text: "  ", now: 0 })).toBe(ready);
    const waiting = sentVoiceTurn();
    expect(voiceReducer(waiting, { type: "spoken", text: "또", now: 0 })).toBe(waiting);
  });
});

describe("늦은 답", () => {
  it("20초 안내는 음성 턴에 한 번만 읽는다", () => {
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const progress = voiceReducer(state, { type: "progress_due", turnId });
    expect(progress.phase).toBe("speaking");
    expect(progress.speakingKind).toBe("ack");
    expect(progress.speakingText).toBe(PROGRESS_TEXT);
    expect(progress.notice).toBe(PROGRESS_TEXT);
    const ended = voiceReducer(progress, { type: "speech_ended", speechId: progress.speechId });
    expect(ended.phase).toBe("sending");
    expect(voiceReducer(ended, { type: "progress_due", turnId })).toBe(ended);
  });

  it("글로 보낸 턴에는 진행 안내를 읽지 않는다", () => {
    const typed = voiceReducer(withVoice(), { type: "manual_send" });
    expect(voiceReducer(typed, { type: "progress_due", turnId: typed.turnId })).toBe(typed);
  });

  it("90초가 지나면 안내만 하고 늦게 온 답은 소리 없이 화면에 둔다", () => {
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const late = voiceReducer(state, { type: "reply_late", turnId });
    expect(late.speakingText).toBe(LATE_TEXT);
    expect(late.silentReply).toBe(true);
    const quiet = voiceReducer(late, { type: "speech_ended", speechId: late.speechId });
    const reply = voiceReducer(quiet, {
      type: "reply",
      text: "늦은 답이에요.",
      sentences: ["늦은 답이에요."],
    });
    expect(reply.phase).toBe("listening");
    expect(reply.speakingText).toBe("");
    expect(reply.awaitingReply).toBe(false);
  });

  it("지난 턴의 안내 예약은 무시한다", () => {
    const state = sentVoiceTurn();
    expect(voiceReducer(state, { type: "progress_due", turnId: 99 })).toBe(state);
    expect(voiceReducer(state, { type: "reply_late", turnId: 99 })).toBe(state);
  });
});

describe("음성 상담 끝내기(end)", () => {
  it("마이크·읽기를 끄고 기다리던 답은 읽지 않는다", () => {
    const state = sentVoiceTurn();
    const ended = voiceReducer(state, { type: "end" });
    expect(ended.micEnabled).toBe(false);
    expect(ended.speechEnabled).toBe(false);
    expect(ended.awaitingReply).toBe(false);
    expect(ended.notice).toBe(END_NOTICE);
    expect(ended.turnId).toBe(state.turnId);
    const reply = voiceReducer(ended, { type: "reply", text: "답", sentences: ["답"] });
    expect(reply).toBe(ended);
  });
});

describe("일시 오류 뒤 다시 듣기(recognition_retry)", () => {
  it("이미 확정한 말은 지키고 확정 못 한 말만 버린다", () => {
    let state = withVoice();
    state = voiceReducer(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "그래픽카드는",
      interimText: "알티",
      now: 0,
    });
    state = voiceReducer(state, { type: "recognition_retry", recognitionId: state.recognitionId });
    expect(state.recognitionBase).toBe("그래픽카드는");
    expect(state.interimText).toBe("");
    state = voiceReducer(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "RTX 5070 으로 해 주세요",
      interimText: "",
      now: 10,
    });
    expect(state.finalText).toBe("그래픽카드는 RTX 5070 으로 해 주세요");
  });
});
