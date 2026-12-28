import { useCallback, useEffect, useRef, useState } from "react";
import type { QuickReplyIn } from "../../api/client";
import { createBrowserSpeech, microphonePermission, recognitionError } from "./browserSpeech";
import type { RecognitionCallbacks, SpeechAdapter } from "./browserSpeech";
import { createBrowserTranscriber } from "./browserTranscription";
import type { ChatState } from "./chatState";
import {
  isEcho,
  rememberSpoken,
  growOverheard,
  splitOverheard,
  trimOverheard,
  type OverheardEcho,
  type SpokenLine,
} from "./echoGuard";
import { planFlush } from "./endpointFlush";
import {
  endpointDelay,
  endpointDelayB,
  type EndpointDecision,
  type EndpointPolicy,
} from "./endpointPolicy";
import { createMicActivityDetector, type ActivityDetector } from "./micActivity";
import { createLevelMeter, createMicLevelStore } from "./micLevel";
import { speakable, splitSentences } from "./sentenceSplitter";
import { createServerSpeech } from "./serverSpeech";
import {
  TranscriptionCancelled,
  TranscriptionError,
  createServerTranscriber,
  type Transcriber,
} from "./serverTranscription";
import { MORE_ON_SCREEN, shapeForSpeech } from "./speechShaping";
import { SPOKEN_CONFIRM_TEXTS } from "./spokenConfirm";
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
import { compactSpeech } from "./turnIntent";
import { TurnTimer, type TurnMark } from "./turnTiming";
import { withInjectedRecognition } from "./voiceInject";
import { createVoiceTrace } from "./voiceTrace";
import {
  CANCEL_TEXT,
  LATE_AFTER_MS,
  LATE_TEXT,
  PROGRESS_AFTER_MS,
  PROGRESS_SENTENCES,
  QUEUE_TEXT,
  THANKS_TEXT,
  canAnnounce,
  createVoiceReducer,
  endpointContext,
  findVoiceReply,
  heardWhileWaiting,
  hears,
  initialVoiceState,
  isListening,
  isWaitListening,
  type SpeakingKind,
  type VoiceAction,
  type VoiceReplyBoundary,
} from "./voiceState";

