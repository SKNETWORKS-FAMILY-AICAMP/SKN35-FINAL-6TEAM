/** Voice conversation state. Time and browser events are supplied by the adapter. */
import type { ChatMessage } from "../../api/client";
import {
  asksQuestion,
  fixedEndpoint,
  type EndpointContext,
  type EndpointDecision,
  type EndpointPolicy,
  type EndpointRule,
  type FlushInfo,
} from "./endpointPolicy";
import { onlyReaction, turnIntent, type TurnIntent } from "./turnIntent";

export type VoicePhase = "idle" | "listening" | "transcribing" | "sending" | "speaking" | "error";

/** 읽는 것이 즉시 반응(ack)인지 실제 답(content)인지. 끼어들기와 화면 표시가 다르게 처리합니다. */
export type SpeakingKind = "ack" | "content";

export interface VoiceRequest {
  id: number;
  text: string;
  /** 앞 답을 기다리는 동안 들은 말을 줄 세웠다가 보낸 턴. 말 끝에서 보내기까지 앞 답을 기다린 시간이 들어 있습니다. */
  queued?: boolean;
}

/** 답을 기다리는 동안 들은 새 질문. 앞 답이 오면 바로 이어서 보냅니다. */
export interface QueuedTurn {
  text: string;
  /** 말 끝 판정 시각(ms). */
  at: number;
  rule: EndpointRule;
  delayMs: number;
}

/** 마지막 음성 턴을 보낸 근거. 시간 기록에만 씁니다. */
export interface SentEndpoint {
  turnId: number;
  /** 말 끝 판정 시각(ms). */
  at: number;
  rule: EndpointRule;
  delayMs: number;
  /** 말 끝 판정 B4 가 받아쓰기를 일찍 멈춰 정한 턴이면 그 사정. */
  flush?: FlushInfo;
}

export interface VoiceState {
  phase: VoicePhase;
  micEnabled: boolean;
  speechEnabled: boolean;
  finalText: string;
  interimText: string;
  error: string | null;
  recognitionId: number;
  recognitionBase: string;
  speechActive: boolean;
  silenceAt: number | null;
  /** silenceAt 을 정한 말 끝 판정. 전송할 때 시간 기록에 같이 남깁니다. */
  endpoint: EndpointDecision | null;
  awaitingReply: boolean;
  turnId: number;
  request: VoiceRequest | null;
  sentEndpoint: SentEndpoint | null;
  speechId: number;
  speakingText: string;
  speechQueue: string[];
  speakingKind: SpeakingKind | null;
  speakingTurn: number | null;
  /** 이 턴의 답을 기다리는 동안 즉시 반응을 읽어도 되는지. 답·글 전송·실패에서 지웁니다. */
  ackFor: number | null;
  /** 즉시 반응 중에 멈추거나 끼어든 턴. 그 답은 소리 없이 화면에만 둡니다. */
  silentReply: boolean;
  /**
   * 답을 기다리는 동안 고객이 취소한 턴. 상품 이름 확인이 아직 안 끝났으면 확인 질문을 하지 않고 처음 요청을 보냅니다.
   * 그만 읽기로 소리만 끈 턴(silentReply)은 확인 질문을 화면에 보입니다.
   */
  cancelled: boolean;
  /** 상태 줄에 잠깐 보여 줄 안내. 다음 말이나 전송에서 지웁니다. */
  notice: string | null;
  /** 진행 안내("아직 답을 만들고 있어요")를 이미 한 음성 턴. 한 턴에 한 번만 합니다. */
  progressFor: number | null;
  /** 고객이 읽기를 끊은 방법. 말소리로 끊었으면 barge_in, 그만 읽기·끝내기면 stopped. 다음 말이나 전송에서 지웁니다. */
  interruption: "barge_in" | "stopped" | null;
  /** error 가 한도(글자 수·사용량)에 걸린 것인지, 연결·장치 문제인지. */
  errorKind: "connection" | "limit" | null;
  /** 음성 인식이 끊겨 다시 켜기를 기다리는 중이면 몇 번째 시도인지. */
  retry: { attempt: number; max: number } | null;
  /** 답을 기다리는 동안 들은 새 질문. 앞 답(화면에만 둠)이 오면 바로 보냅니다. */
  queued: QueuedTurn | null;
  /** 마지막으로 받은 답(또는 화면이 먼저 알린 말)의 읽을 문장. '다시 말해 줘'에 씁니다. */
  lastReply: string[];
  /** 보내지 않고 끝낸 말의 수(스피커 소리, 맞장구, 바로 처리한 말, 줄 세운 말). 훅이 말 시각 기록을 비우는 데 씁니다. */
  dropped: number;
}

/** 고정 대기 정책(시험과 예전 동작). 가변 정책은 useVoiceConsultation 이 endpointDelay 로 만듭니다. */
export const SILENCE_MS = 1000;

