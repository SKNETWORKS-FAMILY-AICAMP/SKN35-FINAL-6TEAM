import { useCallback, useEffect, useRef, useState } from "react";
import type { QuickReplyIn } from "../../api/client";
import { createBrowserSpeech, microphonePermission, recognitionError } from "./browserSpeech";
import type { SpeechAdapter } from "./browserSpeech";
import type { ChatState } from "./chatState";
import { endpointDelay, type EndpointPolicy } from "./endpointPolicy";
import { createMicActivityDetector, type ActivityDetector } from "./micActivity";
import { speakable, splitSentences } from "./sentenceSplitter";
import { createServerSpeech } from "./serverSpeech";
import {
  TranscriptionCancelled,
  TranscriptionError,
  createServerTranscriber,
  type Transcriber,
} from "./serverTranscription";
import { shapeForSpeech } from "./speechShaping";
import { toSpoken, type ReadingEntry } from "./speechText";
import {
  createTranscriptChecker,
  looksLikeNewRequest,
  pickConfirmReply,
  resolveWithOutcome,
  type CheckOption,
  type PendingConfirm,
  type TranscriptChecker,
} from "./transcriptCheck";
import { createTranscriptCorrector, type TranscriptCorrector } from "./transcriptCorrection";
import { TurnTimer, type TurnMark } from "./turnTiming";
import { withInjectedRecognition } from "./voiceInject";
import {
  LATE_AFTER_MS,
  LATE_TEXT,
  PROGRESS_AFTER_MS,
  PROGRESS_SENTENCES,
  canAnnounce,
  createVoiceReducer,
  findVoiceReply,
  initialVoiceState,
  isListening,
  type SpeakingKind,
  type VoiceAction,
  type VoiceReplyBoundary,
} from "./voiceState";

/** 실험 화면과 시험에서 바꿔 끼우는 부품. 없으면 브라우저 기본값을 씁니다. */
export interface VoiceEngineOptions {
  speech?: SpeechAdapter;
  detector?: ActivityDetector;
  /** 끼어들기. 자기 목소리 오인 비율을 재기 전까지 기본은 끔입니다. */
  bargeIn?: boolean;
  timer?: TurnTimer;
  policy?: EndpointPolicy;
  /** 말 끝 판정 뒤 답이 이만큼 안 오면 즉시 반응을 읽습니다. null 이면 끕니다. */
  ackDelayMs?: number | null;
  /** browser 면 서버 음성이 켜져 있어도 브라우저 음성으로 읽습니다(?tts=browser). */
  tts?: "auto" | "browser";
  /** 개발 서버 전용 끝단 시험(?voice-inject). 받아쓰기만 시험이 넣는 글로 바꿉니다. */
  injectRecognition?: boolean;
  /** 누르고 말하기 녹음기. 시험에서 바꿔 끼웁니다. */
  transcriber?: Transcriber;
  /** 받아쓴 글 교정기. 넣으면 서버 설정과 상관없이 씁니다(시험·실험 화면). */
  corrector?: TranscriptCorrector;
  /** 받아쓴 글 확인기(상품 이름 정규화·카탈로그 연결). 있으면 교정기 대신 씁니다. */
  checker?: TranscriptChecker;
  /** 말하기용 다듬기(기본 켬). 끄면 답 전체를 읽습니다(전후 비교용). */
  shapeSpeech?: boolean;
  /** 진행 안내·늦은 답 기준(ms). 시험에서 줄입니다. */
  progressAfterMs?: number;
  lateAfterMs?: number;
}

interface Options {
  chat: ChatState;
  /** 음성 턴의 말이 처음 들린 때. 화면 명령이 그때의 화면을 기억해 둡니다. */
  onSpeechStart?: () => void;
  /** spoken: 말로 한 턴인지. 글을 돌려주면 화면이 바로 처리한 것이라 그 글을 답으로 읽습니다. */
  onSend: (
    text: string,
    quickReply: QuickReplyIn | null,
    spoken: boolean,
  ) => void | Promise<unknown>;
  disabled: boolean;
  paused?: boolean;
  engine?: VoiceEngineOptions;
  /** 상담 세션의 음성 경로. 있으면 서버 음성과 상품 이름 사전을 씁니다. */
  speechEndpoint?: string;
  /** 상담 세션의 받아쓰기 경로. 서버가 켜 두었을 때만 누르고 말하기를 보입니다. */
  transcriptionEndpoint?: string;
  /** 받아쓴 글 교정 경로. 서버가 켜 두었을 때만 음성 턴을 보내기 전에 거칩니다. */
  correctionEndpoint?: string;
  /** 받아쓴 글 확인 경로. 있으면 음성 턴마다 상품 이름을 확인하고, 교정도 서버가 필요할 때 거칩니다. */
  checkEndpoint?: string;
}

/** 확인이 이보다 오래 걸릴 때만 '다듬는 중' 말풍선을 띄웁니다(보통 수십 ms 라 깜빡이지 않게). */
const CHECK_BUBBLE_MS = 300;
export const CONFIRM_RETRY_TEXT =
  "그럼 모델 이름을 한 번 더 말씀해 주시거나, 아래 입력칸에 적어 주세요.";
/** 후보가 여럿인데 "네"처럼 어느 쪽인지 알 수 없게 답했을 때. */
export const CONFIRM_WHICH_TEXT = "어느 쪽인지 모델 이름이나 첫 번째, 두 번째처럼 말씀해 주세요.";
/** 같은 확인을 이만큼 다시 물어도 풀리지 않으면 처음 요청을 들은 그대로 보냅니다. */
const CONFIRM_MAX_RETRIES = 2;