/** 실험 화면과 시험에서 바꿔 끼우는 부품. 없으면 브라우저 기본값을 씁니다. */
export interface VoiceEngineOptions {
  speech?: SpeechAdapter;
  detector?: ActivityDetector;
  /** 끼어들기 스위치의 처음 값. 자기 목소리 오인 비율을 재기 전까지 기본은 끔입니다. */
  bargeIn?: boolean;
  /**
   * 실제 말 끝 측정(?voice-debug). 끼어들기를 꺼 두어도 마이크를 켠 동안 소리 크기 감지기를 돌려
   * 턴마다 실제 목소리가 끝난 시각을 시간 기록에 남깁니다. 소리는 남기지 않습니다.
   */
  measureVoice?: boolean;
  /**
   * 말 끝 판정 방식(?eot=b). b 는 B4 로, 소리 크기 감지기가 잡은 목소리 끝에서 어미 규칙이 허락하면
   * 받아쓰기를 일찍 확정하고(어댑터의 finish), 상담원이 물은 뒤의 짧은 답도 바로 받습니다. 기본은 a.
   * 어댑터에 finish 가 없거나 감지기를 못 쓰면 a 로 돕니다.
   */
  eot?: "a" | "b";
  /**
   * 끼어들기 방식(?barge=b). b 는 끼어들기 B 로, 읽는 동안에도 받아쓰기를 켜 두고(엿듣기) 사람 소리가 150ms 이어지면
   * 읽는 소리를 줄이고, 400ms 이어지거나 소리를 줄인 동안 읽는 글과 다른 말이 들리면 멈춥니다. 멈추면 엿듣던 받아쓰기를
   * 다음 듣기가 그대로 이어받아 끼어든 말의 첫머리를 살립니다. 끼어들기 스위치가 켜져 있을 때만 돕니다. 기본은 a.
   */
  barge?: "a" | "b";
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
  /**
   * 화면이 말로 한 승인·결제를 다시 묻고 답을 기다리는지. 그동안에는 '잠깐만요', '그만', '고마워요'도 바로 처리하지
   * 않고 답으로 보내고, 말 끝 판정 B4 가 받아쓰기를 일찍 자르지 않습니다(확정되지 않은 글로 결제하지 않게).
   */
  awaitingConfirm?: () => boolean;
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
  /** 상담 세션의 받아쓰기 경로. 서버가 켜 두었으면 누르고 말하기를 서버 받아쓰기로, 아니면 브라우저 받아쓰기로 합니다. */
  transcriptionEndpoint?: string;
  /** 받아쓴 글 교정 경로. 서버가 켜 두었을 때만 음성 턴을 보내기 전에 거칩니다. */
  correctionEndpoint?: string;
  /** 받아쓴 글 확인 경로. 있으면 음성 턴마다 상품 이름을 확인하고, 교정도 서버가 필요할 때 거칩니다. */
  checkEndpoint?: string;
  /** 위 네 경로를 부르는 함수. 없으면 fetch 를 그대로 씁니다. */
  request?: typeof fetch;
  /** 서버 음성에도 영문 이름을 한글로 바꿔 보냅니다. */
  koreanNames?: boolean;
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
export const FIXED_PHRASES = [
  ...ACKS,
  ...PROGRESS_SENTENCES,
  LATE_TEXT,
  CONFIRM_RETRY_TEXT,
  CANCEL_TEXT,
  QUEUE_TEXT,
  THANKS_TEXT,
];
/**
 * 스피커 소리 거르기에서 정해 둔 말로 보는 문장. 고객이 그대로 따라 답할 보기가 없어 조각만 들려도 거릅니다.
 * 확인 질문처럼 보기가 든 문장(CONFIRM_WHICH_TEXT 의 "첫 번째")은 넣지 않습니다.
 */
const ECHO_FIXED = new Set<string>([
  ...FIXED_PHRASES,
  MORE_ON_SCREEN,
  // 말로 한 승인·결제를 다시 묻는 말과 그 뒤 안내. 답 낱말이 없어서, 질문 끝 낱말("결제할까요")이
  // 되돌아와 고객 말로 잡혀 기다리던 확인을 푸는 일이 없게 조각도 거릅니다.
  ...SPOKEN_CONFIRM_TEXTS.flatMap((text) => splitSentences(text).map(speakable)),
]);
const sentencesOf = (text: string) => splitSentences(text).map(speakable).filter(Boolean);
export const ACK_DELAY_MS = 350;
/** 끼어든 직후 브라우저가 인식을 끊으면(aborted) 이 안에서 한 번만 다시 켭니다. */
const RETRY_WINDOW_MS = 2000;
/**
 * 답이 왔을 때 고객이 막 말을 시작했고 받아쓴 글이 아직 없으면 이만큼까지 기다렸다가 읽습니다.
 * 바로 읽으면 받아쓰기가 멈춰 그 말을 놓치고, 읽는 소리가 고객 말에 겹칩니다.
 */
export const REPLY_HOLD_MS = 1500;
/** 확인 질문을 고객 말 뒤로 미룰 때 다시 보는 간격. */
const ASK_RECHECK_MS = 100;
/** 받아쓰기 일시 오류(연결 끊김) 뒤 다시 듣기까지 기다리는 시간. 넘으면 실패로 알립니다. */
export const RECOGNITION_RETRY_MS = [1000, 2000, 4000];

const noop = () => {};

/** B4: 이 시간 안에 먼 주변 말소리(손님 목소리보다 한참 작은 말소리)가 이만큼 들리면 안내합니다. */
const AMBIENT_WINDOW_MS = 60_000;
const AMBIENT_NOTICE_COUNT = 3;
/** 같은 안내를 다시 띄우기까지 기다리는 시간. */
const AMBIENT_NOTICE_COOLDOWN_MS = 120_000;
export const AMBIENT_TEXT = "주변 말소리가 들려요. 마이크 가까이에서 말씀해 주세요.";
export const AMBIENT_TALK_TEXT =
  "주변 말소리가 들려요. 마이크 가까이에서 말씀하시거나 '누르고 말하기'를 써 주세요.";

/** 끼어들기 B: 끼어든 뒤 다음 듣기가 이만큼 안에 엿듣던 받아쓰기를 이어받지 않으면 닫습니다. */
const HANDOVER_MS = 1000;
/** 끼어들기 B: 소리를 줄일 때 읽는 글과 다른 말이 이만큼 안에 들렸으면 바로 멈춥니다. */
const OVERHEARD_RECENT_MS = 1500;
/** 끼어들기 B: 읽는 글과 다른 말로 보는 가장 짧은 글자 수(띄어쓰기·부호 뺌). */
const OVERHEARD_MIN_CHARS = 2;
/** 끼어들기 B: 읽는 동안 받아쓰기가 스스로 끝나면 한 번 읽는 사이 이만큼까지 다시 켭니다. */
const OVERHEAR_RESTARTS = 3;
/** 끼어들기 B: 엿들은 글과 견줄 문장으로 기억해 두는 최근 읽기 수. 한 번 읽는 동안의 문장이 다 들어가야 합니다. */
const OVERHEAR_READ_MEMORY = 40;

/** 끼어들기 B 의 엿듣기 한 회차. */
interface Overhear {
  stop: () => void;
  /** 이어받은 뒤 결과를 넘길 곳. 그 전에는 null 이라 결과를 여기에만 모읍니다. */
  route: RecognitionCallbacks | null;
  finalText: string;
  interimText: string;
  /** 이 회차를 켠 시각. 그때 읽던 문장부터 견줍니다. */
  since: number;
  /** 읽는 글과 다른 말(고객 말)이 마지막으로 늘어난 시각. */
  customerAt: number | null;
  /** 지금까지 들은 고객 말의 글자 수(띄어쓰기·부호 뺌). 결과는 쌓여 오므로 이보다 늘 때만 새 말로 봅니다. */
  customerChars: number;
  /** 받아쓰기가 말 시작을 알리고 아직 끝을 알리지 않았습니다. 이어받을 때 넘겨줍니다. */
  speaking: boolean;
  /** 끼어들 때 정한 스피커 소리 앞부분. 이어받은 결과에서 걷어 냅니다. */
  echo: OverheardEcho;
  /** 받아쓰기가 스스로 끝나 이어받을 수 없습니다. */
  ended: boolean;
}

export function useVoiceConsultation({
  chat,
  onSend,
  onSpeechStart,
  awaitingConfirm,
  disabled,
  paused,
  engine,
  speechEndpoint,
  transcriptionEndpoint,
  correctionEndpoint,
  checkEndpoint,
  request,
  koreanNames,
}: Options) {
  const [adapter] = useState<SpeechAdapter>(() => {
    if (engine?.speech) return engine.speech;
    const plain = createBrowserSpeech();
    const browser = engine?.injectRecognition ? withInjectedRecognition(plain) : plain;
    if (!speechEndpoint) return browser;
    return createServerSpeech({
      endpoint: speechEndpoint,
      fallback: browser,
      fetch: request,
      koreanNames,
      forceBrowser: engine?.tts === "browser",
    });
  });
  const [transcriber] = useState<Transcriber | null>(
    () =>
      engine?.transcriber ??
      (transcriptionEndpoint
        ? createServerTranscriber({ endpoint: transcriptionEndpoint, fetch: request })
        : null),
  );
  /**
   * 서버 받아쓰기가 꺼져 있을 때의 누르고 말하기(브라우저 받아쓰기). 시끄러운 곳에서 말 끝을 사람이 정합니다.
   * 시험이 받아쓰기 부품을 넣었으면 그것만 씁니다.
   */
  const [browserTalk] = useState<Transcriber | null>(() =>
    engine?.transcriber || !adapter.recognitionSupported ? null : createBrowserTranscriber(adapter),
  );
  const [corrector] = useState<TranscriptCorrector | null>(
    () =>
      engine?.corrector ??
      (correctionEndpoint
        ? createTranscriptCorrector({ endpoint: correctionEndpoint, fetch: request })
        : null),
  );
  /** 교정을 쓸지. 서버가 켜 두었거나 시험이 교정기를 넣었을 때만 켭니다. */
  const correctionOn = useRef(engine?.corrector !== undefined);
  const [serverCorrection, setServerCorrection] = useState(engine?.corrector !== undefined);
  /** 고치는 중인 받아쓴 글. 화면에 '다듬는 중' 말풍선으로 보입니다. */
  const [correcting, setCorrecting] = useState<string | null>(null);
  const [checker] = useState<TranscriptChecker | null>(
    () =>
      engine?.checker ??
      (checkEndpoint ? createTranscriptChecker({ endpoint: checkEndpoint, fetch: request }) : null),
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
  /** 실제 말 끝 측정. 감지기 목소리 구간을 판정 시각과 맞춰 시간 기록에 남깁니다. */
  const [trace] = useState(() =>
    createVoiceTrace((turnId, mark, at) => timer.mark(turnId, mark, at)),
  );
  const measureVoice = engine?.measureVoice === true;
  /** 말 끝 판정 B4. 받아쓰기를 일찍 멈출 수 있고(finish) 소리 크기 감지기가 있을 때만 켭니다. */
  const eotB = engine?.eot === "b" && adapter.finish !== undefined && detector.supported;
  /** 끼어들기 B. 소리 크기 감지기가 있어야 하고, 끼어들기 스위치가 켜져 있을 때만 돕니다. */
  const bargeB = engine?.barge === "b" && detector.supported;
  /**
   * B4 주변 말소리: 보낸 음성 턴으로 손님 목소리 크기를 배워, 그보다 한참 작은 말소리는 감지기가 사람 말로 보지 않습니다.
   * 끼어들기 B 나 말 끝 판정 B4 를 켰을 때만 합니다(기본 방식은 그대로).
   */
  const voiceFloorOn = bargeB || eotB;
  const [policy] = useState<EndpointPolicy>(
    () => engine?.policy ?? (eotB ? endpointDelayB : endpointDelay),
  );
  const [reducer] = useState(() => createVoiceReducer(policy));
  /**
   * B4: 감지기가 보는 목소리 상태와 마지막 목소리 끝(실제 시각). 바뀔 때마다 판정을 다시 봅니다.
   * 상담원이 읽는 중에 시작된 소리(overSpeech)는 스피커 소리일 수 있어 그 끝을 쓰지 않습니다. 끼어들기로 받은 말은 씁니다.
   * 지금 이어지는 소리가 시작된 시각(start)은 주변 소리 상한을 잴 때 씁니다.
   */
  const voiceEdge = useRef<{
    speaking: boolean;
    start: number | null;
    end: number | null;
    overSpeech: boolean;
  }>({ speaking: false, start: null, end: null, overSpeech: false });
  const [edgeRevision, setEdgeRevision] = useState(0);
  /** B4: 지금 받아쓴 글과, 그 글이 처음 생긴 시각과 마지막으로 바뀐 시각. */
  const heardText = useRef<{ text: string; since: number; at: number } | null>(null);
  /** B4: 일찍 멈춰 달라고 한 받아쓰기와 그 판정. 끝 신호가 오면 판정을 같이 넘깁니다. */
  const flushing = useRef<{ recognitionId: number; decision: EndpointDecision } | null>(null);
  /** 끼어들기 B: 읽는 동안 켜 둔 받아쓰기(엿듣기). */
  const overhear = useRef<Overhear | null>(null);
  /** 끼어들기 B: 끼어들어 다음 듣기가 이어받을 엿듣기와, 이어받지 않으면 닫는 타이머. */
  const handover = useRef<Overhear | null>(null);
  const handoverTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  /** 끼어들기 B: 최근 읽은 문장들(읽기 시작한 차례). 엿들은 글에서 스피커 소리를 가를 때 씁니다. */
  const readLines = useRef<{ speechId: number; at: number; texts: string[] }[]>([]);
  /** 끼어들기 B: 읽는 동안 받아쓰기가 스스로 끝나 다시 켠 횟수와, 다시 켜는 회차. */
  const overhearRestarts = useRef(0);
  const [overhearRound, setOverhearRound] = useState(0);
  /** 끼어들기 B: 읽는 소리를 줄인 동안 그 사람 목소리가 시작된 시각. 줄이지 않았으면 null. */
  const ducked = useRef<{ voiceAt: number } | null>(null);
  /** 끼어든 목소리가 시작된 시각. 이어받은 말의 시작 시각으로 씁니다. */
  const bargeVoiceAt = useRef<number | null>(null);
  /** B4: 최근 먼 주변 말소리가 들린 시각들과 마지막으로 안내한 시각. */
  const ambientHeard = useRef<number[]>([]);
  const ambientNoticeAt = useRef<number | null>(null);
  /** 누르고 말하기를 쓸 수 있는지. 주변 말소리 안내 문구를 고릅니다. */
  const talkAvailable = useRef(false);
  /** 끼어들기 스위치. 켜져 있어도 마이크를 켠 동안만 소리 크기를 봅니다. */
  const [bargeIn, setBargeIn] = useState(engine?.bargeIn ?? false);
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
  /** 방금 읽은 문장들. 같은 글이 다시 들리면 스피커 소리로 보고 보내지 않습니다. */
  const spokenLines = useRef<SpokenLine[]>([]);
  const lastContentEnd = useRef<{ turn: number; at: number } | null>(null);
  /**
   * 기다리던 답이 온 시각. 고객이 말하는 중이라 답 읽기를 미루는 동안에도 남아,
   * 미루기 상한(REPLY_HOLD_MS)을 재고 진행 안내와 늦은 답 처리를 막습니다.
   */
  const replyArrived = useRef<number | null>(null);
  const [holdRevision, setHoldRevision] = useState(0);
  const bargedInAt = useRef(0);
  const retried = useRef(false);
  /** 받아쓰기 일시 오류로 다시 들은 횟수. 말을 받으면 0 으로 돌립니다. */
  const transientRetries = useRef(0);
  /** 상품 이름 사전. 읽는 도중에 바뀌어도 그 문장을 다시 읽지 않게 ref 로 둡니다. */
  const dictionary = useRef<readonly ReadingEntry[]>([]);
  const unlocked = useRef(false);
  const [serverVoice, setServerVoice] = useState(false);
  const [serverTranscription, setServerTranscription] = useState(false);
  /** 서버 음성 상태를 받았는지(받을 곳이 없으면 처음부터 true). 받기 전에는 누르고 말하기를 보이지 않습니다. */
  const [statusLoaded, setStatusLoaded] = useState(() => !adapter.load);
  const [recording, setRecording] = useState(false);
  /** 누르고 말하기: 마이크를 여는 중(권한 창 포함)이면 true. 그동안 버튼을 막습니다. */
  const [talkStarting, setTalkStarting] = useState(false);
  /** 누르고 말하기 회차. 끝내기·새 녹음에서 올려 늦게 끝난 받아쓰기를 버립니다. */
  const talkGeneration = useRef(0);
  const finishing = useRef(false);
  /** 지금 누르고 말하기에 쓰는 받아쓰기(서버 또는 브라우저). */
  const talking = useRef<Transcriber | null>(null);
  /** 마이크를 켠 뒤 소리를 받기 시작했는지. 그 전까지 화면에 '연결 중'을 보입니다. */
  const [micReady, setMicReady] = useState(false);
  /** 듣는 중 표시판의 소리 크기 단계(0~4). 이 값을 쓰는 작은 부품만 다시 그립니다. */
  const [micLevel] = useState(createMicLevelStore);
  /** 표시판이 실제 소리 크기를 받는지. 한 번 받으면 켜 두고, 마이크를 열지 못하면 끕니다(그때는 정해진 움직임). */
  const [metering, setMetering] = useState(false);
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
  /** 답을 읽을 덩어리로 나눕니다. 브라우저 음성은 문장마다, 서버 음성은 첫 문장 뒤를 이어서 읽습니다. */
  const readingPieces = useCallback(
    (text: string) => {
      const sentences = sentencesOf(text);
      return adapter.group?.(sentences) ?? sentences;
    },
    [adapter],
  );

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

  /**
   * 끼어들기 B: since 에 켠 엿듣기가 들을 수 있는 문장들, 읽은 차례대로. 그때 읽던 문장과 그 앞 문장(블루투스 스피커는
   * 소리가 늦게 끝납니다)부터 지금 읽는 문장까지입니다.
   */
  const readSince = useCallback((since: number): string[][] => {
    const lines = readLines.current;
    let first = lines.length;
    while (first > 0 && lines[first - 1].at > since) first--;
    return lines.slice(Math.max(0, first - 2)).map((line) => line.texts);
  }, []);

  /** 끼어들기 B: 이어받기를 기다리던 엿듣기를 닫습니다(끝내기, 마이크 끔, 누르고 말하기, 화면을 떠날 때). */
  const closeHandover = useCallback(() => {
    clearTimeout(handoverTimer.current);
    const heard = handover.current;
    handover.current = null;
    heard?.stop();
  }, []);

  /**
   * 읽는 중에 끼어든 말로 읽기를 멈춥니다. voiceAt 은 끼어든 목소리가 시작된 시각(감지기)입니다.
   * 끼어들기 B 면 엿듣던 받아쓰기를 다음 듣기가 이어받게 넘깁니다. 넘길 때 앞쪽 스피커 소리를 정해 두고 걷어 냅니다.
   */
  const interrupt = useCallback(
    (trigger: "voice" | "text", voiceAt: number) => {
      const now = current.current;
      if (now.phase !== "speaking" || !now.micEnabled) return;
      voiceEdge.current = { ...voiceEdge.current, overSpeech: false };
      const stopAt = Date.now();
      let carried = 0;
      const heard = overhear.current;
      if (heard && !heard.ended) {
        const lines = readSince(heard.since);
        const split = splitOverheard(
          [heard.finalText, heard.interimText].filter(Boolean).join(" "),
          lines,
        );
        heard.echo = { compact: compactSpeech(split.echo), lines };
        carried = compactSpeech(split.customer).length;
        closeHandover();
        handover.current = heard;
        // 다음 듣기가 이어받지 않으면(마이크를 껐거나 대화 칸이 잠김) 잠시 뒤 닫습니다.
        handoverTimer.current = setTimeout(() => {
          if (handover.current === heard) closeHandover();
        }, HANDOVER_MS);
      }
      const turn = now.speakingTurn;
      if (turn !== null) {
        timer.flag(turn, "bargeIn");
        timer.mark(turn, "bargeVoice", voiceAt);
        timer.mark(turn, "bargeStop", stopAt);
        timer.barge(turn, { trigger, ducked: ducked.current !== null, carried });
      }
      // 끼어든 말은 상담원이 말하는 중에 시작했어도 사람 말이라, 그 끝을 다음 턴의 실제 말 끝으로 씁니다.
      trace.heard();
      bargedInAt.current = stopAt;
      bargeVoiceAt.current = voiceAt;
      retried.current = false;
      utteranceStartedAt.current = null;
      cancelSpeech();
      if (ducked.current) {
        ducked.current = null;
        adapter.duck?.(false);
      }
      dispatch({ type: "barge_in", speechId: now.speechId });
    },
    [adapter, cancelSpeech, closeHandover, dispatch, readSince, timer, trace],
  );

  /** B4: 먼 주변 말소리가 들렸습니다. 잦으면 마이크 가까이에서 말해 달라고 한 번 알립니다. */
  const heardAmbient = useCallback(
    (at: number) => {
      timer.noteAmbientTalk();
      const recent = [...ambientHeard.current.filter((t) => at - t <= AMBIENT_WINDOW_MS), at];
      ambientHeard.current = recent;
      if (recent.length < AMBIENT_NOTICE_COUNT) return;
      const last = ambientNoticeAt.current;
      if (last !== null && at - last < AMBIENT_NOTICE_COOLDOWN_MS) return;
      const now = current.current;
      // 읽는 중이거나 다른 안내·오류가 떠 있으면 덮지 않습니다.
      if (now.phase === "speaking" || now.notice || now.error) return;
      ambientNoticeAt.current = at;
      ambientHeard.current = [];
      dispatch({ type: "notice", text: talkAvailable.current ? AMBIENT_TALK_TEXT : AMBIENT_TEXT });
    },
    [dispatch, timer],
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
      replyArrived.current = null;
      // 받아쓰기와 읽기는 여기서 멈추지 않습니다. 음성 턴은 보낸 뒤에도 기다리며 듣고, 글로 보낼 때는
      // beforeTextSend 가, 줄 세우지 않은 음성 턴은 보내기 효과가 읽기를 멈춥니다.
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
        const sentences = readingPieces(text);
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
      const settle = (finalText: string) => {
        confirmRef.current = null;
        setConfirming(null);
        setTextSuggested(false);
        send(finalText);
      };
      const ask = (pending: PendingConfirm, question: string, heldSince?: number) => {
        if (!mounted.current || activeTurn.current !== turn) return;
        const voice = current.current;
        // 확인하는 사이 고객이 취소했거나 다음 질문을 했으면 묻지 않습니다. 듣지 못한 질문의 답으로
        // 다음 말을 풀지 않게, 처음 요청을 들은 그대로 보냅니다(답은 화면에만 둡니다).
        // 그만 읽기로 소리만 끈 턴은 확인 카드를 보이고 질문은 읽지 않습니다.
        if (voice.cancelled || voice.queued) {
          settle(pending.base);
          return;
        }
        // 고객이 말하는 중이면 그 말을 먼저 가립니다. 질문을 바로 읽으면 받아쓰기가 멈춰 그 말(취소, 새 질문)을 놓칩니다.
        // 받아쓴 글이 있으면 말이 끝날 때까지, 말소리만 있으면 REPLY_HOLD_MS 까지 기다립니다.
        const since = heldSince ?? Date.now();
        const talking =
          heardWhileWaiting(voice) ||
          (isWaitListening(voice) && voice.speechActive && Date.now() - since < REPLY_HOLD_MS);
        if (talking) {
          setTimeout(() => ask(pending, question, since), ASK_RECHECK_MS);
          return;
        }
        activeTurn.current = null;
        confirmRef.current = pending;
        setConfirming(pending);
        if (pending.retries > 0) setTextSuggested(true);
        timer.mark(turnId, "confirmAsked", Date.now());
        // 질문은 답처럼 문장마다 읽고, 읽은 뒤 다시 듣습니다. 상담 서버로는 아무것도 보내지 않습니다.
        answer(question);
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
    [adapter, chat.messages, checker, corrector, dispatch, onSend, readingPieces, spoken, timer],
  );

  useEffect(() => {
    mounted.current = true;
    // 새로고침 전에 남은 읽기 큐가 있으면 비웁니다.
    adapter.reset?.();
    return () => {
      mounted.current = false;
      stopRecognition.current();
      closeHandover();
      cancelSpeech();
      transcriber?.cancel();
      browserTalk?.cancel();
      // 화면을 떠나면 오디오 장치도 놓습니다(세션이 바뀌어 다시 마운트될 때 장치가 쌓이지 않게).
      adapter.release?.();
    };
  }, [adapter, browserTalk, cancelSpeech, closeHandover, transcriber]);

  // 서버 음성을 쓸 수 있는지와 상품 이름 사전을 받아 둡니다.
  useEffect(() => {
    if (!adapter.load) return;
    let live = true;
    void adapter.load().then((status) => {
      if (!live) return;
      setStatusLoaded(true);
      if (!status) return;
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
    if (hears(current.current)) draft.current = {};
    dispatch({ type: "hold" });
  }, [disabled, dispatch]);

  // 말을 시작한 화면을 화면 명령에 알립니다. 확인 질문이 걸려 있거나 보낼 글을 확인하는 중이면 알리지 않습니다.
  // 그 답이나 확인을 마친 글은 처음 말을 시작한 화면의 요청이라 그 화면과 견줘야 합니다.
  const markSpeechStart = useCallback(() => {
    const unsent = unsentVoiceTurn.current;
    if (confirmRef.current || (unsent && unsent === activeTurn.current)) return;
    onSpeechStart?.();
  }, [onSpeechStart]);

  // 평소 듣기와, 보낸 말의 답을 기다리며 듣기(그동안 상담 요청은 처리 중이라 chat.pending 이 있습니다).
  // 설계 수정 중이나 화면 명령이 도는 동안(paused)에는 듣지 않습니다. 그사이 한 말은 바뀐 화면에서 막히기 때문입니다.
  const listening =
    hears(state) &&
    !disabled &&
    !paused &&
    !recording &&
    (chat.pending === null || state.awaitingReply);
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
    const callbacks: RecognitionCallbacks = {
      result: (finalText, interimText) => {
        const now = Date.now();
        if (finalText || interimText) {
          begin();
          draft.current.start ??= now;
          draft.current.end = now;
          transientRetries.current = 0;
        }
        dispatch({ type: "result", recognitionId, finalText, interimText, now });
        if (eotB) {
          const voice = current.current;
          const text = [voice.finalText, voice.interimText].filter(Boolean).join(" ");
          const heard = heardText.current;
          if (!text) heardText.current = null;
          else if (!heard) heardText.current = { text, since: now, at: now };
          else if (heard.text !== text) heardText.current = { ...heard, text, at: now };
        }
      },
      activity: (speaking) => {
        const now = Date.now();
        if (speaking) {
          begin();
          // 받아쓴 글 없이 끝난 앞 소리(기침, 스피커 꼬리)의 시각은 이 말의 시작이 아닙니다.
          const said = current.current.finalText || current.current.interimText;
          if (said) draft.current.start ??= now;
          else {
            draft.current.start = now;
            delete draft.current.end;
          }
        } else if (draft.current.start !== undefined) draft.current.end = now;
        dispatch({ type: "activity", recognitionId, speaking, now });
      },
      ready: () => {
        if (current.current.recognitionId === recognitionId) setMicReady(true);
      },
      ended: () => {
        // 일시 오류 뒤의 끝 신호는 무시합니다. 다시 듣기는 아래 타이머가 합니다.
        if (erred) return;
        // B4 가 멈춘 받아쓰기면 그 판정을 같이 넘겨 들은 데까지를 바로 보냅니다.
        const pending = flushing.current;
        const flush = pending?.recognitionId === recognitionId ? pending.decision : undefined;
        if (flush) flushing.current = null;
        dispatch({
          type: "recognition_ended",
          recognitionId,
          now: Date.now(),
          ...(flush ? { flush } : {}),
        });
      },
      failed: (error, retryable) => {
        if (current.current.recognitionId !== recognitionId || !hears(current.current)) return;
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
        if (current.current.recognitionId !== recognitionId || !hears(current.current)) return;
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
    };
    // 끼어들기 B: 끼어든 직후면 읽는 동안 켜 둔 받아쓰기를 그대로 이어받습니다. 새로 켜는 사이에 첫머리를 놓치지 않습니다.
    const adopted = handover.current;
    handover.current = null;
    clearTimeout(handoverTimer.current);
    let stop: () => void;
    if (adopted && !adopted.ended) {
      adopted.route = callbacks;
      stop = adopted.stop;
      callbacks.ready?.();
      adopted.echo = growOverheard(adopted.echo, adopted.finalText, adopted.interimText);
      const heard = trimOverheard(adopted.finalText, adopted.interimText, adopted.echo);
      if (heard.finalText || heard.interimText || adopted.speaking)
        draft.current = { start: bargeVoiceAt.current ?? Date.now() };
      // 엿듣는 동안 받은 말 시작 신호를 넘겨줍니다. 받아쓰기는 한 회차에 한 번만 알려서, 넘기지 않으면
      // 이어받은 쪽은 고객이 말하는 중인 줄 모르고 확정 글만 온 순간마다 말 끝을 재기 시작합니다.
      if (adopted.speaking) callbacks.activity(true);
      if (heard.finalText || heard.interimText)
        callbacks.result(heard.finalText, heard.interimText);
    } else {
      adopted?.stop();
      stop = adapter.listen(callbacks);
    }
    stopRecognition.current = stop;
    return () => {
      clearTimeout(retryTimer);
      stop();
      stopRecognition.current = noop;
    };
  }, [adapter, dispatch, eotB, listening, state.recognitionId, markSpeechStart]);

  // 받아쓰기로 듣는 동안(답을 기다리며 듣기 포함) 표시판이 실제 소리 크기로 움직입니다.
  // 받아쓰기가 소리를 받기 시작한 뒤(micReady)에 열어, 마이크 권한을 묻는 사이에 따로 열지 않습니다.
  // 답을 읽는 동안에는 닫습니다. 그때 표시판은 읽기 움직임을 보입니다.
  // 누르고 말하기는 녹음이 이미 마이크를 열고 있어, 설정이 다른 스트림을 같은 장치에 하나 더 열지 않습니다.
  const metered = listening && micReady;
  useEffect(() => {
    if (!metered || !detector.meter) return;
    const meter = createLevelMeter();
    let receiving = false;
    let closed = false;
    const close = detector.meter(
      (at, db) => {
        if (closed) return;
        if (!receiving) {
          receiving = true;
          setMetering(true);
        }
        micLevel.set(meter.push(at, db));
      },
      () => {
        if (!closed) setMetering(false);
      },
    );
    return () => {
      closed = true;
      close();
      micLevel.set(0);
    };
  }, [detector, metered, micLevel]);

  useEffect(() => {
    if (!listening || state.silenceAt === null) return;
    const deadline = state.silenceAt;
    const recognitionId = state.recognitionId;
    const timeout = setTimeout(
      () => {
        const now = Date.now();
        const heardAt = draft.current.start ?? now;
        const echo = isEcho(current.current.finalText, spokenLines.current, heardAt);
        const before = current.current.dropped;
        dispatch({
          type: "silence",
          recognitionId,
          deadline,
          now,
          echo,
          confirming: awaitingConfirm?.() ?? false,
        });
        // 보내지 않고 끝낸 말의 시각은 다음 말에 섞이지 않게 버립니다.
        if (current.current.dropped !== before) draft.current = {};
      },
      Math.max(0, deadline - Date.now()),
    );
    return () => clearTimeout(timeout);
  }, [awaitingConfirm, dispatch, listening, state.recognitionId, state.silenceAt]);

  // 보낸 말이나 버린 말의 글 시각은 다음 말에 쓰지 않습니다.
  useEffect(() => {
    if (!state.finalText && !state.interimText) heardText.current = null;
  }, [state.finalText, state.interimText]);

  // 말 끝 판정 B4(?eot=b): 감지기가 잡은 목소리 끝에서 어미 규칙이 허락하면 받아쓰기를 일찍 확정합니다.
  // 평소 듣기에서만 합니다. 답을 기다리며 듣는 말(맞장구, 취소, 새 질문)은 기본 판정에 맡깁니다.
  // 일찍 확정한 끝에서는 받아쓰기를 다시 켜지 않고, 보내거나 버릴 때 한 번 새로 켭니다.
  const flushable =
    eotB &&
    listening &&
    isListening(state) &&
    !state.endpoint?.flush &&
    Boolean(state.finalText || state.interimText);
  useEffect(() => {
    if (!flushable) return;
    const recognitionId = state.recognitionId;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    const check = () => {
      const voice = current.current;
      const heard = heardText.current;
      if (!heard || voice.recognitionId !== recognitionId || !isListening(voice)) return;
      if (voice.endpoint?.flush || flushing.current?.recognitionId === recognitionId) return;
      // 결제·승인 확인의 답은 브라우저가 확정한 글로만 받습니다. 기본 판정(silence)은 확정을 기다립니다.
      if (awaitingConfirm?.()) return;
      const plan = planFlush(
        {
          text: [voice.finalText, voice.interimText].filter(Boolean).join(" "),
          textSince: heard.since,
          textAt: heard.at,
          speaking: voiceEdge.current.speaking,
          speakingSince: voiceEdge.current.start,
          voiceEnd: voiceEdge.current.end,
          lastLoud: detector.lastLoudAt?.() ?? null,
          context: endpointContext(voice),
        },
        policy,
      );
      if (!plan) return;
      const now = Date.now();
      if (plan.at > now) {
        timeout = setTimeout(check, plan.at - now);
        return;
      }
      flushing.current = {
        recognitionId,
        decision: { ...plan.decision, flush: { trigger: plan.trigger, at: now, interim: false } },
      };
      adapter.finish?.();
    };
    check();
    return () => clearTimeout(timeout);
  }, [
    adapter,
    awaitingConfirm,
    detector,
    edgeRevision,
    flushable,
    policy,
    state.finalText,
    state.interimText,
    state.recognitionId,
  ]);

  useEffect(() => {
    const request = state.request;
    if (!request || request.id <= lastSent.current || disabled) return;
    lastSent.current = request.id;
    const sent = state.sentEndpoint?.turnId === request.id ? state.sentEndpoint : null;
    const push = sent?.rule === "push";
    const marks: Partial<Record<TurnMark, number>> = {};
    // 줄 세운 턴은 말 끝에서 보내기까지 앞 답을 기다렸습니다. 말 시각을 넣지 않아 응답 시간 통계에 섞지 않습니다.
    if (!request.queued) {
      if (draft.current.start !== undefined) marks.speechStart = draft.current.start;
      if (draft.current.end !== undefined) marks.speechEnd = draft.current.end;
      if (draft.current.transcribed !== undefined) marks.transcribed = draft.current.transcribed;
      if (sent) marks.endpoint = sent.at;
      if (sent?.flush) marks.flush = sent.flush.at;
    }
    // 실제 말 끝은 자동으로 판정한 음성 턴만 잽니다. 누르고 말하기와 줄 세운 턴은 앞 목소리만 버립니다.
    if (measureVoice) {
      if (sent && !push && !request.queued)
        Object.assign(marks, trace.decided(request.id, sent.at));
      else trace.forget();
    }
    timer.begin(
      request.id,
      push ? "push" : "voice",
      marks,
      sent && !push && !request.queued
        ? { rule: sent.rule, delayMs: sent.delayMs, ...(sent.flush ? { flush: sent.flush } : {}) }
        : null,
    );
    if (request.queued) timer.flag(request.id, "queued");
    // B4: 자동으로 판정해 보낸 손님 말로 목소리 크기를 배웁니다(누르고 말하기, 줄 세운 턴, 끼어든 말은 빼고).
    if (voiceFloorOn && sent && !push && !request.queued)
      detector.learnVoice?.(draft.current.start ?? sent.at);
    draft.current = {};
    // 줄 세운 턴은 "네, 이어서 볼게요."를 아직 읽는 중일 수 있어 끊지 않습니다.
    if (!request.queued) cancelSpeech();
    transmit(request.text, null, request.id, true);
  }, [
    cancelSpeech,
    detector,
    disabled,
    measureVoice,
    transmit,
    state.request,
    state.sentEndpoint,
    timer,
    trace,
    voiceFloorOn,
  ]);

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
      // 답은 왔는데 고객 말 때문에 읽기를 미루는 중이면 진행 안내를 하지 않습니다.
      if (replyArrived.current !== null) return;
      timer.flag(waitingTurn, "progress");
      dispatch({ type: "progress_due", turnId: waitingTurn });
    }, progressAfter);
    const late = setTimeout(() => {
      // 90초 전에 온 답은 미루는 사이 90초를 넘겨도 늦은 답으로 보지 않습니다.
      if (replyArrived.current !== null) return;
      timer.flag(waitingTurn, "late");
      dispatch({ type: "reply_late", turnId: waitingTurn });
    }, lateAfter);
    return () => {
      clearTimeout(progress);
      clearTimeout(late);
    };
  }, [dispatch, lateAfter, progressAfter, timer, waitingTurn]);