/** 답을 기다리는 동안 '취소', '그만'이라고 하면 읽는 말과 화면 안내. 상담 요청은 서버에서 취소하지 않습니다. */
export const CANCEL_TEXT = "네, 앞 답은 읽지 않을게요.";
export const CANCEL_NOTICE = "앞 질문의 답은 오면 화면에만 둘게요. 다음 질문을 말씀하셔도 돼요.";
/** 답을 기다리는 동안 새 질문을 하면 읽는 말과 화면 안내. 서버는 한 번에 한 요청만 처리합니다. */
export const QUEUE_TEXT = "네, 이어서 볼게요.";
export const QUEUE_NOTICE = "앞 답은 화면에만 두고, 방금 말씀을 이어서 보낼게요.";
/** '고마워' 같은 인사에 서버를 부르지 않고 바로 하는 답. */
export const THANKS_TEXT = "천만에요. 더 궁금한 게 있으면 말씀해 주세요.";
export const REPEAT_WAIT_NOTICE = "답이 오면 바로 읽어 드릴게요.";
export const NOTHING_TO_REPEAT = "아직 다시 읽어 드릴 답이 없어요.";
export const SPEECH_OFF_REPEAT = "음성 답이 꺼져 있어요. 화면의 답을 봐 주세요.";
const LENGTH_ERROR =
  "한 번에 500자까지 보낼 수 있습니다. 짧게 다시 말하거나 글로 나누어 입력해 주세요.";
/** 음성 턴의 답이 이만큼 늦으면 한 번 말합니다. 요청은 실제로 처리 중이라 사실만 알립니다. */
export const PROGRESS_AFTER_MS = 10_000;
/**
 * 진행 안내는 두 문장으로 읽습니다. 첫 문장을 읽는 사이 답이 오면 둘째 문장은 건너뛰고 답을 읽습니다.
 * 10초를 넘긴 답은 대개 그 뒤 몇 초 안에 와서, 안내를 끝까지 읽으면 답이 그만큼 늦어집니다.
 */
export const PROGRESS_SENTENCES = ["아직 답을 만들고 있어요.", "조금만 기다려 주세요."] as const;
/** 상태 줄에 보이는 진행 안내 전체. */
export const PROGRESS_TEXT = PROGRESS_SENTENCES.join(" ");
/** 이만큼 늦으면 답을 소리로 읽지 않고 화면에만 둡니다. 상담 요청은 취소하지 않습니다. */
export const LATE_AFTER_MS = 90_000;
export const LATE_TEXT = "답이 많이 늦어지고 있어요. 답이 오면 화면에 글로 보여 드릴게요.";
export const END_NOTICE = "음성 상담을 끝냈어요. 마이크를 누르면 새로 시작해요.";

export interface VoiceReplyBoundary {
  afterId: number;
  text: string;
  sawPending: boolean;
  completed: boolean;
}

/** A loaded history alone cannot complete a newly submitted voice/text turn. */
export function findVoiceReply(
  messages: readonly ChatMessage[],
  boundary: VoiceReplyBoundary,
  pending: string | null,
): ChatMessage | null {
  if (pending !== null || (!boundary.sawPending && !boundary.completed)) return null;
  const userIndex = messages.findLastIndex(
    (message) =>
      message.role === "user" &&
      message.id > boundary.afterId &&
      message.content.trim() === boundary.text.trim(),
  );
  if (userIndex < 0) return null;
  const user = messages[userIndex];
  const reply = messages[userIndex + 1];
  return reply?.role === "assistant" && reply.id > user.id && reply.session_id === user.session_id
    ? reply
    : null;
}

/**
 * 화면이 먼저 알리는 말을 지금 읽어도 되는지. 고객이 말하는 중이거나 다른 답을 기다리면
 * 화면에만 두고 읽지 않습니다. 읽는 중이면 그 뒤에 잇습니다.
 */
export function canAnnounce(state: VoiceState): boolean {
  return (
    state.speechEnabled &&
    !state.awaitingReply &&
    !state.error &&
    state.phase !== "sending" &&
    state.phase !== "transcribing" &&
    !state.speechActive &&
    !(state.finalText + state.interimText).trim()
  );
}

export function initialVoiceState(): VoiceState {
  return {
    phase: "idle",
    micEnabled: false,
    speechEnabled: false,
    finalText: "",
    interimText: "",
    error: null,
    recognitionId: 0,
    recognitionBase: "",
    speechActive: false,
    silenceAt: null,
    endpoint: null,
    awaitingReply: false,
    turnId: 0,
    request: null,
    sentEndpoint: null,
    speechId: 0,
    speakingText: "",
    speechQueue: [],
    speakingKind: null,
    speakingTurn: null,
    ackFor: null,
    silentReply: false,
    cancelled: false,
    notice: null,
    progressFor: null,
    interruption: null,
    errorKind: null,
    retry: null,
    queued: null,
    lastReply: [],
    dropped: 0,
  };
}