type ActiveTurn = VoiceReplyBoundary & { turnId: number };

/** 즉시 반응. 짧게(1초 안쪽) 두고 대화 기록에는 남기지 않습니다.
 * 백엔드 app/voice/speech.py 의 ACK_TEXTS 와 같아야 합니다(답 전 세션이 서버 음성으로 읽을 수 있는 문장). */
export const ACKS = ["네, 잠시만요.", "네, 확인할게요.", "네, 알겠어요.", "좋아요, 잠시만요."];
/** 미리 받아 두는 고정 문장 전체. 백엔드 ACK_TEXTS 와 같습니다. */
export const FIXED_PHRASES = [...ACKS, ...PROGRESS_SENTENCES, LATE_TEXT, CONFIRM_RETRY_TEXT];
export const ACK_DELAY_MS = 350;
/** 끼어든 직후 브라우저가 인식을 끊으면(aborted) 이 안에서 한 번만 다시 켭니다. */
const RETRY_WINDOW_MS = 2000;
/** 받아쓰기 일시 오류(연결 끊김) 뒤 다시 듣기까지 기다리는 시간. 넘으면 실패로 알립니다. */
export const RECOGNITION_RETRY_MS = [1000, 2000, 4000];

const noop = () => {};

export function useVoiceConsultation({
  chat,
  onSend,
  onSpeechStart,
  disabled,
  paused,
  engine,
  speechEndpoint,
  transcriptionEndpoint,
  correctionEndpoint,
  checkEndpoint,
}: Options) {
  const [adapter] = useState<SpeechAdapter>(() => {
    if (engine?.speech) return engine.speech;
    const plain = createBrowserSpeech();
    const browser = engine?.injectRecognition ? withInjectedRecognition(plain) : plain;
    if (!speechEndpoint) return browser;
    return createServerSpeech({
      endpoint: speechEndpoint,
      fallback: browser,
      forceBrowser: engine?.tts === "browser",
    });
  });
  const [transcriber] = useState<Transcriber | null>(
    () =>
      engine?.transcriber ??
      (transcriptionEndpoint ? createServerTranscriber({ endpoint: transcriptionEndpoint }) : null),
  );
  const [corrector] = useState<TranscriptCorrector | null>(
    () =>
      engine?.corrector ??
      (correctionEndpoint ? createTranscriptCorrector({ endpoint: correctionEndpoint }) : null),
  );
  /** 교정을 쓸지. 서버가 켜 두었거나 시험이 교정기를 넣었을 때만 켭니다. */
  const correctionOn = useRef(engine?.corrector !== undefined);
  const [serverCorrection, setServerCorrection] = useState(engine?.corrector !== undefined);
  /** 고치는 중인 받아쓴 글. 화면에 '다듬는 중' 말풍선으로 보입니다. */
  const [correcting, setCorrecting] = useState<string | null>(null);
  const [checker] = useState<TranscriptChecker | null>(
    () =>
      engine?.checker ??
      (checkEndpoint ? createTranscriptChecker({ endpoint: checkEndpoint }) : null),
  );
  /** 보내기 전에 고객에게 확인 중인 상품 이름. 다음 음성 턴은 이 질문의 답으로 받습니다. */
  const confirmRef = useRef<PendingConfirm | null>(null);
  const [confirming, setConfirming] = useState<PendingConfirm | null>(null);
  /** 확인이 거듭 실패하면 글 입력을 권합니다. 보내면 지웁니다. */
  const [textSuggested, setTextSuggested] = useState(false);
  const [detector] = useState<ActivityDetector>(
    () => engine?.detector ?? createMicActivityDetector(),
  );
  const [timer] = useState(() => engine?.timer ?? new TurnTimer());
  const [reducer] = useState(() => createVoiceReducer(engine?.policy ?? endpointDelay));
  const bargeIn = engine?.bargeIn ?? false;
  const ackDelayOption = engine?.ackDelayMs;
  const progressAfter = engine?.progressAfterMs ?? PROGRESS_AFTER_MS;
  const lateAfter = engine?.lateAfterMs ?? LATE_AFTER_MS;
  const shapeSpeech = engine?.shapeSpeech !== false;
  const [state, setState] = useState(() => initialVoiceState());
  const [bargeInError, setBargeInError] = useState<string | null>(null);
  // Synchronous transitions invalidate old browser callbacks before React commits.
  const current = useRef(state);
  const mounted = useRef(true);
  const stopRecognition = useRef<() => void>(noop);
  const stopSpeech = useRef<() => void>(noop);
  const lastSent = useRef(0);
  const activeTurn = useRef<ActiveTurn | null>(null);
  /**
   * 보낼 글을 아직 확인하는 중인 음성 턴(상품 이름 확인, 받아쓴 글 교정). 그동안 새로 들린 말은 화면 범위를 다시
   * 잡지 않습니다. 확인을 마치고 보내는 글은 처음 말을 시작한 화면에서 한 요청이기 때문입니다.
   */
  const unsentVoiceTurn = useRef<ActiveTurn | null>(null);
  const [completionRevision, setCompletionRevision] = useState(0);
  const seen = useRef(
    new Set(chat.messages.map((message) => `${message.session_id}:${message.id}`)),
  );
  /** 화면이 먼저 알린 줄 가운데 이미 본 것. 처음 열 때 있던 줄은 읽지 않습니다. */
  const announced = useRef(
    new Set(chat.messages.map((message) => `${message.session_id}:${message.id}`)),
  );
  /** 아직 보내지 않은 말의 시작·끝 시각. 보낼 때 시간 기록으로 옮깁니다. */
  const draft = useRef<{ start?: number; end?: number; transcribed?: number }>({});
  const utteranceStartedAt = useRef<number | null>(null);
  const lastContentEnd = useRef<{ turn: number; at: number } | null>(null);
  const bargedInAt = useRef(0);
  const retried = useRef(false);
  /** 받아쓰기 일시 오류로 다시 들은 횟수. 말을 받으면 0 으로 돌립니다. */
  const transientRetries = useRef(0);
  /** 상품 이름 사전. 읽는 도중에 바뀌어도 그 문장을 다시 읽지 않게 ref 로 둡니다. */
  const dictionary = useRef<readonly ReadingEntry[]>([]);
  const unlocked = useRef(false);
  const [serverVoice, setServerVoice] = useState(false);
  const [serverTranscription, setServerTranscription] = useState(false);
  const [recording, setRecording] = useState(false);
  /** 누르고 말하기: 마이크를 여는 중(권한 창 포함)이면 true. 그동안 버튼을 막습니다. */
  const [talkStarting, setTalkStarting] = useState(false);
  /** 누르고 말하기 회차. 끝내기·새 녹음에서 올려 늦게 끝난 받아쓰기를 버립니다. */
  const talkGeneration = useRef(0);
  const finishing = useRef(false);
  /** 마이크를 켠 뒤 소리를 받기 시작했는지. 그 전까지 화면에 '연결 중'을 보입니다. */
  const [micReady, setMicReady] = useState(false);
  /** 지금 읽기에서 실제로 소리가 난 종류. 답 소리가 나기 전에는 화면에 '답변 준비 중'으로 보입니다. */
  const [audibleKind, setAudibleKind] = useState<SpeakingKind | null>(null);
  /** 상담 서버로 넘긴 마지막 턴. 그 전까지 음성 턴은 '질문 이해 중'입니다. */
  const [sentTurn, setSentTurn] = useState(0);
  /** 누르고 말하기로 녹음한 말을 글로 바꾸는 중. */
  const [converting, setConverting] = useState(false);
  /** 서버 음성은 영문 이름을 원문대로 받고(숫자만 말로), 브라우저 음성은 전부 말로 바꾼 글을 받습니다. */
  const spoken = useCallback(
    (text: string) =>
      toSpoken(text, dictionary.current, { keepNames: adapter.keepsNames?.() === true }),
    [adapter],
  );
  const browserSpoken = useCallback((text: string) => toSpoken(text, dictionary.current), []);

  const prepareAcks = useCallback(() => {
    for (const phrase of FIXED_PHRASES) adapter.prepare?.(spoken(phrase), { keep: true });
  }, [adapter, spoken]);

  /** 읽기를 멈추고 미리 받은 문장도 버립니다(즉시 반응은 남김). */
  const cancelSpeech = useCallback(() => {
    stopSpeech.current();
    adapter.cancelAll?.();
  }, [adapter]);

  function unlock() {
    unlocked.current = true;
    adapter.unlock?.();
    prepareAcks();
  }

  const dispatch = useCallback(
    (action: VoiceAction) => {
      if (!mounted.current) return;
      const next = reducer(current.current, action);
      if (next !== current.current) {
        current.current = next;
        setState(next);
      }
    },
    [reducer],
  );

  const transmit = useCallback(
    /**
     * byVoice: 받아쓴 말이라 보내기 전에 검사와 교정을 거치는지.
     * fromSpeech: 말로 한 요청인지. 화면 명령은 말을 시작한 화면과 견줍니다. 확인 카드에서 고른 후보처럼
     * 검사 없이 보내는 말도 여기에 듭니다.
     */
    (
      text: string,
      quickReply: QuickReplyIn | null,
      turnId: number,
      byVoice: boolean,
      fromSpeech = byVoice,
    ) => {
      const turn: ActiveTurn = {
        afterId: chat.messages.reduce((id, message) => Math.max(id, message.id), 0),
        text,
        sawPending: false,
        completed: false,
        turnId,
      };
      activeTurn.current = turn;
      unsentVoiceTurn.current = byVoice ? turn : null;
      stopRecognition.current();
      cancelSpeech();
      const failed = () => {
        if (activeTurn.current !== turn) return;
        activeTurn.current = null;
        dispatch({
          type: "failed",
          source: "send",
          error: "메시지를 보내지 못했습니다. 연결을 확인하고 글로 다시 보내 주세요.",
        });
      };
      // 상담 서버를 거치지 않은 답(확인 질문, 화면 명령의 결과)을 답처럼 문장마다 읽습니다.
      const answer = (text: string) => {
        const sentences = splitSentences(text).map(speakable).filter(Boolean);
        if (current.current.speechEnabled && !current.current.silentReply) {
          for (const sentence of sentences.slice(0, 2)) adapter.prepare?.(spoken(sentence));
        }
        dispatch({ type: "reply", text, sentences });
      };
      const send = (finalText: string) => {
        if (!mounted.current || activeTurn.current !== turn) return;
        if (unsentVoiceTurn.current === turn) unsentVoiceTurn.current = null;
        turn.text = finalText;
        setSentTurn(turnId);
        timer.mark(turnId, "requestSent", Date.now());
        try {
          void Promise.resolve(onSend(finalText, quickReply, fromSpeech))
            .then((screenReply) => {
              if (!mounted.current || activeTurn.current !== turn) return;
              // 화면이 바로 처리한 말이면 상담 서버 답을 기다리지 않고 화면이 준 답을 읽습니다.
              if (typeof screenReply === "string") {
                activeTurn.current = null;
                answer(screenReply);
                return;
              }
              turn.completed = true;
              // Also observe a fast response whose pending state React batched away.
              setCompletionRevision((revision) => revision + 1);
            })
            .catch(failed);
        } catch {
          failed();
        }
      };
      const ask = (pending: PendingConfirm, question: string) => {
        activeTurn.current = null;
        confirmRef.current = pending;
        setConfirming(pending);
        if (pending.retries > 0) setTextSuggested(true);
        timer.mark(turnId, "confirmAsked", Date.now());
        // 질문은 답처럼 문장마다 읽고, 읽은 뒤 다시 듣습니다. 상담 서버로는 아무것도 보내지 않습니다.
        answer(question);
      };
      const settle = (finalText: string) => {
        confirmRef.current = null;
        setConfirming(null);
        setTextSuggested(false);
        send(finalText);
      };
      // 확인 질문의 답을 풀지 못했습니다. 처음 요청(base)은 지키고 다시 묻습니다.
      const reask = (pending: PendingConfirm, vague: boolean) => {
        if (pending.retries >= CONFIRM_MAX_RETRIES) {
          // 세 번째에도 풀리지 않으면 처음 요청을 들은 그대로 보냅니다. 없는 상품이면 상담 직원이 그렇게 답합니다.
          settle(pending.base);
          return;
        }
        const question = !vague
          ? CONFIRM_RETRY_TEXT
          : pending.options.length > 1
            ? CONFIRM_WHICH_TEXT
            : pending.options.length
              ? pending.question
              : CONFIRM_RETRY_TEXT;
        ask({ ...pending, retries: pending.retries + 1 }, question);
      };
      if (!byVoice) {
        if (confirmRef.current) {
          confirmRef.current = null;
          setConfirming(null);
        }
        setTextSuggested(false);
        send(text);
        return;
      }
      if (checker) {
        const pending = confirmRef.current;
        if (pending) {
          const reply = pickConfirmReply(text, pending);
          if (reply?.kind === "option") {
            settle(reply.option.text);
            return;
          }
          if (reply) {
            reask(pending, reply.kind === "vague");
            return;
          }
        }
        timer.mark(turnId, "correctionStart", Date.now());
        const bubble = setTimeout(() => {
          if (mounted.current && activeTurn.current === turn) setCorrecting(text);
        }, CHECK_BUBBLE_MS);
        void checker(text).then((outcome) => {
          clearTimeout(bubble);
          if (mounted.current) setCorrecting((shown) => (shown === text ? null : shown));
          if (activeTurn.current !== turn) return;
          timer.mark(turnId, "corrected", Date.now());
          timer.check(turnId, { ...outcome, confirm: outcome.confirm !== null });
          if (pending) {
            const resolved = resolveWithOutcome(pending, outcome);
            if (resolved) {
              settle(resolved);
              return;
            }
            // 다시 알아듣지 못했거나 확인이 실패했으면 처음 질문을 다시 묻습니다. 새 요청으로 보이면 그 말을 보냅니다.
            if (!looksLikeNewRequest(text, outcome)) {
              reask(pending, false);
              return;
            }
          }
          if (outcome.confirm) {
            ask(
              { ...outcome.confirm, base: outcome.normalized, retries: 0 },
              outcome.confirm.question,
            );
            return;
          }
          settle(outcome.text);
        });
        return;
      }
      if (!corrector || !correctionOn.current) {
        send(text);
        return;
      }
      // 받아쓴 글을 고친 뒤 보냅니다. 그동안 즉시 반응은 그대로 읽습니다(여기서 읽기를 다시 끊지 않습니다).
      timer.mark(turnId, "correctionStart", Date.now());
      setCorrecting(text);
      void corrector(text).then((fixed) => {
        if (mounted.current) setCorrecting((shown) => (shown === text ? null : shown));
        if (activeTurn.current !== turn) return;
        timer.mark(turnId, "corrected", Date.now());
        send(fixed);
      });
    },
    [adapter, cancelSpeech, chat.messages, checker, corrector, dispatch, onSend, spoken, timer],
  );

  useEffect(() => {
    mounted.current = true;
    // 새로고침 전에 남은 읽기 큐가 있으면 비웁니다.
    adapter.reset?.();
    return () => {
      mounted.current = false;
      stopRecognition.current();
      cancelSpeech();
      transcriber?.cancel();
      // 화면을 떠나면 오디오 장치도 놓습니다(세션이 바뀌어 다시 마운트될 때 장치가 쌓이지 않게).
      adapter.release?.();
    };
  }, [adapter, cancelSpeech, transcriber]);

  // 서버 음성을 쓸 수 있는지와 상품 이름 사전을 받아 둡니다.
  useEffect(() => {
    if (!adapter.load) return;
    let live = true;
    void adapter.load().then((status) => {
      if (!live || !status) return;
      dictionary.current = status.dictionary;
      setServerVoice(status.enabled);
      setServerTranscription(status.transcription === true && transcriber?.supported === true);
      if (status.correction === true && corrector) {
        correctionOn.current = true;
        setServerCorrection(true);
      }
      if (status.enabled && unlocked.current) prepareAcks();
    });
    return () => {
      live = false;
    };
  }, [adapter, corrector, prepareAcks, transcriber]);

  // 대화 칸이 잠기면(설계 수정 중 등) 듣기만 멈춥니다. 마이크·읽기 설정과 기다리던 답은 그대로 두고,
  // 잠김이 풀리면 다시 듣습니다. 잠긴 동안에 온 답도 읽습니다.
  useEffect(() => {
    if (!disabled) return;
    stopRecognition.current();
    // 듣던 말은 버리므로 그 시각도 버립니다. 답을 기다리는 중이면 이미 보낸 턴이라 그대로 둡니다.
    if (isListening(current.current)) draft.current = {};
    dispatch({ type: "hold" });
  }, [disabled, dispatch]);

  // 말을 시작한 화면을 화면 명령에 알립니다. 확인 질문이 걸려 있거나 보낼 글을 확인하는 중이면 알리지 않습니다.
  // 그 답이나 확인을 마친 글은 처음 말을 시작한 화면의 요청이라 그 화면과 견줘야 합니다.
  const markSpeechStart = useCallback(() => {
    const unsent = unsentVoiceTurn.current;
    if (confirmRef.current || (unsent && unsent === activeTurn.current)) return;
    onSpeechStart?.();
  }, [onSpeechStart]);

  const listening =
    isListening(state) && !disabled && !paused && chat.pending === null && !recording;
  useEffect(() => {
    if (!listening) return;
    const recognitionId = state.recognitionId;
    stopSpeech.current();
    let erred = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let started = false;
    const begin = () => {
      if (!started) markSpeechStart();
      started = true;
    };
    const stop = adapter.listen({
      result: (finalText, interimText) => {
        const now = Date.now();
        if (finalText || interimText) {
          begin();
          draft.current.start ??= now;
          draft.current.end = now;
          transientRetries.current = 0;
        }
        dispatch({ type: "result", recognitionId, finalText, interimText, now });
      },
      activity: (speaking) => {
        const now = Date.now();
        if (speaking) {
          begin();
          draft.current.start ??= now;
        } else if (draft.current.start !== undefined) draft.current.end = now;
        dispatch({ type: "activity", recognitionId, speaking, now });
      },
      ready: () => {
        if (current.current.recognitionId === recognitionId) setMicReady(true);
      },
      ended: () => {
        // 일시 오류 뒤의 끝 신호는 무시합니다. 다시 듣기는 아래 타이머가 합니다.
        if (!erred) dispatch({ type: "recognition_ended", recognitionId, now: Date.now() });
      },
      failed: (error, retryable) => {
        if (current.current.recognitionId !== recognitionId || !isListening(current.current))
          return;
        const attempt = transientRetries.current;
        if (retryable && attempt < RECOGNITION_RETRY_MS.length) {
          erred = true;
          transientRetries.current = attempt + 1;
          dispatch({
            type: "retry_wait",
            recognitionId,
            attempt: attempt + 1,
            max: RECOGNITION_RETRY_MS.length,
          });
          retryTimer = setTimeout(() => {
            dispatch({ type: "recognition_retry", recognitionId });
            dispatch({ type: "notice", text: null });
          }, RECOGNITION_RETRY_MS[attempt]);
          return;
        }
        transientRetries.current = 0;
        dispatch({ type: "failed", source: "recognition", error });
      },
      interrupted: () => {
        if (current.current.recognitionId !== recognitionId || !isListening(current.current))
          return;
        // 끼어든 직후 다시 켠 인식이 끊긴 경우만 한 번 더 켭니다. 그 밖에는 예전처럼 실패로 알립니다.
        if (!retried.current && Date.now() - bargedInAt.current < RETRY_WINDOW_MS) {
          retried.current = true;
          dispatch({ type: "recognition_retry", recognitionId });
          return;
        }
        dispatch({
          type: "failed",
          source: "recognition",
          error: "음성 인식이 중단되었습니다. 마이크를 다시 켜거나 글로 입력해 주세요.",
        });
      },
    });
    stopRecognition.current = stop;
    return () => {
      clearTimeout(retryTimer);
      stop();
      stopRecognition.current = noop;
    };
  }, [adapter, dispatch, listening, state.recognitionId, markSpeechStart]);

  useEffect(() => {
    if (!listening || state.silenceAt === null) return;
    const deadline = state.silenceAt;
    const recognitionId = state.recognitionId;
    const timeout = setTimeout(
      () => {
        dispatch({ type: "silence", recognitionId, deadline, now: Date.now() });
      },
      Math.max(0, deadline - Date.now()),
    );
    return () => clearTimeout(timeout);
  }, [dispatch, listening, state.recognitionId, state.silenceAt]);

  useEffect(() => {
    const request = state.request;
    if (!request || request.id <= lastSent.current || disabled) return;
    lastSent.current = request.id;
    const sent = state.sentEndpoint?.turnId === request.id ? state.sentEndpoint : null;
    const push = sent?.rule === "push";
    const marks: Partial<Record<TurnMark, number>> = {};
    if (draft.current.start !== undefined) marks.speechStart = draft.current.start;
    if (draft.current.end !== undefined) marks.speechEnd = draft.current.end;
    if (draft.current.transcribed !== undefined) marks.transcribed = draft.current.transcribed;
    if (sent) marks.endpoint = sent.at;
    timer.begin(
      request.id,
      push ? "push" : "voice",
      marks,
      sent && !push ? { rule: sent.rule, delayMs: sent.delayMs } : null,
    );
    draft.current = {};
    transmit(request.text, null, request.id, true);
  }, [disabled, transmit, state.request, state.sentEndpoint, timer]);

  // 즉시 반응: 음성으로 보낸 턴의 답이 늦으면 짧은 말을 먼저 읽습니다.
  const ackDelay =
    ackDelayOption !== undefined
      ? ackDelayOption
      : adapter.voiceLocality?.() === "remote"
        ? 0
        : ACK_DELAY_MS;
  useEffect(() => {
    if (state.phase !== "sending" || state.ackFor === null || !state.speechEnabled) return;
    if (ackDelay === null) return;
    const turnId = state.ackFor;
    const timeout = setTimeout(() => {
      dispatch({ type: "ack_due", turnId, text: ACKS[turnId % ACKS.length] });
    }, ackDelay);
    return () => clearTimeout(timeout);
  }, [ackDelay, dispatch, state.ackFor, state.phase, state.speechEnabled]);

  // 음성으로 보낸 턴의 답이 늦을 때: 10초에 한 번 진행 안내, 90초가 지나면 답을 화면에만 둡니다.
  const waitingTurn = state.awaitingReply ? (state.request?.id ?? null) : null;
  useEffect(() => {
    if (waitingTurn === null) return;
    const progress = setTimeout(() => {
      timer.flag(waitingTurn, "progress");
      dispatch({ type: "progress_due", turnId: waitingTurn });
    }, progressAfter);
    const late = setTimeout(() => {
      timer.flag(waitingTurn, "late");
      dispatch({ type: "reply_late", turnId: waitingTurn });
    }, lateAfter);
    return () => {
      clearTimeout(progress);
      clearTimeout(late);
    };
  }, [dispatch, lateAfter, progressAfter, timer, waitingTurn]);

  useEffect(() => {
    const fresh = chat.messages.filter(
      (message) => !seen.current.has(`${message.session_id}:${message.id}`),
    );
    if (chat.pending !== null) {
      if (activeTurn.current?.text === chat.pending) activeTurn.current.sawPending = true;
      if (!current.current.awaitingReply) {
        stopRecognition.current();
        cancelSpeech();
        dispatch({ type: "manual_send" });
      }
      return;
    }
    for (const message of fresh) seen.current.add(`${message.session_id}:${message.id}`);
    const turn = activeTurn.current;
    if (
      chat.error &&
      current.current.awaitingReply &&
      turn &&
      (turn.sawPending || turn.completed)
    ) {
      activeTurn.current = null;
      dispatch({
        type: "failed",
        source: "send",
        error: chat.error,
        limit: chat.errorStatus === 429,
      });
      return;
    }
    if (!current.current.awaitingReply) return;
    // Speak a reply only for the active user submission.
    if (turn) {
      const reply = findVoiceReply(chat.messages, turn, chat.pending);
      if (reply) {
        activeTurn.current = null;
        timer.mark(turn.turnId, "firstReply", Date.now());
        // 화면 글은 그대로 두고, 읽을 글만 앞부분으로 줄입니다(되묻기는 첫 질문까지).
        const shaped = !shapeSpeech
          ? { text: reply.content, truncated: false }
          : shapeForSpeech(reply.content);
        if (shaped.truncated) timer.flag(turn.turnId, "shortened");
        const sentences = splitSentences(shaped.text).map(speakable).filter(Boolean);
        // 즉시 반응을 읽는 중에도 첫 두 문장은 바로 받기 시작합니다.
        if (current.current.speechEnabled && !current.current.silentReply) {
          for (const sentence of sentences.slice(0, 2)) adapter.prepare?.(spoken(sentence));
        }
        dispatch({ type: "reply", text: reply.content, sentences });
        return;
      }
      // 요청은 끝났는데 짝이 되는 답이 없으면(서버가 문장을 바꿨거나 보내지 못함) 기다림을 풉니다.
      if (turn.completed) {
        activeTurn.current = null;
        dispatch({ type: "reply_missing" });
      }
      return;
    }
    // 이 훅을 거치지 않고 보낸 요청이 끝났으면 기다림을 풉니다.
    dispatch({ type: "reply_missing" });
  }, [
    adapter,
    cancelSpeech,
    chat.error,
    chat.errorStatus,
    chat.messages,
    chat.pending,
    completionRevision,
    dispatch,
    shapeSpeech,
    spoken,
    timer,
  ]);

  // 화면이 고객 말 없이 먼저 알리는 줄(후보가 나왔다, 견적이 나왔다)을 읽습니다.
  // 지금 읽을 수 없으면 화면에만 두고, 나중에 몰아 읽지 않습니다.
  useEffect(() => {
    const fresh = chat.messages.filter(
      (message) =>
        message.announce && !announced.current.has(`${message.session_id}:${message.id}`),
    );
    if (!fresh.length) return;
    for (const message of fresh) announced.current.add(`${message.session_id}:${message.id}`);
    if (!canAnnounce(current.current)) return;
    const sentences = fresh.flatMap((message) =>
      splitSentences(shapeSpeech ? shapeForSpeech(message.content).text : message.content)
        .map(speakable)
        .filter(Boolean),
    );
    for (const sentence of sentences.slice(0, 2)) adapter.prepare?.(spoken(sentence));
    dispatch({ type: "announce", sentences });
  }, [adapter, chat.messages, dispatch, shapeSpeech, spoken]);

  useEffect(() => {
    if (state.phase !== "speaking") return;
    const speechId = state.speechId;
    const kind = state.speakingKind;
    const turn = state.speakingTurn;
    stopRecognition.current();
    const stop = adapter.speak(
      spoken(state.speakingText),
      {
        started: (info) => {
          const now = Date.now();
          utteranceStartedAt.current = now;
          setAudibleKind(kind);
          if (turn === null) return;
          timer.read(turn, info);
          timer.mark(turn, "firstAudio", now);
          if (kind === "ack") timer.flag(turn, "ack");
          if (kind !== "content") return;
          timer.mark(turn, "firstContentAudio", now);
          const last = lastContentEnd.current;
          if (last?.turn === turn) timer.gap(turn, now - last.at);
        },
        ended: () => {
          utteranceStartedAt.current = null;
          if (kind === "content" && turn !== null) {
            const at = Date.now();
            lastContentEnd.current = { turn, at };
            // 이 턴의 답을 다 읽은 시각. 읽는 데 걸린 시간을 다듬기 전후로 비교합니다.
            if (current.current.speechQueue.length === 0) timer.mark(turn, "readingDone", at);
          }
          dispatch({ type: "speech_ended", speechId });
        },
        failed: (error) => {
          utteranceStartedAt.current = null;
          if (current.current.phase === "speaking" && current.current.speechId === speechId) {
            dispatch({ type: "failed", source: "synthesis", error });
          }
        },
      },
      { browserText: browserSpoken(state.speakingText) },
    );
    stopSpeech.current = stop;
    // 다음 문장을 지금 받기 시작해 문장 사이 공백을 줄입니다.
    const next = current.current.speechQueue[0];
    if (next) adapter.prepare?.(spoken(next));
    return () => {
      stop();
      stopSpeech.current = noop;
    };
  }, [
    adapter,
    browserSpoken,
    dispatch,
    spoken,
    state.phase,
    state.speakingKind,
    state.speakingText,
    state.speakingTurn,
    state.speechId,
    timer,
  ]);

  useEffect(() => {
    if (state.phase !== "speaking") setAudibleKind(null);
  }, [state.phase]);

  // 끼어들기: 읽는 중에 사람 소리가 잡히면 읽기를 멈추고 다시 듣습니다.
  useEffect(() => {
    if (!bargeIn || !state.micEnabled || !detector.supported) return;
    return detector.start(
      (speaking, at) => {
        const now = current.current;
        if (!speaking || now.phase !== "speaking") return;
        if (now.speakingTurn !== null) timer.flag(now.speakingTurn, "bargeIn");
        bargedInAt.current = at;
        retried.current = false;
        utteranceStartedAt.current = null;
        cancelSpeech();
        dispatch({ type: "barge_in", speechId: now.speechId });
      },
      () => ({
        speaking: current.current.phase === "speaking",
        utteranceStartedAt: utteranceStartedAt.current,
      }),
      (reason) => {
        if (mounted.current) setBargeInError(reason);
      },
    );
  }, [bargeIn, cancelSpeech, detector, dispatch, state.micEnabled, timer]);

  function toggleMic() {
    if (disabled) return;
    if (!current.current.micEnabled && !adapter.recognitionSupported) {
      dispatch({
        type: "failed",
        source: "recognition",
        error: "이 브라우저는 음성 인식을 지원하지 않습니다. Chrome에서 열거나 글로 입력해 주세요.",
      });
      return;
    }
    const enabling = !current.current.micEnabled;
    if (enabling) {
      unlock();
      setMicReady(false);
    } else stopRecognition.current();
    setBargeInError(null);
    draft.current = {};
    transientRetries.current = 0;
    dispatch({ type: "mic", enabled: enabling });
    // 권한이 이미 막혀 있으면 브라우저 오류를 기다리지 않고 바로 안내합니다.
    if (enabling)
      void microphonePermission().then((permission) => {
        if (permission === "denied" && current.current.micEnabled)
          dispatch({
            type: "failed",
            source: "recognition",
            error: recognitionError("not-allowed"),
          });
      });
  }

  function toggleSpeech() {
    if (!current.current.speechEnabled && !adapter.synthesisSupported) {
      dispatch({
        type: "failed",
        source: "synthesis",
        error: "이 브라우저는 음성 읽기를 지원하지 않습니다. 화면의 답을 확인해 주세요.",
      });
      return;
    }
    if (current.current.speechEnabled) cancelSpeech();
    else unlock();
    dispatch({ type: "speech", enabled: !current.current.speechEnabled });
  }

  function stopReading() {
    cancelSpeech();
    dispatch({ type: "stop_reading" });
  }

  /** 음성 상담 끝내기: 받아쓰기·녹음·읽기를 모두 멈추고 오디오 장치를 놓습니다. 기다리던 답은 화면에만 옵니다. */
  function endVoice() {
    stopRecognition.current();
    cancelSpeech();
    talkGeneration.current += 1;
    transcriber?.cancel();
    setRecording(false);
    setTalkStarting(false);
    setMicReady(false);
    adapter.release?.();
    unlocked.current = false;
    activeTurn.current = null;
    setCorrecting(null);
    confirmRef.current = null;
    setConfirming(null);
    setTextSuggested(false);
    draft.current = {};
    transientRetries.current = 0;
    setBargeInError(null);
    dispatch({ type: "end" });
  }

  /** 누르고 말하기: 처음 누르면 녹음, 다시 누르면 멈추고 서버 받아쓰기로 보냅니다. */
  async function talk() {
    if (!transcriber || disabled || talkStarting) return;
    if (!recording) {
      if (current.current.awaitingReply || chat.pending !== null) return;
      const mine = ++talkGeneration.current;
      // Web Speech 와 마이크를 같이 쓰지 않습니다.
      if (current.current.micEnabled) {
        stopRecognition.current();
        dispatch({ type: "mic", enabled: false });
      }
      if (current.current.phase === "speaking") stopReading();
      unlock();
      if (!current.current.speechEnabled && adapter.synthesisSupported)
        dispatch({ type: "speech", enabled: true });
      setTalkStarting(true);
      // 누른 때 보던 화면을 말의 대상으로 잡습니다. 보내기 전에 화면이 바뀌면 화면 명령이 다시 묻습니다.
      markSpeechStart();
      dispatch({ type: "notice", text: "마이크를 여는 중이에요." });
      try {
        await transcriber.start(() => void finishTalk());
        // 마이크를 여는 사이에 끝내기나 새 누르기가 있었으면 그쪽이 상태를 맡습니다.
        if (mine !== talkGeneration.current) return;
        setTalkStarting(false);
        draft.current = { start: Date.now() };
        setRecording(true);
        dispatch({
          type: "notice",
          text: "말씀하신 뒤 '보내기'를 누르세요. 30초가 지나면 저절로 보내요.",
        });
      } catch (cause) {
        if (mine !== talkGeneration.current) return;
        setTalkStarting(false);
        setRecording(false);
        draft.current = {};
        if (cause instanceof TranscriptionCancelled) return;
        dispatch({
          type: "failed",
          source: "recognition",
          error: cause instanceof Error ? cause.message : "마이크를 쓰지 못했습니다.",
          limit: cause instanceof TranscriptionError && cause.limit,
        });
      }
      return;
    }
    await finishTalk();
  }

  async function finishTalk() {
    // 30초 저절로 보내기와 '보내기' 클릭이 겹쳐도 한 번만 보냅니다.
    if (!transcriber || finishing.current) return;
    finishing.current = true;
    const mine = talkGeneration.current;
    setRecording(false);
    setConverting(true);
    draft.current.end = Date.now();
    dispatch({ type: "notice", text: "말씀을 글로 바꾸는 중이에요." });
    try {
      const text = await transcriber.stop();
      // 받는 사이에 끝내기를 눌렀으면 받은 글을 보내지 않습니다.
      if (mine !== talkGeneration.current) return;
      const now = Date.now();
      draft.current.transcribed = now;
      if (!text) {
        draft.current = {};
        dispatch({ type: "notice", text: "말씀을 알아듣지 못했어요. 다시 눌러 말씀해 주세요." });
        return;
      }
      dispatch({ type: "spoken", text, now });
    } catch (cause) {
      draft.current = {};
      if (cause instanceof TranscriptionCancelled || mine !== talkGeneration.current) return;
      dispatch({
        type: "failed",
        source: "recognition",
        error: cause instanceof Error ? cause.message : "말씀을 글로 바꾸지 못했습니다.",
        limit: cause instanceof TranscriptionError && cause.limit,
      });
    } finally {
      finishing.current = false;
      setConverting(false);
    }
  }

  function beforeTextSend() {
    stopRecognition.current();
    cancelSpeech();
    draft.current = {};
    dispatch({ type: "manual_send" });
  }

  /**
   * 확인 카드에서 후보를 고르면 그 글을 보냅니다(다시 확인하지 않습니다). 말로 한 요청이라 화면 명령은 처음 말을
   * 시작한 화면과 견줍니다.
   */
  function chooseConfirm(option: CheckOption) {
    sendText(option.text, null, true);
  }

  /** '직접 고치기': 질문을 거두고, 고칠 글을 돌려줍니다(화면이 입력칸에 채웁니다). */
  function dismissConfirm(): string | null {
    const pending = confirmRef.current;
    confirmRef.current = null;
    setConfirming(null);
    return pending?.base ?? null;
  }

  function sendText(text: string, quickReply: QuickReplyIn | null, fromSpeech = false) {
    if (disabled || chat.pending !== null || !text.trim()) return;
    // 전송 클릭·Enter 안에서 소리 재생을 허용받아 둡니다(마이크 없이 글만 쓰는 경우).
    if (current.current.speechEnabled) unlock();
    beforeTextSend();
    const turnId = current.current.turnId;
    timer.begin(turnId, "text");
    transmit(text, quickReply, turnId, false, fromSpeech);
  }

  return {
    state,
    recognitionSupported: adapter.recognitionSupported,
    synthesisSupported: adapter.synthesisSupported,
    /** 서버 음성이 켜져 있는지. 안내 문구에 씁니다. */
    serverVoice,
    /** 서버 받아쓰기(누르고 말하기)를 쓸 수 있는지. */
    serverTranscription,
    /** 받아쓴 글 교정을 쓰는지. 안내 문구에 씁니다. */
    serverCorrection,
    /** 고치는 중인 받아쓴 글. 없으면 null. */
    correcting,
    /** 보내기 전에 확인 중인 상품 이름 질문. 없으면 null. */
    confirming,
    /** 말로 상품 이름이 잘 전달되지 않아 글 입력을 권하는지. */
    textSuggested,
    chooseConfirm,
    dismissConfirm,
    recording,
    talkStarting,
    /** 마이크를 켠 뒤 아직 소리를 받기 전이면 true(화면의 '연결 중'). 듣기를 다시 시작할 때는 다시 띄우지 않습니다. */
    connecting: listening && !micReady,
    /** 지금 읽는 답의 소리가 나기 시작했는지. 그 전에는 '답변 준비 중'입니다. */
    audible:
      state.phase === "speaking" && state.speakingKind === "content" && audibleKind === "content",
    /** 받아쓴 말을 상담 서버로 보내기 전에 확인하는 중인지(음성 턴만). */
    understanding:
      state.awaitingReply &&
      state.sentEndpoint?.turnId === state.turnId &&
      sentTurn !== state.turnId,
    /** 누르고 말하기로 녹음한 말을 글로 바꾸는 중인지. */
    converting,
    bargeIn: bargeIn && detector.supported && bargeInError === null,
    bargeInError,
    timer,
    toggleMic,
    toggleSpeech,
    stopReading,
    endVoice,
    talk,
    beforeTextSend,
    sendText,
  };
}