  const waitHeard = heardWhileWaiting(state);
  const waitTalking = isWaitListening(state) && state.speechActive;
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
    const reply = turn ? findVoiceReply(chat.messages, turn, chat.pending) : null;
    if (reply) replyArrived.current ??= Date.now();
    // 기다리는 동안 고객이 말하는 중이면 그 말을 가린 뒤(맞장구, 취소, 새 질문)에 답을 처리합니다.
    if (heardWhileWaiting(current.current)) return;
    // Speak a reply only for the active user submission.
    if (turn) {
      if (reply) {
        const voice = current.current;
        // 읽지 않을 답(취소, 줄 세움)도 미룹니다. 그 사이 받아쓴 말이 생기면 위에서 그 말을 먼저 가려,
        // 듣기를 새로 시작하며 말머리를 잃는 일을 줄입니다.
        if (isWaitListening(voice) && voice.speechActive && replyArrived.current !== null) {
          const left = REPLY_HOLD_MS - (Date.now() - replyArrived.current);
          if (left > 0) {
            const timeout = setTimeout(() => setHoldRevision((revision) => revision + 1), left);
            return () => clearTimeout(timeout);
          }
        }
        replyArrived.current = null;
        activeTurn.current = null;
        timer.mark(turn.turnId, "firstReply", Date.now());
        // 화면 글은 그대로 두고, 읽을 글만 앞부분으로 줄입니다(되묻기는 첫 질문까지).
        const shaped = !shapeSpeech
          ? { text: reply.content, truncated: false }
          : shapeForSpeech(reply.content);
        if (shaped.truncated) timer.flag(turn.turnId, "shortened");
        const sentences = readingPieces(shaped.text);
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
    holdRevision,
    readingPieces,
    shapeSpeech,
    spoken,
    timer,
    waitHeard,
    waitTalking,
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
    const sentences = readingPieces(
      fresh
        .map((message) => (shapeSpeech ? shapeForSpeech(message.content).text : message.content))
        .join("\n"),
    );
    for (const sentence of sentences.slice(0, 2)) adapter.prepare?.(spoken(sentence));
    dispatch({ type: "announce", sentences });
  }, [adapter, chat.messages, dispatch, readingPieces, shapeSpeech, spoken]);

