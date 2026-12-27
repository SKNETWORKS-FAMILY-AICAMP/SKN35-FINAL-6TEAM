import { describe, expect, it } from "vitest";
import type { ChatMessage } from "../../api/client";
import {
  canAnnounce,
  findVoiceReply,
  initialVoiceState,
  isListening,
  voiceReducer,
  type VoiceAction,
  type VoiceState,
  type VoiceReplyBoundary,
} from "./voiceState";

function listening() {
  return voiceReducer(initialVoiceState(), { type: "mic", enabled: true });
}

function result(state: VoiceState, finalText: string, interimText = "", now = 0) {
  return voiceReducer(state, {
    type: "result",
    recognitionId: state.recognitionId,
    finalText,
    interimText,
    now,
  });
}

function silence(state: VoiceState, now = 1000) {
  return voiceReducer(state, {
    type: "silence",
    recognitionId: state.recognitionId,
    deadline: state.silenceAt ?? now,
    now,
  });
}

describe("voiceReducer", () => {
  it("starts quietly and waits a full second after the latest confirmed result", () => {
    expect(initialVoiceState().speechEnabled).toBe(false);
    let state = result(listening(), "노트북이 필요해요", "", 200);
    expect(state.phase).toBe("transcribing");
    expect(silence(state, 1199).request).toBeNull();
    state = silence(state, 1200);
    expect(state.request).toEqual({ id: 1, text: "노트북이 필요해요" });
    expect(state.phase).toBe("sending");
    expect(isListening(state)).toBe(false);
  });

  it("shows cumulative interim text without submitting any unconfirmed words", () => {
    let state = result(listening(), "", "개발용 노트북", 0);
    expect(state.interimText).toBe("개발용 노트북");
    expect(silence(state, 20000).request).toBeNull();
    state = result(state, "개발용 노트북", "예산은", 22000);
    expect(state.finalText).toBe("개발용 노트북");
    expect(silence(state, 30000).request).toBeNull();
    state = result(state, "개발용 노트북 예산은 300만 원", "", 31000);
    expect(silence(state, 32000).request?.text).toBe("개발용 노트북 예산은 300만 원");
  });

  it("continued speech cancels a stale silence timer and restarts it at speech end", () => {
    let state = result(listening(), "노트북", "", 0);
    const oldId = state.recognitionId;
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: oldId,
      speaking: true,
      now: 900,
    });
    state = voiceReducer(state, {
      type: "silence",
      recognitionId: oldId,
      deadline: 1000,
      now: 1000,
    });
    expect(state.request).toBeNull();
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: oldId,
      speaking: false,
      now: 1500,
    });
    expect(silence(state, 2499).request).toBeNull();
    expect(silence(state, 2500).request?.text).toBe("노트북");
  });

  it("does not duplicate cumulative finals, stale results, or repeated timer callbacks", () => {
    let state = result(listening(), "예산 300만 원");
    const oldId = state.recognitionId;
    expect(result(state, "예산 300만 원", "", 500)).toBe(state);
    state = silence(state);
    const sent = state;
    state = voiceReducer(state, {
      type: "result",
      recognitionId: oldId,
      finalText: "중복",
      interimText: "",
      now: 1500,
    });
    state = voiceReducer(state, {
      type: "silence",
      recognitionId: oldId,
      deadline: 1000,
      now: 1500,
    });
    expect(state).toBe(sent);
    expect(state.turnId).toBe(1);
  });

  // 연속 받아쓰기의 Chrome 은 speechstart 를 세션에 한 번 주고, speechend 는 소리 받기를 마칠 때만
  // 줍니다(DECISIONS 14절). 그래서 아래 시험들은 speechend 없이 말 끝이 정해지는지 봅니다.
  it("ends the turn from the finalized text without waiting for Chrome's speech end", () => {
    let state = listening();
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: state.recognitionId,
      speaking: true,
      now: 0,
    });
    state = result(state, "", "그래픽카드", 200);
    expect(state.speechActive).toBe(true);
    expect(state.silenceAt).toBeNull();
    state = result(state, "그래픽카드 추천해 주세요", "", 900);
    expect(state.speechActive).toBe(false);
    expect(silence(state, 1899).request).toBeNull();
    expect(silence(state, 1900).request?.text).toBe("그래픽카드 추천해 주세요");
  });

  it("cancels the wait when the customer keeps talking after a finalized segment", () => {
    let state = listening();
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: state.recognitionId,
      speaking: true,
      now: 0,
    });
    state = result(state, "중간 확정", "", 300);
    expect(state.silenceAt).toBe(1300);
    state = result(state, "중간 확정", "다음에", 800);
    expect(state.speechActive).toBe(true);
    expect(state.silenceAt).toBeNull();
    expect(silence(state, 5000).request).toBeNull();
    state = result(state, "중간 확정 다음에 계속 말해요", "", 5100);
    expect(silence(state, 6099).request).toBeNull();
    expect(silence(state, 6100).request?.text).toBe("중간 확정 다음에 계속 말해요");
  });

  it("starts the silence window when recognition ends while Chrome still reports sound", () => {
    let state = result(listening(), "확정된 문장", "", 300);
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: state.recognitionId,
      speaking: true,
      now: 500,
    });
    expect(state.silenceAt).toBeNull();
    state = voiceReducer(state, {
      type: "recognition_ended",
      recognitionId: state.recognitionId,
      now: 800,
    });
    expect(state.speechActive).toBe(false);
    expect(silence(state, 1799).request).toBeNull();
    expect(silence(state, 1800).request?.text).toBe("확정된 문장");
  });

  it.each<VoiceAction>([
    { type: "mic", enabled: false },
    { type: "manual_send" },
    { type: "failed", source: "recognition", error: "인식 실패" },
    { type: "disabled" },
  ])("clears active speech on $type", (action) => {
    let state = listening();
    state = voiceReducer(state, {
      type: "activity",
      recognitionId: state.recognitionId,
      speaking: true,
      now: 0,
    });
    state = voiceReducer(state, action);
    expect(state.speechActive).toBe(false);
    expect(state.silenceAt).toBeNull();
  });

  it("pauses listening for a reply and resumes only after reading finishes", () => {
    let state = voiceReducer(listening(), { type: "speech", enabled: true });
    state = silence(result(state, "노트북"));
    state = voiceReducer(state, { type: "reply", text: "서버에서 받은 답" });
    expect(state.phase).toBe("speaking");
    expect(state.speakingText).toBe("서버에서 받은 답");
    expect(state.micEnabled).toBe(true);
    expect(isListening(state)).toBe(false);
    const reading = state;
    expect(result(state, "자기 목소리")).toBe(reading);
    state = voiceReducer(state, { type: "speech_ended", speechId: state.speechId });
    expect(isListening(state)).toBe(true);
    expect(state.finalText).toBe("");
  });

  it("stop reading ignores a late speech-end callback and clears queued answers", () => {
    let state = voiceReducer(listening(), { type: "speech", enabled: true });
    state = voiceReducer(state, { type: "reply", text: "첫 번째 답" });
    const speechId = state.speechId;
    state = voiceReducer(state, { type: "reply", text: "다음 답" });
    state = voiceReducer(state, { type: "stop_reading" });
    expect(isListening(state)).toBe(true);
    expect(state.speechQueue).toEqual([]);
    expect(voiceReducer(state, { type: "speech_ended", speechId })).toBe(state);
  });

  it("reads what the screen announces without a customer turn, then listens again", () => {
    const quiet = listening();
    expect(voiceReducer(quiet, { type: "announce", sentences: ["후보가 나왔어요."] })).toBe(quiet);
    let state = voiceReducer(quiet, { type: "speech", enabled: true });
    state = voiceReducer(state, {
      type: "announce",
      sentences: ["후보가 나왔어요.", " ", "이걸로 담을까요?"],
    });
    expect(state).toMatchObject({
      phase: "speaking",
      speakingText: "후보가 나왔어요.",
      speechQueue: ["이걸로 담을까요?"],
      speakingKind: "content",
      speakingTurn: null,
    });
    state = voiceReducer(state, { type: "announce", sentences: ["견적이 나왔어요."] });
    expect(state.speechQueue).toEqual(["이걸로 담을까요?", "견적이 나왔어요."]);
    for (let read = 0; read < 3; read += 1)
      state = voiceReducer(state, { type: "speech_ended", speechId: state.speechId });
    expect(isListening(state)).toBe(true);
  });

  it("keeps announcements on screen while the customer talks or waits for a reply", () => {
    const ready = voiceReducer(listening(), { type: "speech", enabled: true });
    expect(canAnnounce(ready)).toBe(true);
    const talking = result(ready, "", "추천으로");
    expect(canAnnounce(talking)).toBe(false);
    expect(voiceReducer(talking, { type: "announce", sentences: ["후보가 나왔어요."] })).toBe(
      talking,
    );
    const waiting = silence(result(ready, "파워는 몇 와트면 돼요"));
    expect(waiting.awaitingReply).toBe(true);
    expect(voiceReducer(waiting, { type: "announce", sentences: ["후보가 나왔어요."] })).toBe(
      waiting,
    );
  });

  it("turning off the microphone cancels pending automatic submission", () => {
    let state = result(listening(), "보내지 마세요");
    const recognitionId = state.recognitionId;
    state = voiceReducer(state, { type: "mic", enabled: false });
    state = voiceReducer(state, { type: "silence", recognitionId, deadline: 1000, now: 1000 });
    expect(state.request).toBeNull();
    expect(state.phase).toBe("idle");
    state = voiceReducer(state, { type: "reply", text: "도착한 답" });
    expect(isListening(state)).toBe(false);
  });

  it("turning the microphone off during reading keeps it off after reading", () => {
    let state = voiceReducer(listening(), { type: "speech", enabled: true });
    state = voiceReducer(state, { type: "reply", text: "서버 답" });
    state = voiceReducer(state, { type: "mic", enabled: false });
    expect(state.phase).toBe("speaking");
    state = voiceReducer(state, { type: "speech_ended", speechId: state.speechId });
    expect(state.phase).toBe("idle");
  });

  it("never creates a send request after the microphone is turned off", () => {
    let state = result(listening(), "부품 문의");
    state = voiceReducer(state, { type: "mic", enabled: false });
    state = silence(state, 1000);
    expect(state.request).toBeNull();
    expect(state.awaitingReply).toBe(false);
  });

  it("preserves confirmed words over a natural recognition restart", () => {
    let state = result(listening(), "개발용");
    const oldId = state.recognitionId;
    state = voiceReducer(state, { type: "recognition_ended", recognitionId: oldId, now: 200 });
    expect(state.recognitionId).not.toBe(oldId);
    state = result(state, "노트북", "", 400);
    expect(silence(state, 1400).request?.text).toBe("개발용 노트북");
  });

  it("late replies do not clear or restart ongoing dictation", () => {
    const state = result(listening(), "내 말", "아직 말하는 중");
    const next = voiceReducer(state, { type: "reply", text: "이전 요청의 답" });
    expect(next.recognitionId).toBe(state.recognitionId);
    expect(next.finalText).toBe("내 말");
    expect(next.interimText).toBe("아직 말하는 중");
    expect(next.phase).toBe("transcribing");
  });

  it("late replies preserve microphone error reasons", () => {
    const state = voiceReducer(listening(), {
      type: "failed",
      source: "recognition",
      error: "마이크 권한이 거부되었습니다.",
    });
    const next = voiceReducer(state, { type: "reply", text: "다음 이전 요청의 답" });
    expect(next).toBe(state);
    expect(next.phase).toBe("error");
    expect(next.error).toBe("마이크 권한이 거부되었습니다.");
  });

  it("speech output can be reenabled after a synthesis error", () => {
    let state = voiceReducer(initialVoiceState(), {
      type: "failed",
      source: "synthesis",
      error: "음성 없음",
    });
    state = voiceReducer(state, { type: "speech", enabled: true });
    expect(state.phase).toBe("idle");
    expect(state.speechEnabled).toBe(true);
    expect(state.error).toBeNull();
  });

  it("never silently sends a partial utterance when recognition ends with interim words", () => {
    let state = result(listening(), "예산은", "300만");
    state = voiceReducer(state, {
      type: "recognition_ended",
      recognitionId: state.recognitionId,
      now: 1000,
    });
    expect(state.phase).toBe("error");
    expect(state.micEnabled).toBe(false);
    expect(silence(state, 10000).request).toBeNull();
  });

  it.each(["recognition", "synthesis", "send"] as const)(
    "%s failure leaves text sending recoverable",
    (source) => {
      let state = voiceReducer(listening(), { type: "failed", source, error: "실패 이유" });
      expect(state.phase).toBe("error");
      expect(state.error).toBe("실패 이유");
      expect(state.micEnabled).toBe(false);
      state = voiceReducer(state, { type: "manual_send" });
      expect(state.phase).toBe("sending");
      expect(state.error).toBeNull();
      state = voiceReducer(state, { type: "reply", text: "글 입력에 대한 서버 답" });
      expect(state.phase).toBe("idle");
    },
  );

  it("text sending interrupts listening and reading without submitting a voice draft", () => {
    let state = result(listening(), "미완성 음성");
    state = voiceReducer(state, { type: "manual_send" });
    expect(isListening(state)).toBe(false);
    expect(state.finalText).toBe("");
    expect(state.request).toBeNull();
    state = voiceReducer(state, { type: "speech", enabled: true });
    state = voiceReducer(state, { type: "reply", text: "서버 답" });
    state = voiceReducer(state, { type: "manual_send" });
    expect(state.phase).toBe("sending");
    expect(state.speakingText).toBe("");
  });

  it("rejects oversized utterances rather than truncating the customer's words", () => {
    const state = silence(result(listening(), "가".repeat(501)));
    expect(state.phase).toBe("error");
    expect(state.request).toBeNull();
    expect(state.finalText).toHaveLength(501);
  });

  it("marks length and usage failures as limits, not connection errors", () => {
    expect(silence(result(listening(), "가".repeat(501))).errorKind).toBe("limit");
    const lost = voiceReducer(listening(), {
      type: "failed",
      source: "recognition",
      error: "마이크를 찾지 못했습니다.",
    });
    expect(lost.errorKind).toBe("connection");
    const limited = voiceReducer(listening(), {
      type: "failed",
      source: "send",
      error: "이 상담의 대화 한도에 도달했습니다.",
      limit: true,
    });
    expect(limited).toMatchObject({ phase: "error", errorKind: "limit" });
    expect(voiceReducer(limited, { type: "mic", enabled: true }).errorKind).toBeNull();
  });

  it("remembers how the customer cut the reading until they speak or send again", () => {
    const reading = (state: VoiceState) =>
      voiceReducer(voiceReducer(state, { type: "speech", enabled: true }), {
        type: "announce",
        sentences: ["후보가 나왔어요."],
      });
    let state = reading(listening());
    expect(state.phase).toBe("speaking");
    const cut = voiceReducer(state, { type: "barge_in", speechId: state.speechId });
    expect(cut).toMatchObject({ phase: "listening", interruption: "barge_in" });
    // 끼어든 말을 듣는 동안에는 그대로 두고, 그 말을 보내면 지웁니다.
    state = result(cut, "그거 말고", "", 10);
    expect(state.interruption).toBe("barge_in");
    expect(silence(state, 5000).interruption).toBeNull();

    const stopped = voiceReducer(reading(listening()), { type: "stop_reading" });
    expect(stopped).toMatchObject({ phase: "listening", interruption: "stopped" });
    expect(result(stopped, "", "다시").interruption).toBeNull();

    const ended = voiceReducer(reading(listening()), { type: "end" });
    expect(ended).toMatchObject({ phase: "idle", micEnabled: false, interruption: "stopped" });
    expect(voiceReducer(ended, { type: "mic", enabled: true }).interruption).toBeNull();
  });

  it("shows a recognition retry only while it waits to listen again", () => {
    const state = listening();
    const waiting = voiceReducer(state, {
      type: "retry_wait",
      recognitionId: state.recognitionId,
      attempt: 1,
      max: 3,
    });
    expect(waiting.retry).toEqual({ attempt: 1, max: 3 });
    expect(waiting.notice).toContain("(1/3)");
    const stale: VoiceAction = {
      type: "retry_wait",
      recognitionId: state.recognitionId - 1,
      attempt: 1,
      max: 3,
    };
    expect(voiceReducer(state, stale)).toBe(state);
    const again = voiceReducer(waiting, {
      type: "recognition_retry",
      recognitionId: waiting.recognitionId,
    });
    expect(again.retry).toBeNull();
  });
});

