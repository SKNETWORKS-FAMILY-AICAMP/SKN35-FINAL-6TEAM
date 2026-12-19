/** 11-30 추가: 대화 칸 잠김, 누르고 말하기, 늦은 답 안내, 음성 상담 끝내기. */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { FIXED_PHRASES } from "./useVoiceConsultation";
import {
  END_NOTICE,
  LATE_TEXT,
  PROGRESS_AFTER_MS,
  PROGRESS_SENTENCES,
  PROGRESS_TEXT,
  initialVoiceState,
  isListening,
  isWaitListening,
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
  it("진행 안내는 10초에, 음성 턴마다 한 번 두 문장으로 읽는다", () => {
    expect(PROGRESS_AFTER_MS).toBe(10_000);
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const progress = voiceReducer(state, { type: "progress_due", turnId });
    expect(progress.phase).toBe("speaking");
    expect(progress.speakingKind).toBe("ack");
    expect(progress.speakingText).toBe(PROGRESS_SENTENCES[0]);
    expect(progress.notice).toBe(PROGRESS_TEXT);
    const tail = voiceReducer(progress, { type: "speech_ended", speechId: progress.speechId });
    expect(tail.phase).toBe("speaking");
    expect(tail.speakingKind).toBe("ack");
    expect(tail.speakingText).toBe(PROGRESS_SENTENCES[1]);
    const ended = voiceReducer(tail, { type: "speech_ended", speechId: tail.speechId });
    expect(ended.phase).toBe("sending");
    expect(voiceReducer(ended, { type: "progress_due", turnId })).toBe(ended);
  });

  it("안내 첫 문장을 읽는 사이 답이 오면 둘째 문장 없이 답을 읽는다", () => {
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const progress = voiceReducer(state, { type: "progress_due", turnId });
    const replied = voiceReducer(progress, {
      type: "reply",
      text: "예산을 200만 원으로 바꿨어요. 그래픽카드도 다시 볼게요.",
      sentences: ["예산을 200만 원으로 바꿨어요.", "그래픽카드도 다시 볼게요."],
    });
    expect(replied.speakingText).toBe(PROGRESS_SENTENCES[0]);
    const answer = voiceReducer(replied, { type: "speech_ended", speechId: replied.speechId });
    expect(answer.speakingKind).toBe("content");
    expect(answer.speakingText).toBe("예산을 200만 원으로 바꿨어요.");
    expect(answer.speechQueue).toEqual(["그래픽카드도 다시 볼게요."]);
  });

  it("안내 둘째 문장을 읽는 중에 온 답은 그 문장을 마친 뒤 읽는다", () => {
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const progress = voiceReducer(state, { type: "progress_due", turnId });
    const tail = voiceReducer(progress, { type: "speech_ended", speechId: progress.speechId });
    const replied = voiceReducer(tail, {
      type: "reply",
      text: "예산을 200만 원으로 바꿨어요.",
      sentences: ["예산을 200만 원으로 바꿨어요."],
    });
    expect(replied.speakingText).toBe(PROGRESS_SENTENCES[1]);
    const answer = voiceReducer(replied, { type: "speech_ended", speechId: replied.speechId });
    expect(answer.speakingKind).toBe("content");
    expect(answer.speakingText).toBe("예산을 200만 원으로 바꿨어요.");
  });

  it("안내 첫 문장에 끼어들면 둘째 문장을 읽지 않고 기다리며 듣는다", () => {
    const state = sentVoiceTurn();
    const turnId = state.request?.id ?? -1;
    const progress = voiceReducer(state, { type: "progress_due", turnId });
    const cut = voiceReducer(progress, { type: "barge_in", speechId: progress.speechId });
    expect(cut.phase).toBe("sending");
    expect(cut.silentReply).toBe(false);
    expect(isWaitListening(cut)).toBe(true);
    expect(voiceReducer(cut, { type: "speech_ended", speechId: progress.speechId })).toBe(cut);
  });

  it("잠기면 기다리며 듣던 말만 버리고, 기다리던 답은 그대로 둔다", () => {
    let state = sentVoiceTurn();
    state = voiceReducer(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "",
      interimText: "그럼 메모리",
      now: 0,
    });
    const held = voiceReducer(state, { type: "hold" });
    expect(held).toMatchObject({ phase: "sending", awaitingReply: true, interimText: "" });
    expect(held.recognitionId).toBe(state.recognitionId + 1);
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

describe("고정 문장", () => {
  it("서버가 답 전에도 읽어 주는 문장 목록과 같다", () => {
    const source = readFileSync(
      new URL("../../../../backend/app/voice/speech.py", import.meta.url),
      "utf-8",
    );
    const block = /ACK_TEXTS = frozenset\(\s*\{([\s\S]*?)\}/.exec(source)?.[1] ?? "";
    const server = [...block.matchAll(/"([^"]+)"/g)].map((match) => match[1]);
    expect(server.length).toBeGreaterThan(0);
    expect([...FIXED_PHRASES].sort()).toEqual(server.sort());
  });
});