  useEffect(() => {
    if (state.phase !== "speaking") return;
    const speechId = state.speechId;
    const kind = state.speakingKind;
    const turn = state.speakingTurn;
    const text = state.speakingText;
    if (readLines.current.at(-1)?.speechId !== speechId)
      readLines.current = [
        ...readLines.current,
        { speechId, at: Date.now(), texts: [text, spoken(text)] },
      ].slice(-OVERHEAR_READ_MEMORY);
    let noted = false;
    // 읽기를 끝냈거나 멈춘 시각과 글을 남깁니다. 그 뒤 같은 글이 들리면 스피커 소리로 봅니다.
    const note = () => {
      if (noted) return;
      noted = true;
      const at = Date.now();
      const fixed = kind === "ack" || ECHO_FIXED.has(text);
      // 이어서 읽은 글도 거르기는 문장마다 봅니다. 통째로 견주면 끝 질문만 되돌아온 소리를 고객 말로 봅니다.
      for (const line of fixed ? [text] : sentencesOf(text)) {
        spokenLines.current = rememberSpoken(spokenLines.current, {
          texts: [line, spoken(line)],
          at,
          fixed: fixed || ECHO_FIXED.has(line),
        });
      }
    };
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
          note();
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
      note();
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
    if (state.phase === "speaking") return;
    setAudibleKind(null);
    overhearRestarts.current = 0;
    // 끼어들기 B 로 줄인 소리는 읽기가 끝나면 되돌립니다(다음 읽기는 제 크기로).
    if (ducked.current) {
      ducked.current = null;
      adapter.duck?.(false);
    }
  }, [adapter, state.phase]);