export type VoiceAction =
  | { type: "mic"; enabled: boolean }
  | { type: "speech"; enabled: boolean }
  | { type: "result"; recognitionId: number; finalText: string; interimText: string; now: number }
  | { type: "activity"; recognitionId: number; speaking: boolean; now: number }
  /** flush 는 말 끝 판정 B4 가 받아쓰기를 일찍 멈춘 끝입니다. 들은 데까지를 말로 보고 바로 판정합니다. */
  | { type: "recognition_ended"; recognitionId: number; now: number; flush?: EndpointDecision }
  | { type: "recognition_retry"; recognitionId: number }
  /** 음성 인식이 잠깐 끊겨 attempt 번째로 다시 켜기를 기다립니다. */
  | { type: "retry_wait"; recognitionId: number; attempt: number; max: number }
  /**
   * echo 는 훅이 방금 읽은 문장과 견줘 정합니다(스피커 소리로 보이면 보내지 않음).
   * confirming 은 화면이 말로 한 승인·결제를 다시 묻고 답을 기다리는지입니다(localTurn).
   */
  | {
      type: "silence";
      recognitionId: number;
      deadline: number;
      now: number;
      echo?: boolean;
      confirming?: boolean;
    }
  | { type: "manual_send" }
  | { type: "ack_due"; turnId: number; text: string }
  | { type: "reply"; text: string; sentences?: string[] }
  | { type: "reply_missing" }
  /** 화면이 고객 말 없이 먼저 알리는 말(후보가 나왔다, 견적이 나왔다). */
  | { type: "announce"; sentences: string[] }
  | { type: "speech_ended"; speechId: number }
  | { type: "barge_in"; speechId: number }
  | { type: "stop_reading" }
  | {
      type: "failed";
      error: string;
      source: "recognition" | "synthesis" | "send";
      /** 글자 수·사용량 한도에 걸린 실패. 화면에 '이용 제한'으로 보입니다. */
      limit?: boolean;
    }
  | { type: "disabled" }
  /** 대화 칸이 잠깐 잠김(설계 수정 중 등). 듣던 말만 비우고 마이크·읽기 설정과 기다리던 답은 그대로 둡니다. */
  | { type: "hold" }
  /** 서버 받아쓰기(누르고 말하기)로 받은 글을 한 턴으로 보냅니다. confirming 은 silence 와 같습니다. */
  | { type: "spoken"; text: string; now: number; confirming?: boolean }
  | { type: "progress_due"; turnId: number }
  | { type: "reply_late"; turnId: number }
  | { type: "notice"; text: string | null }
  /** 음성 상담 끝내기. 마이크·읽기를 끄고 기다리던 답은 화면에만 둡니다. */
  | { type: "end" };

export function isListening(state: VoiceState): boolean {
  return state.micEnabled && (state.phase === "listening" || state.phase === "transcribing");
}

/** 보낸 말의 답을 기다리는 동안 듣는 중인지. 이때 들은 말은 맞장구, 취소, 새 질문으로 나눠 처리합니다. */
export function isWaitListening(state: VoiceState): boolean {
  return state.micEnabled && state.awaitingReply && state.phase === "sending";
}

/** 받아쓰기 결과를 받는 상태인지(평소 듣기와 답을 기다리며 듣기). */
export function hears(state: VoiceState): boolean {
  return isListening(state) || isWaitListening(state);
}

/** 답을 기다리며 듣는 중에 고객 말이 들어와 말 끝을 기다리는지. 이때 온 답은 말이 끝난 뒤에 처리합니다. */
export function heardWhileWaiting(state: VoiceState): boolean {
  return isWaitListening(state) && Boolean(state.finalText || state.interimText);
}

/** 답을 기다리며 듣는 중에 고객이 말을 시작했는지. 이때는 즉시 반응과 진행 안내를 읽지 않습니다. */
function talkingWhileWaiting(state: VoiceState): boolean {
  return heardWhileWaiting(state) || (isWaitListening(state) && state.speechActive);
}

/** 들은 말을 보내지 않고 끝냅니다. 받아쓰기는 새로 시작합니다. */
function drop(state: VoiceState, notice: string | null = state.notice): VoiceState {
  return {
    ...state,
    phase: isWaitListening(state) ? "sending" : state.micEnabled ? "listening" : "idle",
    recognitionId: state.recognitionId + 1,
    recognitionBase: "",
    finalText: "",
    interimText: "",
    speechActive: false,
    silenceAt: null,
    endpoint: null,
    retry: null,
    notice,
    dropped: state.dropped + 1,
  };
}

