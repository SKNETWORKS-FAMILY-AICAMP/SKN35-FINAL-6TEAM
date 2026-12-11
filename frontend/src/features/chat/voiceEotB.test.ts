/** 말 끝 판정 B4(?eot=b)의 상태 쪽: 일찍 멈춘 받아쓰기의 끝과 질문 뒤의 짧은 답. */
import { describe, expect, it } from "vitest";
import {
  ANSWER_DELAY_MS,
  DEFAULT_DELAY_MS,
  endpointDelay,
  endpointDelayB,
  type EndpointDecision,
} from "./endpointPolicy";
import {
  createVoiceReducer,
  initialVoiceState,
  type VoiceAction,
  type VoiceState,
} from "./voiceState";

const reduceB = createVoiceReducer(endpointDelayB);
const reduceA = createVoiceReducer(endpointDelay);

function apply(reduce: typeof reduceB, state: VoiceState, ...actions: VoiceAction[]) {
  return actions.reduce(reduce, state);
}

function ready(reduce = reduceB) {
  return apply(
    reduce,
    initialVoiceState(),
    { type: "mic", enabled: true },
    { type: "speech", enabled: true },
  );
}

const FLUSH: EndpointDecision = {
  rule: "final",
  delayMs: 600,
  flush: { trigger: "voice", at: 700, interim: false },
};

function flushEnd(state: VoiceState, now = 750): VoiceState {
  return reduceB(state, {
    type: "recognition_ended",
    recognitionId: state.recognitionId,
    now,
    flush: FLUSH,
  });
}

function silence(state: VoiceState): VoiceState {
  return reduceB(state, {
    type: "silence",
    recognitionId: state.recognitionId,
    deadline: state.silenceAt ?? 0,
    now: state.silenceAt ?? 0,
  });
}

describe("B4 가 일찍 멈춘 받아쓰기의 끝", () => {
  it("브라우저가 확정하지 못한 글까지 들은 말로 보고 바로 판정한다", () => {
    const start = ready();
    const heard = reduceB(start, {
      type: "result",
      recognitionId: start.recognitionId,
      finalText: "",
      interimText: "그래픽카드 추천해 주세요",
      now: 100,
    });
    const ended = flushEnd(heard);
    expect(ended).toMatchObject({
      finalText: "그래픽카드 추천해 주세요",
      interimText: "",
      silenceAt: 750,
      endpoint: {
        rule: "final",
        delayMs: 600,
        flush: { trigger: "voice", at: 700, interim: true },
      },
    });
    // 받아쓰기는 보낼 때 한 번만 새로 켭니다.
    expect(ended.recognitionId).toBe(heard.recognitionId);
    const sent = silence(ended);
    expect(sent.recognitionId).toBe(heard.recognitionId + 1);
    expect(sent.request).toEqual({ id: 1, text: "그래픽카드 추천해 주세요" });
    expect(sent.sentEndpoint).toEqual({
      turnId: 1,
      at: 750,
      rule: "final",
      delayMs: 600,
      flush: { trigger: "voice", at: 700, interim: true },
    });
  });

  it("브라우저가 먼저 확정했으면 잠정 글 표시 없이 보낸다", () => {
    const start = ready();
    const heard = reduceB(start, {
      type: "result",
      recognitionId: start.recognitionId,
      finalText: "노트북 추천해 줘",
      interimText: "",
      now: 100,
    });
    const sent = silence(flushEnd(heard));
    expect(sent.request?.text).toBe("노트북 추천해 줘");
    expect(sent.sentEndpoint?.flush).toEqual({ trigger: "voice", at: 700, interim: false });
  });

  it("앞서 확정한 글과 잠정 글을 이어 붙인다", () => {
    const start = ready();
    const heard = reduceB(start, {
      type: "result",
      recognitionId: start.recognitionId,
      finalText: "게임용 노트북",
      interimText: "추천해 줘",
      now: 100,
    });
    expect(flushEnd(heard).finalText).toBe("게임용 노트북 추천해 줘");
  });

  it("들은 글이 없으면 평소처럼 다시 듣기만 한다", () => {
    const start = ready();
    const ended = flushEnd(start);
    expect(ended).toMatchObject({ finalText: "", silenceAt: null, endpoint: null });
    expect(ended.recognitionId).toBe(start.recognitionId + 1);
  });

  it("일찍 멈춘 끝이 아니면 확정하지 못한 글은 예전처럼 실패로 알린다", () => {
    const start = ready();
    const heard = reduceB(start, {
      type: "result",
      recognitionId: start.recognitionId,
      finalText: "",
      interimText: "그래픽카드 추천",
      now: 100,
    });
    const ended = reduceB(heard, {
      type: "recognition_ended",
      recognitionId: heard.recognitionId,
      now: 750,
    });
    expect(ended.phase).toBe("error");
  });
});

describe("질문 뒤의 짧은 답", () => {
  function afterQuestion(reduce: typeof reduceB) {
    const start = ready(reduce);
    let state = apply(reduce, start, {
      type: "result",
      recognitionId: start.recognitionId,
      finalText: "견적 내 줘",
      interimText: "",
      now: 0,
    });
    state = reduce(state, {
      type: "silence",
      recognitionId: state.recognitionId,
      deadline: state.silenceAt ?? 0,
      now: state.silenceAt ?? 0,
    });
    state = reduce(state, {
      type: "reply",
      text: "이 조합으로 견적을 낼까요?",
      sentences: ["이 조합으로 견적을 낼까요?"],
    });
    return reduce(state, { type: "speech_ended", speechId: state.speechId });
  }

  function answer(reduce: typeof reduceB, text: string) {
    const state = afterQuestion(reduce);
    return reduce(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: text,
      interimText: "",
      now: 5000,
    });
  }

  it("B4 는 '네'를 짧은 답으로 보고 바로 받는다", () => {
    const state = answer(reduceB, "네");
    expect(state.endpoint).toEqual({ delayMs: ANSWER_DELAY_MS, rule: "answer" });
    expect(state.silenceAt).toBe(5000 + ANSWER_DELAY_MS);
  });

  it("기본 판정(A)은 그대로 짧은 말로 기다린다", () => {
    const state = answer(reduceA, "네");
    expect(state.endpoint).toEqual({ delayMs: DEFAULT_DELAY_MS, rule: "short" });
  });

  it("질문이 아니었으면 B4 도 기본 규칙을 쓴다", () => {
    let state = afterQuestion(reduceB);
    state = { ...state, lastReply: ["추천 조합을 화면에 띄웠습니다."] };
    state = reduceB(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "네",
      interimText: "",
      now: 5000,
    });
    expect(state.endpoint?.rule).toBe("short");
  });

  it("답을 기다리며 듣는 말에는 B4 도 기본 규칙을 쓴다", () => {
    let state = answer(reduceB, "네");
    state = reduceB(state, {
      type: "silence",
      recognitionId: state.recognitionId,
      deadline: state.silenceAt ?? 0,
      now: state.silenceAt ?? 0,
    });
    expect(state.awaitingReply).toBe(true);
    state = reduceB(state, {
      type: "result",
      recognitionId: state.recognitionId,
      finalText: "아니요",
      interimText: "",
      now: 9000,
    });
    expect(state.endpoint).toEqual(endpointDelay("아니요"));
  });
});