  // 끼어들기 B: 읽는 동안에도 받아쓰기를 켜 둡니다(엿듣기). 소리를 줄인 동안 읽는 글과 다른 말이 들리면 멈추고,
  // 끼어들면 다음 듣기가 이 받아쓰기를 그대로 이어받아 끼어든 말의 첫머리를 살립니다. 글과 소리는 남기지 않습니다.
  const overhearing =
    bargeB &&
    bargeIn &&
    state.micEnabled &&
    state.phase === "speaking" &&
    !disabled &&
    !recording &&
    adapter.recognitionSupported;
  useEffect(() => {
    if (!overhearing) return;
    const record: Overhear = {
      stop: noop,
      route: null,
      finalText: "",
      interimText: "",
      since: Date.now(),
      customerAt: null,
      customerChars: 0,
      speaking: false,
      echo: { compact: "", lines: [] },
      ended: false,
    };
    const end = () => {
      record.ended = true;
      // 읽는 중에 받아쓰기가 스스로 끝나면 몇 번까지 다시 켭니다.
      if (overhear.current !== record || overhearRestarts.current >= OVERHEAR_RESTARTS) return;
      overhearRestarts.current += 1;
      setOverhearRound((round) => round + 1);
    };
    record.stop = adapter.listen({
      result: (finalText, interimText) => {
        if (record.route) {
          // 받아쓰기는 소리보다 늦게 나옵니다. 멈추기 직전에 나간 스피커 소리가 뒤 결과에 붙어 오면 그만큼 더 걷어 냅니다.
          record.echo = growOverheard(record.echo, finalText, interimText);
          const trimmed = trimOverheard(finalText, interimText, record.echo);
          record.route.result(trimmed.finalText, trimmed.interimText);
          return;
        }
        record.finalText = finalText;
        record.interimText = interimText;
        const heard = [finalText, interimText].filter(Boolean).join(" ");
        const { customer } = splitOverheard(heard, readSince(record.since));
        const chars = compactSpeech(customer).length;
        // 결과는 쌓여 오므로 고객 말이 늘었을 때만 새로 들린 말로 봅니다. 같은 말이 결과마다 다시 와도 시각을 새로 찍지 않습니다.
        if (chars < OVERHEARD_MIN_CHARS || chars <= record.customerChars) return;
        record.customerChars = chars;
        record.customerAt = Date.now();
        // 사람 소리로 소리를 줄인 동안 읽는 글과 다른 말이 들리면 바로 멈춥니다.
        if (ducked.current) interrupt("text", ducked.current.voiceAt);
      },
      activity: (speaking) => {
        record.speaking = speaking;
        record.route?.activity(speaking);
      },
      ready: () => record.route?.ready?.(),
      ended: () => {
        if (record.route) record.route.ended();
        else end();
      },
      failed: (reason, retryable) => {
        if (record.route) record.route.failed(reason, retryable);
        else end();
      },
      interrupted: () => {
        const route = record.route;
        if (!route) return end();
        if (route.interrupted) route.interrupted();
        else route.failed("음성 인식이 중단되었습니다. 마이크를 다시 켜거나 글로 입력해 주세요.");
      },
    });
    overhear.current = record;
    return () => {
      if (overhear.current === record) overhear.current = null;
      // 끼어들어 다음 듣기가 이어받을 받아쓰기는 닫지 않습니다.
      if (handover.current !== record) record.stop();
    };
  }, [adapter, interrupt, overhearing, overhearRound, readSince]);