/** 고정 문장을 읽습니다. 읽기가 꺼져 있으면 그대로 둡니다(안내는 화면에 있습니다). */
function sayFixed(state: VoiceState, text: string, kind: SpeakingKind): VoiceState {
  if (!state.speechEnabled) return state;
  return {
    ...state,
    phase: "speaking",
    recognitionId: state.recognitionId + 1,
    speechId: state.speechId + 1,
    speakingText: text,
    speechQueue: [],
    speakingKind: kind,
    // 상담 턴의 답이 아니라 시간 기록에 넣지 않습니다.
    speakingTurn: null,
  };
}

/** 방금 답을 다시 읽습니다. 상담 서버는 부르지 않습니다. */
function sayAgain(state: VoiceState, sentences: readonly string[]): VoiceState {
  return {
    ...state,
    phase: "speaking",
    recognitionId: state.recognitionId + 1,
    speechId: state.speechId + 1,
    speakingText: sentences[0],
    speechQueue: sentences.slice(1),
    speakingKind: "content",
    speakingTurn: null,
    interruption: null,
  };
}

/** 줄 세운 질문을 보냅니다. 앞 답은 화면에만 두었고, 즉시 반응은 줄 세울 때 이미 했습니다. */
function sendQueued(state: VoiceState, queued: QueuedTurn): VoiceState {
  const turnId = state.turnId + 1;
  const sent: VoiceState = {
    ...state,
    turnId,
    awaitingReply: true,
    request: { id: turnId, text: queued.text, queued: true },
    sentEndpoint: { turnId, at: queued.at, rule: queued.rule, delayMs: queued.delayMs },
    queued: null,
    silentReply: false,
    cancelled: false,
    ackFor: null,
    notice: null,
    interruption: null,
  };
  // 줄 세울 때 한 짧은 답("네, 이어서 볼게요.")을 아직 읽는 중이면 끝까지 읽습니다. 다 읽으면 기다리며 듣습니다.
  if (state.phase === "speaking") return sent;
  return {
    ...sent,
    phase: "sending",
    recognitionId: state.recognitionId + 1,
    recognitionBase: "",
    finalText: "",
    interimText: "",
    speechActive: false,
    silenceAt: null,
    endpoint: null,
    speechId: state.speechId + 1,
    speakingText: "",
    speechQueue: [],
    speakingKind: null,
    speakingTurn: null,
  };
}

/**
 * 평소 듣는 중에 서버로 보내지 않고 바로 처리하는 짧은 말. 해당하지 않으면 null.
 * confirming: 화면이 말로 한 승인·결제를 다시 묻고 답을 기다리는 중. 이때 '잠깐만요', '그만', '고마워요'를 여기서
 * 버리면 확인이 남아 다음 '응'에 실행되므로 보내서 확인의 답으로 씁니다. '다시 말해 줘'는 질문을 다시 읽습니다.
 */
function localTurn(
  state: VoiceState,
  intent: TurnIntent | null,
  confirming = false,
): VoiceState | null {
  if (intent === "repeat") {
    const dropped = drop(state, null);
    if (!state.lastReply.length) return { ...dropped, notice: NOTHING_TO_REPEAT };
    if (!state.speechEnabled) return { ...dropped, notice: SPEECH_OFF_REPEAT };
    return sayAgain(dropped, state.lastReply);
  }
  if (confirming) return null;
  // 끼어들기로 읽기를 멈춘 뒤 들린 '그만'은 이미 처리됐습니다. 서버로 보내지 않습니다.
  if (intent === "stop") return { ...drop(state, null), interruption: "stopped" };
  if (intent === "thanks") return sayFixed(drop(state, THANKS_TEXT), THANKS_TEXT, "content");
  return null;
}

function resume(state: VoiceState): VoiceState {
  return {
    ...state,
    phase: state.micEnabled ? "listening" : "idle",
    recognitionId: state.recognitionId + 1,
    recognitionBase: "",
    finalText: "",
    interimText: "",
    speechActive: false,
    silenceAt: null,
    endpoint: null,
    speakingText: "",
    speechQueue: [],
    speakingKind: null,
    speakingTurn: null,
  };
}

/**
 * 읽기가 끝나거나 멈췄을 때 가는 곳은 여기 하나입니다.
 * 답을 아직 기다리면(즉시 반응만 읽은 경우) 듣기로 돌아가지 않고 '보내는 중'에 머뭅니다.
 */
function afterSpeech(state: VoiceState, invalidate: boolean): VoiceState {
  const base = invalidate ? { ...state, speechId: state.speechId + 1 } : state;
  if (!state.awaitingReply) return resume(base);
  return {
    ...base,
    phase: "sending",
    speakingText: "",
    speechQueue: [],
    speakingKind: null,
    speakingTurn: null,
  };
}

function fail(
  state: VoiceState,
  error: string,
  source: "recognition" | "synthesis" | "send",
  limit = false,
): VoiceState {
  return {
    ...state,
    phase: "error",
    error,
    errorKind: limit ? "limit" : "connection",
    interruption: null,
    retry: null,
    micEnabled: false,
    speechEnabled: source === "synthesis" ? false : state.speechEnabled,
    interimText: "",
    speechActive: false,
    silenceAt: null,
    endpoint: null,
    request: null,
    awaitingReply: false,
    recognitionId: state.recognitionId + 1,
    speechId: state.speechId + 1,
    speakingText: "",
    speechQueue: [],
    speakingKind: null,
    speakingTurn: null,
    ackFor: null,
    silentReply: false,
    cancelled: false,
    queued: null,
  };
}