function message(id: number, role: "user" | "assistant", content: string): ChatMessage {
  return {
    id,
    session_id: "session",
    role,
    content,
    quick_replies: [],
    nlu: null,
    created_at: "2026-11-12T00:00:00Z",
  };
}

describe("voice reply boundary", () => {
  const history = [message(1, "user", "노트북"), message(2, "assistant", "과거 답")];
  const current = [...history, message(3, "user", "노트북"), message(4, "assistant", "이번 답")];
  const boundary: VoiceReplyBoundary = {
    afterId: 2,
    text: "노트북",
    sawPending: false,
    completed: false,
  };

  it("does not consume loaded history in the same render as a new submission", () => {
    // The first GET may contain the exact same words as this new request.
    expect(findVoiceReply(history, { ...boundary, afterId: 0 }, null)).toBeNull();
    expect(findVoiceReply(current, boundary, null)).toBeNull();
  });

  it("accepts the current pair after observing pending followed by a settled response", () => {
    const observed = { ...boundary, sawPending: true };
    expect(findVoiceReply(current, observed, "노트북")).toBeNull();
    expect(findVoiceReply(history, observed, null)).toBeNull();
    expect(findVoiceReply(current, observed, null)?.content).toBe("이번 답");
  });

  it("handles a fast Promise response even if React never committed pending", () => {
    const completed = { ...boundary, completed: true };
    expect(findVoiceReply(history, completed, null)).toBeNull();
    expect(findVoiceReply(current, completed, null)?.id).toBe(4);
  });

  it("requires a matching new customer message followed by its own assistant reply", () => {
    const completed = { ...boundary, completed: true };
    expect(
      findVoiceReply([...history, message(3, "assistant", "관련 없는 답")], completed, null),
    ).toBeNull();
    expect(
      findVoiceReply(
        [...history, message(3, "user", "다른 질문"), message(4, "assistant", "다른 답")],
        completed,
        null,
      ),
    ).toBeNull();
    expect(
      findVoiceReply(
        [
          ...history,
          message(3, "user", "노트북"),
          message(4, "user", "다른 질문"),
          message(5, "assistant", "다른 답"),
        ],
        completed,
        null,
      ),
    ).toBeNull();
  });
});