  // 끼어들기: 읽는 중에 사람 소리가 잡히면 읽기를 멈추고 다시 듣습니다.
  // 실제 말 끝 측정이 켜져 있으면 끼어들기를 꺼 두어도 감지기를 돌려 목소리 시각만 남깁니다.
  useEffect(() => {
    if (!(bargeIn || measureVoice || eotB) || !state.micEnabled || !detector.supported) return;
    trace.reset();
    const stop = detector.start(
      (speaking, at, voiceAt) => {
        const now = current.current;
        if (measureVoice) trace.activity(speaking, voiceAt ?? at, now.phase === "speaking");
        if (eotB) {
          const edge = voiceEdge.current;
          voiceEdge.current = speaking
            ? {
                speaking: true,
                start: voiceAt ?? at,
                end: edge.end,
                overSpeech: now.phase === "speaking",
              }
            : {
                speaking: false,
                start: null,
                end: edge.overSpeech ? edge.end : (voiceAt ?? at),
                overSpeech: false,
              };
          setEdgeRevision((count) => count + 1);
        }
        if (!bargeIn || !speaking || now.phase !== "speaking") return;
        interrupt("voice", ducked.current?.voiceAt ?? voiceAt ?? at);
      },
      () => ({
        speaking: current.current.phase === "speaking",
        utteranceStartedAt: utteranceStartedAt.current,
      }),
      (reason) => {
        // 측정만 하던 중이면 끼어들기 안내를 띄우지 않습니다. 그 턴들은 실제 말 끝 없이 남습니다.
        if (mounted.current && bargeIn) setBargeInError(reason);
      },
      // 끼어들기 B: 읽는 중 사람 소리가 150ms 이어지면 소리를 줄이고, 400ms 이어지면 위의 시작 신호로 멈춥니다.
      // B4: 손님 목소리보다 한참 작은 말소리는 사람 말로 보지 않고 따로 알립니다.
      {
        voiceFloor: voiceFloorOn,
        ...(voiceFloorOn ? { ambient: heardAmbient } : {}),
        ...(bargeB && bargeIn
          ? {
              staged: true,
              duck: (on: boolean, at: number, voiceAt: number) => {
                if (!on) {
                  if (!ducked.current) return;
                  ducked.current = null;
                  adapter.duck?.(false);
                  return;
                }
                const now = current.current;
                if (now.phase !== "speaking") return;
                ducked.current = { voiceAt };
                adapter.duck?.(true);
                if (now.speakingTurn !== null) timer.mark(now.speakingTurn, "duck", at);
                // 소리를 줄이기 조금 전에 읽는 글과 다른 말을 이미 들었으면 바로 멈춥니다.
                const heard = overhear.current?.customerAt ?? null;
                if (heard !== null && at - heard <= OVERHEARD_RECENT_MS) interrupt("text", voiceAt);
              },
            }
          : {}),
      },
    );
    return () => {
      stop();
      trace.reset();
      voiceEdge.current = { speaking: false, start: null, end: null, overSpeech: false };
      if (ducked.current) {
        ducked.current = null;
        adapter.duck?.(false);
      }
    };
  }, [
    adapter,
    bargeB,
    bargeIn,
    detector,
    eotB,
    heardAmbient,
    interrupt,
    measureVoice,
    state.micEnabled,
    timer,
    trace,
    voiceFloorOn,
  ]);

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
      // 마이크와 누르고 말하기는 하나만 켭니다. 나중에 누른 쪽이 남고, 하던 말은 보내지 않습니다.
      if (recording || talkStarting) dropTalk();
      unlock();
      setMicReady(false);
    } else {
      stopRecognition.current();
      closeHandover();
    }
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

  function toggleBargeIn() {
    setBargeInError(null);
    setBargeIn((on) => !on);
  }

  function stopReading() {
    cancelSpeech();
    dispatch({ type: "stop_reading" });
  }

  /** 누르고 말하기로 하던 말을 보내지 않고 접습니다. */
  function dropTalk() {
    talkGeneration.current += 1;
    transcriber?.cancel();
    browserTalk?.cancel();
    talking.current = null;
    setRecording(false);
    setTalkStarting(false);
  }

  /** 음성 상담 끝내기: 받아쓰기·녹음·읽기를 모두 멈추고 오디오 장치를 놓습니다. 기다리던 답은 화면에만 옵니다. */
  function endVoice() {
    stopRecognition.current();
    closeHandover();
    cancelSpeech();
    dropTalk();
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

  /**
   * 누르고 말하기에 쓸 받아쓰기. 서버가 켜 두었으면 서버, 아니면 브라우저 받아쓰기입니다. 서버 상태를 받기 전에는
   * 어느 쪽인지 몰라 비워 둡니다(브라우저 버튼이 잠깐 보였다가 서버 버튼으로 바뀌지 않게).
   */
  const talker = serverTranscription ? transcriber : statusLoaded ? browserTalk : null;
  talkAvailable.current = talker !== null;

  /**
   * 누르고 말하기: 처음 누르면 녹음(브라우저 받아쓰기면 받아쓰기 시작), 다시 누르면 멈추고 들은 말을 보냅니다.
   */
  async function talk() {
    if (disabled || talkStarting) return;
    if (!recording) {
      if (!talker) return;
      if (current.current.awaitingReply || chat.pending !== null) return;
      const mine = ++talkGeneration.current;
      // Web Speech 와 마이크를 같이 쓰지 않습니다.
      closeHandover();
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
      talking.current = talker;
      try {
        await talker.start(() => void finishTalk());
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
    const active = talking.current;
    if (!active || finishing.current) return;
    finishing.current = true;
    const mine = talkGeneration.current;
    setRecording(false);
    setConverting(true);
    draft.current.end = Date.now();
    dispatch({ type: "notice", text: "말씀을 글로 바꾸는 중이에요." });
    try {
      const text = await active.stop();
      // 받는 사이에 끝내기를 눌렀으면 받은 글을 보내지 않습니다.
      if (mine !== talkGeneration.current) return;
      const now = Date.now();
      draft.current.transcribed = now;
      if (!text) {
        draft.current = {};
        dispatch({ type: "notice", text: "말씀을 알아듣지 못했어요. 다시 눌러 말씀해 주세요." });
        return;
      }
      dispatch({ type: "spoken", text, now, confirming: awaitingConfirm?.() ?? false });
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

  const ambientProbe = detector.measureAmbient;

  return {
    state,
    recognitionSupported: adapter.recognitionSupported,
    synthesisSupported: adapter.synthesisSupported,
    /** 서버 음성이 켜져 있는지. 안내 문구에 씁니다. */
    serverVoice,
    /** 서버 받아쓰기(누르고 말하기)를 쓸 수 있는지. */
    serverTranscription,
    /** 서버 받아쓰기 없이 브라우저 받아쓰기로 누르고 말하기를 쓸 수 있는지. */
    browserTalk: !serverTranscription && statusLoaded && browserTalk !== null,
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
    /** 듣는 중 표시판의 소리 크기 단계 저장소(0~4). 듣지 않을 때는 0입니다. */
    micLevel,
    /** 표시판이 실제 소리 크기를 받는지. false 면 표시판은 정해진 움직임을 보입니다. */
    metering: metered && metering,
    /** 이 브라우저에서 표시판 소리 크기를 재는지(휴대폰은 재지 않음). 음성 처리 안내에 씁니다. */
    meterSupported: detector.meter !== undefined,
    /** 받아쓰기가 지금 실제로 고객 말을 받는지. 설계 수정이나 화면 명령이 도는 동안, 누르고 말하기 중에는 false 입니다. */
    listeningNow: listening,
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
    /** 보낸 말의 답을 기다리는 동안에도 듣고 있는지. */
    waitHearing: listening && state.awaitingReply,
    bargeIn: bargeIn && detector.supported && bargeInError === null,
    /** 끼어들기 스위치 값(화면의 켬·끔). */
    bargeInSwitch: bargeIn,
    bargeInSupported: detector.supported,
    toggleBargeIn,
    bargeInError,
    timer,
    /** 주변 소리 재기(측정 화면). 감지기가 지원하지 않으면 null. */
    measureAmbient: ambientProbe ? (ms: number) => ambientProbe.call(detector, ms) : null,
    /** 실제로 도는 말 끝 판정 방식. 시간 기록을 내보낼 때 같이 남깁니다. */
    eot: eotB ? ("b" as const) : ("a" as const),
    /** 실제로 도는 끼어들기 방식. 끼어들기 스위치를 껐으면 B 를 골랐어도 A 로 적습니다. */
    barge: bargeB && bargeIn ? ("b" as const) : ("a" as const),
    toggleMic,
    toggleSpeech,
    stopReading,
    endVoice,
    talk,
    beforeTextSend,
    sendText,
  };
}