/** 판정에 쓰는 앞뒤 사정. 기본 정책은 쓰지 않고 B4 만 씁니다. */
export function endpointContext(state: VoiceState): EndpointContext {
  return { listening: isListening(state), askedQuestion: asksQuestion(state.lastReply) };
}

export function createVoiceReducer(policy: EndpointPolicy) {
  function decide(state: VoiceState, text: string) {
    return policy(text, endpointContext(state));
  }

  function schedule(state: VoiceState, text: string, now: number) {
    const endpoint = decide(state, text);
    return { silenceAt: now + endpoint.delayMs, endpoint };
  }

  /**
   * 답을 기다리는 동안 들은 말. 맞장구와 인사는 넘기고, 취소면 앞 답을 화면에만 둡니다.
   * 그 밖의 말은 새 질문으로 보고 줄 세웠다가 앞 답이 오면 바로 보냅니다(앞 답은 읽지 않음).
   */
  function waitTurn(state: VoiceState, intent: TurnIntent | null, now: number): VoiceState {
    // "네 감사합니다"처럼 맞장구와 인사만 이어진 말도 새 질문이 아닙니다.
    if (intent === "backchannel" || intent === "thanks" || onlyReaction(state.finalText))
      return drop(state);
    if (intent === "repeat")
      return drop(state, state.silentReply ? state.notice : REPEAT_WAIT_NOTICE);
    if (intent === "cancel" || intent === "stop") {
      const cancelled = {
        ...drop(state, CANCEL_NOTICE),
        silentReply: true,
        cancelled: true,
        queued: null,
      };
      return sayFixed(cancelled, CANCEL_TEXT, "ack");
    }
    const text = state.queued ? `${state.queued.text} ${state.finalText}` : state.finalText;
    if (text.length > 500) return fail(state, LENGTH_ERROR, "recognition", true);
    const endpoint = state.endpoint ?? decide(state, state.finalText);
    const queued: VoiceState = {
      ...drop(state, QUEUE_NOTICE),
      silentReply: true,
      ackFor: null,
      queued: { text, at: now, rule: endpoint.rule, delayMs: endpoint.delayMs },
    };
    return sayFixed(queued, QUEUE_TEXT, "ack");
  }

  return function voiceReducer(state: VoiceState, action: VoiceAction): VoiceState {
    switch (action.type) {
      case "mic": {
        const occupied = state.phase === "speaking" || state.phase === "sending";
        return {
          ...state,
          micEnabled: action.enabled,
          error: null,
          errorKind: null,
          notice: null,
          interruption: null,
          retry: null,
          phase: occupied ? state.phase : action.enabled ? "listening" : "idle",
          recognitionId: state.recognitionId + 1,
          // 답을 기다리며 듣던 말은 마이크를 끄면 버립니다(보내지 않음).
          // 이미 줄 세운 질문(queued)은 "네, 이어서 볼게요."라고 답한 말이라 그대로 두고 앞 답이 오면 보냅니다.
          // 다 그만두려면 음성 상담 끝내기(end)를 누릅니다.
          finalText: action.enabled || state.awaitingReply ? "" : state.finalText,
          recognitionBase: "",
          interimText: "",
          speechActive: false,
          silenceAt: null,
          endpoint: null,
        };
      }
      case "speech": {
        const next: VoiceState = {
          ...state,
          speechEnabled: action.enabled,
          error: null,
          errorKind: null,
          phase: state.phase === "error" ? "idle" : state.phase,
          ackFor: action.enabled ? state.ackFor : null,
        };
        return !action.enabled && state.phase === "speaking" ? afterSpeech(next, true) : next;
      }
      case "result": {
        if (!hears(state) || action.recognitionId !== state.recognitionId) return state;
        const finalText = [state.recognitionBase, action.finalText.trim()]
          .filter(Boolean)
          .join(" ");
        const interimText = action.interimText.trim();
        // Recognition result lists are cumulative: replace the current session's text.
        if (state.finalText === finalText && state.interimText === interimText) return state;
        // 연속 받아쓰기(continuous)에서 Chrome 은 말이 끝났다는 신호(speechend)를 소리 받기를 마칠 때만
        // 보냅니다(엔진이 끝을 알리거나 조용히 15초가 지났을 때, DECISIONS 14절). 그 신호를 기다리면
        // 말을 마치고도 한참 보내지 않거나 아예 보내지 않습니다. 그래서 말하는 중인지는 잠정 글로 봅니다.
        // 잠정 글이 있으면 말하는 중이고, 들은 글이 다 확정됐으면 말을 멈춘 것으로 보고 규칙 대기를 셉니다.
        // 확정 뒤 이어 말하면 잠정 글이 다시 와서 기다림이 지워집니다.
        const speechActive = interimText ? true : finalText ? false : state.speechActive;
        const waiting = finalText && !interimText;
        return {
          ...state,
          finalText,
          interimText,
          speechActive,
          notice: finalText || interimText ? null : state.notice,
          interruption:
            (finalText || interimText) && state.interruption === "stopped"
              ? null
              : state.interruption,
          retry: null,
          // 답을 기다리며 듣는 중에는 '보내는 중'을 유지합니다(상태 줄은 기다리는 답을 계속 보여 줌).
          phase: isWaitListening(state)
            ? "sending"
            : finalText || interimText
              ? "transcribing"
              : "listening",
          ...(waiting
            ? schedule(state, finalText, action.now)
            : { silenceAt: null, endpoint: null }),
        };
      }
      case "activity": {
        if (!hears(state) || action.recognitionId !== state.recognitionId) return state;
        const waiting = !action.speaking && state.finalText && !state.interimText;
        return {
          ...state,
          speechActive: action.speaking,
          ...(waiting
            ? schedule(state, state.finalText, action.now)
            : { silenceAt: null, endpoint: null }),
        };
      }
      case "recognition_ended": {
        if (!hears(state) || action.recognitionId !== state.recognitionId) return state;
        // B4 가 일찍 멈춘 끝: 들은 데까지를 말로 보고 바로 판정합니다(보내기 전 확인은 silence 가 그대로 합니다).
        // 브라우저가 확정하지 못한 글도 그대로 씁니다. 그 사실은 시간 기록에 남깁니다.
        // 답을 기다리며 듣는 중에는 일찍 멈추지 않으므로 평소 듣기만 봅니다.
        // 받아쓰기는 여기서 다시 켜지 않습니다. 곧이어 보내거나 버리는 silence 가 한 번만 새로 켭니다.
        if (action.flush && isListening(state)) {
          const text = [state.finalText, state.interimText].filter(Boolean).join(" ");
          if (text) {
            const { flush } = action.flush;
            return {
              ...state,
              finalText: text,
              interimText: "",
              speechActive: false,
              silenceAt: action.now,
              endpoint: {
                ...action.flush,
                ...(flush ? { flush: { ...flush, interim: state.interimText !== "" } } : {}),
              },
            };
          }
        }
        if (state.interimText) {
          return fail(
            state,
            "말씀의 일부를 확정하지 못했습니다. 마이크를 다시 켜거나 글로 입력해 주세요.",
            "recognition",
          );
        }
        const kept =
          state.finalText && state.silenceAt !== null
            ? { silenceAt: state.silenceAt, endpoint: state.endpoint }
            : state.finalText
              ? schedule(state, state.finalText, action.now)
              : { silenceAt: null, endpoint: null };
        return {
          ...state,
          recognitionId: state.recognitionId + 1,
          recognitionBase: state.finalText,
          speechActive: false,
          ...kept,
        };
      }
      case "recognition_retry":
        if (!hears(state) || action.recognitionId !== state.recognitionId) return state;
        // 다시 켠 인식은 결과를 처음부터 셉니다. 이미 확정한 말은 앞에 붙여 두고, 확정 못 한 말은 버립니다.
        return {
          ...state,
          recognitionId: state.recognitionId + 1,
          recognitionBase: state.finalText,
          interimText: "",
          speechActive: false,
          retry: null,
        };
      case "retry_wait":
        if (!hears(state) || action.recognitionId !== state.recognitionId) return state;
        return {
          ...state,
          retry: { attempt: action.attempt, max: action.max },
          notice: `음성 인식 연결이 끊겨 다시 듣는 중이에요 (${action.attempt}/${action.max}).`,
        };
      case "silence": {
        if (
          !hears(state) ||
          action.recognitionId !== state.recognitionId ||
          state.silenceAt !== action.deadline ||
          action.now < action.deadline ||
          state.speechActive ||
          !state.finalText ||
          state.interimText
        )
          return state;
        // 방금 읽은 문장이 다시 들리면 스피커 소리로 보고 버립니다.
        if (action.echo) return drop(state);
        const intent = turnIntent(state.finalText);
        if (state.awaitingReply) return waitTurn(state, intent, action.now);
        const local = localTurn(state, intent, action.confirming);
        if (local) return local;
        if (state.finalText.length > 500) return fail(state, LENGTH_ERROR, "recognition", true);
        const turnId = state.turnId + 1;
        const endpoint = state.endpoint ?? decide(state, state.finalText);
        return {
          ...state,
          phase: "sending",
          // 보낸 말은 요청(request)에 있습니다. 기다리는 동안 새로 들을 말을 위해 비웁니다.
          finalText: "",
          interimText: "",
          recognitionBase: "",
          speechActive: false,
          silenceAt: null,
          endpoint: null,
          turnId,
          recognitionId: state.recognitionId + 1,
          awaitingReply: true,
          request: { id: turnId, text: state.finalText },
          sentEndpoint: {
            turnId,
            at: action.now,
            rule: endpoint.rule,
            delayMs: endpoint.delayMs,
            ...(endpoint.flush ? { flush: endpoint.flush } : {}),
          },
          ackFor: state.speechEnabled ? turnId : null,
          silentReply: false,
          cancelled: false,
          notice: null,
          interruption: null,
          retry: null,
        };
      }
      case "manual_send":
        return {
          ...state,
          phase: "sending",
          error: null,
          errorKind: null,
          notice: null,
          interruption: null,
          retry: null,
          awaitingReply: true,
          turnId: state.turnId + 1,
          finalText: "",
          interimText: "",
          recognitionBase: "",
          speechActive: false,
          silenceAt: null,
          endpoint: null,
          request: null,
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          speakingText: "",
          speechQueue: [],
          speakingKind: null,
          speakingTurn: null,
          // 글로 보낸 턴에는 즉시 반응을 하지 않습니다. 앞 턴의 타이머도 여기서 무효가 됩니다.
          ackFor: null,
          silentReply: false,
          cancelled: false,
          queued: null,
        };
      case "ack_due":
        // 기다리는 동안 고객이 말을 시작했으면 즉시 반응을 거릅니다.
        if (state.ackFor === action.turnId && talkingWhileWaiting(state))
          return { ...state, ackFor: null };
        if (
          state.phase !== "sending" ||
          !state.awaitingReply ||
          !state.speechEnabled ||
          state.ackFor !== action.turnId ||
          !action.text.trim()
        )
          return state;
        return {
          ...state,
          phase: "speaking",
          ackFor: null,
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          speakingText: action.text,
          speechQueue: [],
          speakingKind: "ack",
          speakingTurn: action.turnId,
        };
      case "reply": {
        // A late response must not interrupt dictation for a different turn.
        if (!state.speechEnabled && !state.awaitingReply) return state;
        const sentences = (action.sentences ?? [action.text]).filter((text) => text.trim());
        const next: VoiceState = {
          ...state,
          request: null,
          awaitingReply: false,
          error: null,
          errorKind: null,
          ackFor: null,
          interruption: null,
          lastReply: sentences.length ? sentences : state.lastReply,
        };
        // 기다리는 동안 새 질문을 들었으면 이 답은 화면에만 두고 그 질문을 바로 보냅니다.
        if (state.queued) return sendQueued(next, state.queued);
        if (state.silentReply) {
          const silent = { ...next, silentReply: false, cancelled: false };
          return state.phase === "speaking" ? silent : resume(silent);
        }
        if (!state.speechEnabled || !sentences.length) {
          return state.phase === "speaking" ? next : resume(next);
        }
        if (state.phase === "speaking")
          return { ...next, speechQueue: [...state.speechQueue, ...sentences] };
        return {
          ...next,
          phase: "speaking",
          recognitionId: state.recognitionId + 1,
          speechActive: false,
          silenceAt: null,
          endpoint: null,
          interimText: "",
          speechId: state.speechId + 1,
          speakingText: sentences[0],
          speechQueue: sentences.slice(1),
          speakingKind: "content",
          speakingTurn: state.turnId,
        };
      }
      case "announce": {
        const sentences = action.sentences.filter((text) => text.trim());
        if (!sentences.length || !canAnnounce(state)) return state;
        if (state.phase === "speaking")
          return {
            ...state,
            speechQueue: [...state.speechQueue, ...sentences],
            lastReply: [...state.lastReply, ...sentences],
          };
        return {
          ...state,
          lastReply: sentences,
          phase: "speaking",
          recognitionId: state.recognitionId + 1,
          silenceAt: null,
          endpoint: null,
          speechId: state.speechId + 1,
          speakingText: sentences[0],
          speechQueue: sentences.slice(1),
          speakingKind: "content",
          speakingTurn: null,
          interruption: null,
        };
      }
      case "reply_missing": {
        if (!state.awaitingReply) return state;
        const next: VoiceState = {
          ...state,
          awaitingReply: false,
          request: null,
          ackFor: null,
          silentReply: false,
          cancelled: false,
        };
        if (state.queued) return sendQueued(next, state.queued);
        return state.phase === "speaking" ? next : resume(next);
      }
      case "speech_ended": {
        if (state.phase !== "speaking" || action.speechId !== state.speechId) return state;
        // 진행 안내 첫 문장을 다 읽고도 답이 없을 때만 둘째 문장을 이어 읽습니다. 답을 기다리는 중이라 즉시 반응으로 둡니다.
        if (
          state.speakingKind === "ack" &&
          state.speakingText === PROGRESS_SENTENCES[0] &&
          state.awaitingReply &&
          !state.silentReply &&
          state.speechQueue.length === 0
        )
          return { ...state, speakingText: PROGRESS_SENTENCES[1], speechId: state.speechId + 1 };
        const [nextText, ...queue] = state.speechQueue;
        return nextText
          ? {
              ...state,
              speakingText: nextText,
              speechQueue: queue,
              speechId: state.speechId + 1,
              speakingKind: "content",
            }
          : afterSpeech(state, false);
      }
      case "barge_in": {
        if (state.phase !== "speaking" || action.speechId !== state.speechId || !state.micEnabled)
          return state;
        // 즉시 반응 중이면 반응만 끊고 기다리며 듣습니다. 들은 말(취소, 새 질문)에 따라 답을 읽을지 정합니다.
        return { ...afterSpeech(state, true), interruption: "barge_in" };
      }
      case "stop_reading":
        if (state.phase !== "speaking") return state;
        return state.awaitingReply
          ? { ...afterSpeech(state, true), silentReply: true, interruption: "stopped" }
          : { ...afterSpeech(state, true), interruption: "stopped" };
      case "failed":
        return fail(state, action.error, action.source, action.limit);
      case "hold":
        if (!hears(state)) return state;
        // 답을 기다리며 듣던 말이 없으면 그대로 둡니다(잠긴 동안 온 답도 읽습니다).
        if (
          isWaitListening(state) &&
          !state.finalText &&
          !state.interimText &&
          !state.speechActive &&
          state.silenceAt === null
        )
          return state;
        return {
          ...state,
          recognitionId: state.recognitionId + 1,
          recognitionBase: "",
          finalText: "",
          interimText: "",
          speechActive: false,
          silenceAt: null,
          endpoint: null,
        };
      case "spoken": {
        const text = action.text.trim();
        if (!text || state.awaitingReply) return state;
        const local = localTurn(
          { ...state, error: null, errorKind: null },
          turnIntent(text),
          action.confirming,
        );
        if (local) return local;
        if (text.length > 500) return fail(state, LENGTH_ERROR, "recognition", true);
        const turnId = state.turnId + 1;
        return {
          ...state,
          phase: "sending",
          error: null,
          errorKind: null,
          notice: null,
          interruption: null,
          retry: null,
          finalText: "",
          interimText: "",
          recognitionBase: "",
          speechActive: false,
          silenceAt: null,
          endpoint: null,
          turnId,
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          speakingText: "",
          speechQueue: [],
          speakingKind: null,
          speakingTurn: null,
          awaitingReply: true,
          request: { id: turnId, text },
          sentEndpoint: { turnId, at: action.now, rule: "push", delayMs: 0 },
          ackFor: state.speechEnabled ? turnId : null,
          silentReply: false,
          cancelled: false,
        };
      }
      case "progress_due": {
        // 음성으로 보낸 턴만. 글로 보낸 턴은 화면의 '보내는 중'으로 충분합니다.
        if (
          !state.awaitingReply ||
          state.request?.id !== action.turnId ||
          state.progressFor === action.turnId
        )
          return state;
        // 화면에만 둘 답(취소, 줄 세움)이면 진행 안내를 하지 않습니다.
        if (state.silentReply) return { ...state, progressFor: action.turnId };
        const noted: VoiceState = { ...state, progressFor: action.turnId, notice: PROGRESS_TEXT };
        if (state.phase !== "sending" || !state.speechEnabled || talkingWhileWaiting(state))
          return noted;
        return {
          ...noted,
          phase: "speaking",
          ackFor: null,
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          speakingText: PROGRESS_SENTENCES[0],
          speechQueue: [],
          speakingKind: "ack",
          speakingTurn: action.turnId,
        };
      }
      case "reply_late": {
        if (!state.awaitingReply || state.request?.id !== action.turnId || state.silentReply)
          return state;
        const late: VoiceState = { ...state, silentReply: true, ackFor: null, notice: LATE_TEXT };
        if (state.phase !== "sending" || !state.speechEnabled || talkingWhileWaiting(state))
          return late;
        return {
          ...late,
          phase: "speaking",
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          speakingText: LATE_TEXT,
          speechQueue: [],
          speakingKind: "ack",
          speakingTurn: action.turnId,
        };
      }
      case "notice":
        return state.notice === action.text ? state : { ...state, notice: action.text };
      case "end":
        return {
          ...initialVoiceState(),
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          turnId: state.turnId,
          notice: END_NOTICE,
          interruption: "stopped",
        };
      case "disabled":
        return {
          ...initialVoiceState(),
          recognitionId: state.recognitionId + 1,
          speechId: state.speechId + 1,
          turnId: state.turnId,
        };
    }
  };
}

/** 고정 1초 대기 리듀서. 시험과 예전 동작 비교용입니다. */
export const voiceReducer = createVoiceReducer(fixedEndpoint(SILENCE_MS));
