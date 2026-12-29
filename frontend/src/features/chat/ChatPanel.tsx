/**
 * 음성 받아쓰기 · 글 입력 · 선택지를 같은 상담 흐름에서 표시합니다.
 * 상담 답변과 현재 화면에서 실제로 처리한 선택을 한 대화에 표시하고,
 * 업무팀의 작업은 상담 직원의 말과 섞지 않고 팀 작업 기록 한 줄로 따로 그립니다.
 */
import { createPortal } from "react-dom";
import {
  ConsultControls,
  approval,
  payment,
  commandText,
  type ScreenCommand,
} from "./screenCommands";
import {
  useContext,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import type { ChatMessage, QuickReply, QuickReplyIn } from "../../api/client";
import type { TeamNote } from "../office/officeNotes";
import {
  STATUS_LABELS,
  TEAM_LABELS,
  type DisplayStatus,
  type TeamState,
} from "../office/officeState";
import type { Team } from "../../api/client";
import { currentQuickReplies, type ChatState } from "./chatState";
import {
  awaitingSpokenConfirm,
  confirmQuestion,
  settleSpokenConfirm,
  spokenConfirmKind,
  type SpokenConfirm,
} from "./spokenConfirm";
import {
  consoleDisplay,
  mergeTranscript,
  workingTeam,
  type ConsoleDisplay,
} from "./transcriptDisplay";
import type { VoiceServer } from "./serverSpeech";
import { conditionTags, formatMessageTime } from "./transcript";
import { useVoiceConsultation, type VoiceEngineOptions } from "./useVoiceConsultation";
import { METER_BARS, useMicLevel, type MicLevelStore } from "./micLevel";
import { MicrophoneIcon, VoiceBar } from "./VoiceBar";
import { VoiceBarContext, type VoiceBarModel } from "./voiceBarContext";
import { voiceStatus, type VoiceStatusKind } from "./voiceStatus";
import { PAGE_VOICE_FLAGS } from "./voiceFlags";
import { VoiceTimingPanel } from "./VoiceTimingPanel";
import "./transcript.css";

interface Props {
  state: ChatState;
  /** PC 상담은 speechSession으로 판별하고, 음성 세션이 없는 인테리어 상담은 직접 지정합니다. */
  live?: boolean;
  disabled: boolean;
  paused?: boolean;
  onWorkspaceCommand?: ScreenCommand;
  onSend: (text: string, quickReply: QuickReplyIn | null) => void | Promise<void>;
  /** 팀 작업 기록(오피스 상태에서 파생). 대화 말풍선 사이에 시각 순으로 끼웁니다. */
  notes?: TeamNote[];
  /** 오피스 실행 상태. 음성이 대기일 때 콘솔 표시 단계를 고르는 데만 씁니다. */
  officeRunStatus?: DisplayStatus;
  /** 오피스 팀 상태(받은 이벤트). 답을 기다리는 동안 실제로 일하는 팀 이름을 보이는 데만 씁니다. */
  officeTeams?: Partial<Record<Team, TeamState>>;
  /** 선택형 설문 등 상담 안에서 작성할 화면. 기존 음성·대화 상태는 유지합니다. */
  children?: ReactNode;
  /** 작성 중인 설문이면 켭니다. 말로 상담하는 동안에도 내리지 않아 쓰던 값과 접은 상태가 남습니다. */
  keepChildren?: boolean;
  /** 설문을 음성 상담 안에 넓게 펼치는 시작 단계 배치. */
  intakeMode?: boolean;
  /** 시작 단계에서는 대화 기록을 접어 두고 입력칸은 그대로 보여 줍니다. */
  compactWelcome?: boolean;
  inputPlaceholder?: string;
  /** 음성 엔진 부품(실험 화면·시험용). 없으면 주소 플래그(?barge-in 은 끼어들기 스위치의 처음 값)와 브라우저 기본값을 씁니다. */
  voiceEngine?: VoiceEngineOptions;
  /** 턴 시간 표. 없으면 ?voice-debug 일 때만 보입니다. */
  showTimings?: boolean;
  /** 실제 상담 세션 id. 있으면 서버 음성(켜져 있을 때)과 상품 이름 읽기 사전을 씁니다.
   * 처음 값으로 읽기 경로를 정하므로, 세션이 바뀌면 key 로 다시 마운트해야 합니다. */
  speechSession?: string;
  /** PC 상담 세션이 아닌 상담의 서버 음성. speechSession 처럼 처음 값만 씁니다. */
  voiceServer?: VoiceServer;
}

const PLACEHOLDER = "예: 노트북 추천, 예산 300만 원";
const EMPTY = "무엇을 도와드릴까요? 사려는 장비 · 예산 · 용도를 말씀해 주세요.";
const NO_NOTES: TeamNote[] = [];
const PAGE_ENGINE: VoiceEngineOptions = {
  bargeIn: PAGE_VOICE_FLAGS.bargeIn,
  measureVoice: PAGE_VOICE_FLAGS.debug,
  tts: PAGE_VOICE_FLAGS.tts === "browser" ? "browser" : "auto",
  injectRecognition: PAGE_VOICE_FLAGS.inject,
  shapeSpeech: PAGE_VOICE_FLAGS.shape,
  eot: PAGE_VOICE_FLAGS.eot,
  barge: PAGE_VOICE_FLAGS.barge,
};
// 바닥에서 이만큼 안쪽에 있으면 새 기록이 올 때 따라 내려갑니다.
const FOLLOW_GAP = 48;
// 마이크가 켜져 고객 말을 기다리거나 받아쓰는 상태. 이때 음성 칸을 가장 또렷하게 보입니다.
const LISTENING_KINDS: ReadonlySet<VoiceStatusKind> = new Set([
  "listening",
  "recognizing",
  "barge_in",
  "stopped",
]);

function EndIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

/**
 * 56px 픽셀 표시판. 4 SVG 단위가 한 칸입니다. 움직임은 실제 듣기·읽기 때만 돕니다.
 * 듣는 중에 마이크 소리 크기(level)를 받으면 막대 높이가 그 크기를 따라가고, 받지 못하면 CSS 의 정해진 움직임을 씁니다.
 */
function VoiceCore({ display, level }: { display: ConsoleDisplay; level: MicLevelStore | null }) {
  const step = useMicLevel(level);
  let mark: ReactNode;
  if (level) {
    mark = (
      <g className="voice-core-signal">
        {METER_BARS[step].map((height, bar) => (
          <rect key={bar} x={10 + bar * 8} y={28 - height / 2} width="4" height={height} />
        ))}
      </g>
    );
  } else if (display === "done") {
    mark = (
      <path
        className="voice-core-mark"
        d="M14 28h4v4h-4ZM18 32h4v4h-4ZM22 36h4v4h-4ZM26 32h4v4h-4ZM30 28h4v4h-4ZM34 24h4v4h-4ZM38 20h4v4h-4Z"
      />
    );
  } else if (display === "error") {
    mark = <path className="voice-core-mark" d="M26 14h4v16h-4ZM26 36h4v4h-4Z" />;
  } else if (display === "waiting") {
    mark = <path className="voice-core-mark" d="M16 26h4v4h-4ZM26 26h4v4h-4ZM36 26h4v4h-4Z" />;
  } else {
    mark = (
      <g className="voice-core-signal">
        <rect x="10" y="24" width="4" height="8" />
        <rect x="18" y="18" width="4" height="20" />
        <rect x="26" y="14" width="4" height="28" />
        <rect x="34" y="20" width="4" height="16" />
        <rect x="42" y="24" width="4" height="8" />
      </g>
    );
  }
  return (
    <svg
      className="voice-core"
      viewBox="0 0 56 56"
      shapeRendering="crispEdges"
      aria-hidden="true"
      data-testid="voice-core"
      data-level={level ? step : undefined}
    >
      <rect className="voice-core-tile" x="2" y="2" width="52" height="52" />
      {mark}
    </svg>
  );
}

/**
 * 기록 맨 아래 '듣고 있어요' 줄. 사람은 다음 말이 나타날 자리를 보므로, 받아쓴 말이 오기 전까지 여기에 보입니다.
 * 막대는 표시판과 같은 소리 크기 단계를 반 크기로 그립니다. 상태는 음성 칸의 상태 줄이 알리므로 화면 읽기에서는 숨깁니다.
 */
function ListeningCue({ level, detail }: { level: MicLevelStore | null; detail: string }) {
  const step = useMicLevel(level);
  return (
    <li
      className="transcript-listening"
      data-testid="voice-listening"
      data-level={level ? step : undefined}
      aria-hidden="true"
    >
      <span className="transcript-listening-bars">
        {METER_BARS[step].map((height, bar) => (
          <span key={bar} style={{ height: `${height / 2}px` }} />
        ))}
      </span>
      <strong>듣고 있어요</strong>
      <span className="transcript-listening-detail">{detail}</span>
    </li>
  );
}

// 팀 기록은 지난 일의 기록이라 '지금 상태'가 아니라 그때 일어난 일로 적는다.
const NOTE_LABELS: Partial<Record<TeamNote["type"], string>> = {
  "task.started": "시작",
  "task.progress": "진행",
  "task.retrying": "다시 시도",
  "task.completed": "완료",
  "task.failed": "실패",
  "task.needs_input": "고객 확인 요청",
};

function TeamNoteRow({ note }: { note: TeamNote }) {
  return (
    <li
      className="transcript-note"
      data-team={note.team}
      data-status={note.status}
      data-testid="chat-team-note"
    >
      <div className="transcript-note-meta">
        <strong>{TEAM_LABELS[note.team]}</strong>
        <span className="transcript-note-status">
          {NOTE_LABELS[note.type] ?? STATUS_LABELS[note.status]}
        </span>
        <time dateTime={note.occurredAt}>{formatMessageTime(note.occurredAt)}</time>
      </div>
      <p className="transcript-note-message">{note.message}</p>
    </li>
  );
}

export function ChatPanel({
  state,
  disabled,
  paused = false,
  onSend,
  notes = NO_NOTES,
  officeRunStatus,
  officeTeams,
  children,
  keepChildren = false,
  intakeMode = false,
  compactWelcome = false,
  onWorkspaceCommand,
  inputPlaceholder = PLACEHOLDER,
  voiceEngine = PAGE_ENGINE,
  showTimings = PAGE_VOICE_FLAGS.debug,
  speechSession,
  live = speechSession !== undefined,
  voiceServer,
}: Props) {
  const [text, setText] = useState("");
  const [draftAt, setDraftAt] = useState<string | null>(null);
  const [pendingAt, setPendingAt] = useState<string | null>(null);
  const [pinRequest, setPinRequest] = useState(false);
  const logRef = useRef<HTMLOListElement>(null);
  const consoleRef = useRef<HTMLDivElement>(null);
  /** 음성 칸이 화면 안에 보이는지. 휴대폰에서 아래로 내려 보면 아래쪽에 얇은 음성 줄을 띄웁니다. */
  const [consoleInView, setConsoleInView] = useState(true);
  const [mounted, setMounted] = useState(false);
  const following = useRef(true);
  const controls = useContext(ConsultControls);
  const commandPending = useRef(false);
  const [executing, setExecuting] = useState(false);
  const [actions, setActions] = useState<ChatMessage[]>([]);
  const [feedback, setFeedback] = useState<{
    text: string;
    previousError: ChatState | null;
  } | null>(null);
  const activeCommand = controls?.active;
  const speechScope = useRef<object | null>(null);
  const typedScope = useRef<object | null>(null);
  /** 말로 한 승인·결제를 다시 묻고 답을 기다리는 중. 다음 입력 하나로 풀립니다. */
  const spokenConfirm = useRef<SpokenConfirm | null>(null);
  const captureSpeechScope = useCallback(() => {
    speechScope.current = activeCommand?.current?.scope ?? null;
  }, [activeCommand]);
  const awaitingConfirm = useCallback(
    () => awaitingSpokenConfirm(spokenConfirm.current, Date.now()),
    [],
  );
  async function send(input: string, chip: QuickReplyIn | null, spoken: boolean) {
    if (paused) {
      spokenConfirm.current = null;
      return "변경한 조건으로 설계 중입니다. 새 후보가 나오면 선택해 주세요.";
    }
    if (commandPending.current) return;
    let text = commandText(input);
    const modal = document.querySelector("dialog[open]:modal");
    const canAct = !modal || (controls?.inputHost && modal.contains(controls.inputHost));
    const scope = activeCommand?.current?.scope ?? null;
    const changed = (spoken ? speechScope.current : typedScope.current) !== scope;
    // 말로 한 승인·결제를 다시 물었으면 이 말이 그 답인지 먼저 봅니다. 물음은 다음 입력 하나에만 씁니다.
    const settled = settleSpokenConfirm(spokenConfirm.current, {
      text,
      chip: chip !== null,
      now: Date.now(),
      scope,
    });
    spokenConfirm.current = null;
    if (settled.type === "run") text = settled.command;
    // 말로 한 승인·결제는 바로 실행하지 않고 한 번 더 묻습니다. 글 입력과 선택지는 묻지 않습니다.
    const ask =
      settled.type === "none" && spoken && !chip && !changed && canAct && activeCommand?.current
        ? spokenConfirmKind(text)
        : null;
    if (ask) spokenConfirm.current = { command: text, kind: ask, scope, askedAt: Date.now() };
    const action =
      settled.type === "reply"
        ? settled.text
        : ask
          ? confirmQuestion(ask, text)
          : !chip && changed
            ? "입력하는 동안 화면이 바뀌었습니다. 현재 후보나 견적을 확인하고 다시 말씀해 주세요."
            : canAct
              ? (activeCommand?.current?.run(text) ??
                (!modal ? onWorkspaceCommand?.(text) : undefined))
              : undefined;
    const reply =
      action ??
      (controls && (approval.test(text) || payment.test(text))
        ? "현재 화면에서 실행할 수 없습니다. 견적과 승인 상태를 확인해 주세요."
        : undefined);
    if (reply === undefined || !controls) {
      setFeedback(null);
      return onSend(input, chip);
    }
    commandPending.current = true;
    setExecuting(true);
    try {
      const result = await reply;
      setFeedback({ text: result, previousError: state.error ? state : null });
      const at = new Date().toISOString();
      setActions((previous) => [
        ...previous,
        ...(
          [
            ["user", input],
            ["assistant", result],
          ] as const
        ).map(([role, content], i) => ({
          id: -(previous.length + i + 1),
          session_id: controls.sessionId,
          role,
          content,
          created_at: at,
          nlu: null,
          quick_replies: [],
        })),
      ]);
      return result;
    } finally {
      commandPending.current = false;
      setExecuting(false);
    }
  }
  const voiceBase =
    voiceServer?.base ??
    (speechSession ? `/api/pc-consult/sessions/${encodeURIComponent(speechSession)}` : undefined);
  const voice = useVoiceConsultation({
    chat: state,
    onSend: send,
    onSpeechStart: captureSpeechScope,
    awaitingConfirm,
    disabled,
    // 설계 수정 중과 화면 명령이 도는 동안에는 듣지 않습니다. 그사이 한 말은 바뀐 화면에서 막히기 때문입니다.
    paused: paused || executing,
    engine: voiceEngine,
    speechEndpoint: voiceBase && `${voiceBase}/speech`,
    transcriptionEndpoint: voiceBase && `${voiceBase}/transcription`,
    correctionEndpoint: voiceBase && `${voiceBase}/transcript-correction`,
    checkEndpoint: voiceBase && `${voiceBase}/transcript-check`,
    request: voiceServer?.fetch,
    // 서버 음성은 영문 이름을 한글로 적어 보내야 덜 틀리게 읽습니다(docs/voice/RESULTS.md 16절).
    koreanNames: voiceServer ? voiceServer.koreanNames : true,
  });
  const { micEnabled, speechEnabled, finalText, interimText, speakingKind } = voice.state;
  // 즉시 반응을 읽는 동안은 아직 답을 기다리는 중이라 표시판은 보내는 중 모양으로 둡니다(문구는 voiceStatus).
  const phase =
    voice.state.phase === "speaking" && speakingKind === "ack" ? "sending" : voice.state.phase;
  const busy = disabled || paused || executing || state.pending !== null;
  // 답을 기다리는 동안 듣는 말도 받아쓰는 중으로 보입니다.
  const hearing = phase === "listening" || phase === "transcribing" || voice.waitHearing;
  const hasVoiceText =
    Boolean(finalText || interimText) &&
    (voice.waitHearing || (phase !== "sending" && phase !== "speaking"));
  const display = consoleDisplay(phase, officeRunStatus);
  // 화면에서 바로 처리한 말과 답(actions)도 대화의 일부로 셉니다.
  const messages = actions.length
    ? [...state.messages, ...actions].sort((a, b) => a.created_at.localeCompare(b.created_at))
    : state.messages;
  const lastRequest = messages.findLastIndex((message) => message.role === "user");
  const answered =
    lastRequest >= 0 &&
    messages.slice(lastRequest + 1).some((message) => message.role === "assistant");
  // 받은 신호만으로 지금 상태 하나를 정합니다. 진행률이나 남은 시간은 만들지 않습니다.
  const status = voiceStatus({
    phase: voice.state.phase,
    speakingKind,
    audible: voice.audible,
    micEnabled,
    preparing: voice.connecting || voice.talkStarting,
    recording: voice.recording,
    converting: voice.converting,
    heard: Boolean(finalText || interimText) || voice.state.speechActive,
    understanding: voice.understanding || voice.correcting !== null,
    confirming: voice.confirming !== null,
    team: workingTeam(officeTeams),
    runStatus: officeRunStatus,
    answered,
    interruption: voice.state.interruption,
    retry: voice.state.retry,
    error: voice.state.error,
    errorKind: voice.state.errorKind,
    notice: voice.state.notice,
    chatError: state.error,
    chatLimited: state.errorStatus === 429,
    bargeIn: voice.bargeIn,
    waitHearing: voice.waitHearing,
    quietReply: voice.state.awaitingReply && voice.state.silentReply,
    queued: voice.state.queued !== null,
  });
  // 마이크가 실제로 소리를 받는 중이고(받아쓰기 또는 누르고 말하기) 상태 글자도 듣는 쪽일 때만 켭니다.
  // 설계 수정이나 화면 명령이 도는 동안에는 받아쓰기를 멈추므로 켜지 않습니다.
  const listeningLook = (voice.listeningNow || voice.recording) && LISTENING_KINDS.has(status.kind);
  // 마이크 소리 크기를 받으면 표시판과 아래쪽 표시가 그 크기로 움직입니다.
  const level = listeningLook && voice.metering ? voice.micLevel : null;
  const listeningCue = listeningLook && !hasVoiceText && voice.correcting === null;
  const bar: VoiceBarModel = {
    status,
    heard: hearing ? [finalText, interimText].filter(Boolean).join(" ") : "",
    micEnabled,
    micDisabled: !voice.recognitionSupported || disabled,
    reading: phase === "speaking",
    toggleMic: voice.toggleMic,
    stopReading: voice.stopReading,
    talk:
      voice.serverTranscription || voice.browserTalk
        ? {
            label: voice.talkStarting
              ? "마이크 여는 중"
              : voice.recording
                ? "보내기"
                : "누르고 말하기",
            pressed: voice.recording,
            disabled: voice.talkStarting || (!voice.recording && busy),
            run: () => void voice.talk(),
          }
        : null,
    level,
  };
  const voiceActive = micEnabled || speechEnabled || voice.recording;
  // 말로 상담하는 동안에는 첫 화면 카드·안내 대신 대화를 챗봇처럼 크게 보여 줍니다.
  // 글로 보낸 턴은 답을 기다리는 동안에도 카드를 누를 수 있게 그대로 둡니다.
  const spokenTurn = voice.state.sentEndpoint?.turnId === voice.state.turnId;
  const voiceChat =
    micEnabled ||
    voice.recording ||
    voice.converting ||
    voice.correcting !== null ||
    (spokenTurn && (phase === "sending" || phase === "speaking"));
  // 첫 화면에서는 기록을 접어 두되, 고객이 한마디라도 하면 펼칩니다. 접힌 채로는 답이 온 것을 알 수 없습니다.
  const hasUserMessage = messages.some((message) => message.role === "user");
  const talked = state.pending !== null || hasUserMessage;
  const folded = compactWelcome && !voiceChat && !talked;
  const History = folded ? "details" : "div";
  // 지금 읽고 있는 답. 즉시 반응을 읽는 동안은 표시하지 않습니다.
  const readingId =
    voice.state.phase === "speaking" && speakingKind === "content"
      ? (messages.findLast((message) => message.role === "assistant")?.id ?? null)
      : null;
  const entries = mergeTranscript(messages, notes);
  const chips = currentQuickReplies({ ...state, messages });
  // 팀 기록은 최근 12개까지라 개수가 그대로여도 새 기록이 올 수 있습니다. 마지막 seq 로 봅니다.
  const lastNoteSeq = notes.at(-1)?.seq ?? 0;
  const latestRequest = messages.findLast((message) => message.role === "user") ?? null;
  const latestTags = latestRequest ? conditionTags(latestRequest) : [];

  useEffect(() => {
    if (hasVoiceText) setDraftAt((previous) => previous ?? new Date().toISOString());
    else setDraftAt(null);
  }, [hasVoiceText]);

  useEffect(() => {
    setMounted(true);
    const element = consoleRef.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    // 화면이 바쁘면 여러 변화가 한 번에 묶여 옵니다. 마지막 것이 지금 상태라, 첫 것을 쓰면 옛 상태에 머뭅니다.
    const observer = new IntersectionObserver((entries) => {
      const latest = entries.at(-1);
      if (latest) setConsoleInView(latest.isIntersecting);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // 첫 화면에서 말로 상담을 시작하면 위쪽 카드가 빠지면서 음성 칸이 따라 올라갑니다.
  // 휴대폰이나 낮은 노트북 창에서는 음성 칸이 화면이나 대화 칸 밖으로 나가므로, 대화가 보이는 자리로 옮깁니다.
  useLayoutEffect(() => {
    if (!voiceChat || keepChildren) return;
    const element = consoleRef.current;
    if (!element) return;
    const box = element.getBoundingClientRect();
    // 넓은 화면에서는 대화 칸이 안에서 따로 스크롤되어, 창 안에 있어도 칸에 가려질 수 있습니다.
    const frame = element.closest(".consult-dock")?.getBoundingClientRect();
    const top = Math.max(0, frame?.top ?? 0);
    const bottom = Math.min(window.innerHeight, frame?.bottom ?? window.innerHeight);
    if (box.top >= top && box.bottom <= bottom) return;
    element.closest(".consultation-transcript")?.scrollIntoView({ block: "start" });
  }, [voiceChat, keepChildren]);

  useEffect(() => {
    setPendingAt(state.pending === null ? null : new Date().toISOString());
  }, [state.pending]);

  // 가장 최근 고객 요청이 기록 영역 위로 밀려났을 때만 위쪽에 요약을 고정합니다.
  const updateLogPosition = useCallback(() => {
    const log = logRef.current;
    if (!log) return;
    following.current = log.scrollHeight - log.scrollTop - log.clientHeight <= FOLLOW_GAP;
    const requests = log.querySelectorAll<HTMLElement>('[data-testid="chat-user"]');
    const request = requests[requests.length - 1];
    const hidden =
      request !== undefined &&
      log.scrollHeight > log.clientHeight &&
      request.getBoundingClientRect().bottom <= log.getBoundingClientRect().top + 1;
    setPinRequest((previous) => (previous === hidden ? previous : hidden));
  }, []);

  useEffect(() => {
    const log = logRef.current;
    if (!log) return;
    if (following.current) log.scrollTop = log.scrollHeight;
    updateLogPosition();
  }, [
    messages.length,
    lastNoteSeq,
    state.pending,
    finalText,
    interimText,
    listeningCue,
    updateLogPosition,
  ]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    voice.sendText(trimmed, null);
    setText("");
  }

  function choose(chip: QuickReply) {
    if (busy) return;
    const picked = chip.slot && chip.value ? { slot: chip.slot, value: chip.value } : null;
    voice.sendText(chip.label, picked);
  }

  const composer = (
    <>
      <form className="chat-form" onSubmit={submit}>
        {controls?.inputHost && (
          <button
            type="button"
            aria-label={micEnabled ? "마이크 끄기" : "마이크 켜기"}
            aria-pressed={micEnabled}
            disabled={!voice.recognitionSupported || disabled}
            onClick={voice.toggleMic}
          >
            <MicrophoneIcon />
          </button>
        )}
        <input
          value={text}
          onChange={(event) => {
            if (!text) typedScope.current = activeCommand?.current?.scope ?? null;
            setText(event.target.value);
          }}
          placeholder={inputPlaceholder}
          maxLength={500}
          aria-label="채팅 입력"
          disabled={disabled}
          data-testid="chat-input"
        />
        <button type="submit" disabled={busy || text.trim() === ""} data-testid="chat-send">
          <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="m12 5 7 7M12 5l-7 7M12 5v15" />
          </svg>
          <span className="transcript-sr-only">보내기</span>
        </button>
      </form>
      {feedback && (
        <p className="screen-command-feedback" role="status">
          {feedback.text}
        </p>
      )}
    </>
  );
  return (
    <section
      id="conversation"
      className="panel chat consultation-transcript"
      aria-label="음성 상담"
      data-mode="live"
      data-intake={intakeMode || undefined}
      data-voice-chat={voiceChat || undefined}
    >
      <header className="transcript-header">
        <div className="transcript-title">
          <h2>{intakeMode ? "상담 시작하기" : "음성 상담"}</h2>
        </div>
        <div className="transcript-switches">
          <button
            type="button"
            className="voice-reply-button"
            data-testid="voice-barge-in"
            aria-pressed={voice.bargeInSwitch}
            onClick={voice.toggleBargeIn}
            disabled={!voice.bargeInSupported}
            title="답을 읽는 동안 말씀하시면 읽기를 멈춰요"
          >
            <span>끼어들기</span>
            <span className="voice-reply-switch" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="voice-reply-button"
            data-testid="voice-reply"
            aria-pressed={speechEnabled}
            onClick={voice.toggleSpeech}
            disabled={!voice.synthesisSupported}
          >
            <span>음성 답</span>
            <span className="voice-reply-switch" aria-hidden="true" />
          </button>
        </div>
      </header>
      <div className="transcript-voice-section">
        <div
          ref={consoleRef}
          className="voice-console"
          data-phase={phase}
          data-display={display}
          data-status={status.kind}
          data-listening={listeningLook || undefined}
          data-meter={level ? "on" : undefined}
        >
          <VoiceCore display={display} level={level} />
          <div className="voice-console-copy">
            <p className="voice-indicator" role="status" data-testid="voice-status">
              {status.label}
            </p>
            <p className="voice-console-detail" title={status.detail}>
              {status.detail}
            </p>
          </div>
          <div className="voice-controls">
            {phase === "speaking" ? (
              <button
                type="button"
                className="voice-stop"
                onClick={voice.stopReading}
                data-testid="voice-stop"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
                </svg>
                <span>그만 읽기</span>
              </button>
            ) : (
              <button
                type="button"
                className="voice-mic-button"
                data-testid="voice-mic"
                data-variant="primary"
                aria-pressed={micEnabled}
                onClick={voice.toggleMic}
                disabled={!micEnabled && (!voice.recognitionSupported || disabled)}
              >
                <MicrophoneIcon />
                <span className="voice-button-text">
                  {micEnabled ? "마이크 끄기" : "마이크 켜기"}
                </span>
              </button>
            )}
            {bar.talk && phase !== "speaking" && (
              <button
                type="button"
                className="voice-talk-button"
                data-testid="voice-talk"
                aria-pressed={bar.talk.pressed}
                onClick={bar.talk.run}
                disabled={bar.talk.disabled}
              >
                <MicrophoneIcon />
                <span className="voice-button-text">{bar.talk.label}</span>
              </button>
            )}
            {voiceActive && (
              <button
                type="button"
                className="voice-end-button"
                data-testid="voice-end"
                onClick={voice.endVoice}
              >
                <EndIcon />
                <span className="voice-button-text">음성 상담 끝내기</span>
              </button>
            )}
          </div>
        </div>
        <div className="voice-notes" data-voice-chat={voiceChat || undefined}>
          <details className="voice-privacy">
            <summary>음성 처리 안내</summary>
            <p>
              음성은 Chrome 음성 인식 서비스로 보내 글자로 바꿉니다. 녹음 파일은 만들거나 저장하지
              않습니다. 음성 답은 AI 가 만든 목소리로 읽습니다.
              {voice.meterSupported &&
                " 마이크가 켜져 있는 동안 말소리가 들리는지 보여 드리려고 소리 크기만 브라우저 안에서 재고, 녹음하거나 보내지 않습니다."}
              {voice.serverVoice &&
                " 서버 음성이 켜져 있어 답 글을 음성 합성 서비스로 보내 소리로 바꿉니다."}
              {voice.serverTranscription &&
                " 누르고 말하기를 쓰면 그동안의 마이크 소리를 상담 서버를 거쳐 받아쓰기 서비스(OpenAI)로 보냅니다. 소리는 글로 바꾼 뒤 저장하지 않습니다."}
              {voice.serverCorrection &&
                " 받아쓴 글은 보내기 전에 상담 서버를 거쳐 OpenAI 로 보내 잘못 받아쓴 낱말을 고칩니다. 상담 답을 만들 때와 같은 곳이고, 글은 저장하지 않습니다."}
              {voice.bargeInSupported &&
                " 끼어들기를 켜면 말소리를 알아채려고 마이크가 계속 켜져 있고, 소리 크기만 브라우저 안에서 확인합니다."}
            </p>
          </details>
        </div>
        {!voice.recognitionSupported && (
          <p className="voice-help">
            이 브라우저는 음성 받아쓰기를 지원하지 않습니다. 글 입력으로 상담할 수 있어요.
          </p>
        )}
        {!voice.synthesisSupported && (
          <p className="voice-help">
            이 브라우저는 음성 읽기를 지원하지 않습니다. 답변은 글로 표시됩니다.
          </p>
        )}
        {voice.state.notice && (
          <p className="voice-help" role="status" data-testid="voice-notice">
            {voice.state.notice}
          </p>
        )}
        {voice.bargeInError && <p className="voice-help">{voice.bargeInError}</p>}
        {voice.textSuggested && (
          <p className="voice-help" data-testid="voice-text-suggest">
            말로는 상품 이름이 잘 전달되지 않고 있어요. 아래 입력칸에 적어 주시면 더 정확해요.
          </p>
        )}
        {voice.state.error && (
          <p className="voice-error" role="alert">
            {voice.state.error}
          </p>
        )}
      </div>
      {(keepChildren || !voiceChat) && (
        <VoiceBarContext.Provider value={bar}>{children}</VoiceBarContext.Provider>
      )}
      <div className="transcript-conversation">
        <History className="transcript-history">
          {folded ? (
            <summary className="transcript-log-heading">대화 기록 펼쳐 보기</summary>
          ) : (
            <h3 className="transcript-log-heading">대화 기록</h3>
          )}
          <div className="transcript-log-wrap">
            {pinRequest && latestRequest && (
              <div className="transcript-request" aria-hidden="true">
                <p>
                  <b>고객 요청</b> {latestRequest.content}
                </p>
                {latestTags.length > 0 && (
                  <p className="transcript-request-tags">
                    {latestTags.map((tag) => (
                      <span key={tag.label}>
                        {tag.label} {tag.value}
                      </span>
                    ))}
                  </p>
                )}
              </div>
            )}
            <ol
              className="chat-log transcript-log"
              ref={logRef}
              onScroll={updateLogPosition}
              data-testid="chat-log"
              aria-label="대화 기록"
              aria-live="polite"
              aria-relevant="additions"
            >
              {state.messages.length === 0 &&
                notes.length === 0 &&
                state.pending === null &&
                !finalText &&
                !interimText && <li className="transcript-empty">{EMPTY}</li>}
              {entries.map((entry) =>
                entry.kind === "notes" ? (
                  <li key={`notes-${entry.notes[0].seq}`} className="transcript-note-group">
                    <p className="transcript-note-heading">팀 작업 기록</p>
                    <ol className="transcript-notes">
                      {entry.notes.map((note) => (
                        <TeamNoteRow key={note.seq} note={note} />
                      ))}
                    </ol>
                  </li>
                ) : (
                  <li
                    key={`message-${entry.message.id}`}
                    className={`chat-msg chat-${entry.message.role}${
                      entry.message.id === readingId ? " chat-reading" : ""
                    }`}
                    data-testid={`chat-${entry.message.role}`}
                  >
                    <div className="transcript-meta">
                      <strong>{entry.message.role === "user" ? "고객" : "AI 상담 직원"}</strong>
                      {entry.message.id === readingId && (
                        <span className="transcript-reading" data-testid="voice-reading-mark">
                          읽는 중
                        </span>
                      )}
                      <time dateTime={entry.message.created_at}>
                        {formatMessageTime(entry.message.created_at)}
                      </time>
                    </div>
                    <p className="transcript-content">{entry.message.content}</p>
                    {Boolean(entry.message.sources?.length) && (
                      <div>
                        <strong>출처</strong>
                        <ul aria-label="답변 근거">
                          {entry.message.sources?.map((source, index) => (
                            <li key={index}>
                              {source.url && /^https?:\/\//i.test(source.url) ? (
                                <a href={source.url} target="_blank" rel="noreferrer">
                                  {source.title || source.url}
                                </a>
                              ) : (
                                source.title
                              )}
                              {source.text && <p>{source.text}</p>}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {conditionTags(entry.message).length > 0 && (
                      <ul className="transcript-tags" aria-label="파악한 조건">
                        {conditionTags(entry.message).map((tag) => (
                          <li key={tag.label}>
                            <span>{tag.label}</span> {tag.value}
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ),
              )}
              {state.pending !== null && (
                <li className="chat-msg chat-user chat-pending">
                  <div className="transcript-meta">
                    <strong>고객</strong>
                    <span>보내는 중</span>
                    {pendingAt && <time dateTime={pendingAt}>{formatMessageTime(pendingAt)}</time>}
                  </div>
                  <p className="transcript-content">{state.pending}</p>
                </li>
              )}
              {live && state.pending !== null && !hasUserMessage && (
                <li className="transcript-meta">
                  첫 답변은 GPU 준비로 시간이 더 걸릴 수 있어요. 이 창을 열어 두세요.
                </li>
              )}
              {voice.correcting !== null && state.pending === null && (
                <li className="chat-msg chat-user transcript-draft" data-testid="voice-correcting">
                  <div className="transcript-meta">
                    <strong>고객</strong>
                    <span>받아쓴 글 다듬는 중</span>
                  </div>
                  <p className="transcript-content">{voice.correcting}</p>
                </li>
              )}
              {voice.confirming !== null && state.pending === null && (
                <li className="chat-msg chat-assistant voice-confirm" data-testid="voice-confirm">
                  <div className="transcript-meta">
                    <strong>상품 이름 확인</strong>
                    <span>보내기 전에 확인해 주세요</span>
                  </div>
                  <p className="transcript-content">{voice.confirming.question}</p>
                  <div className="chips" role="group" aria-label="상품 이름 후보">
                    {voice.confirming.options.map((option) => (
                      <button
                        type="button"
                        key={option.label}
                        className="chip"
                        disabled={busy}
                        data-testid="voice-confirm-option"
                        onClick={() => voice.chooseConfirm(option)}
                      >
                        {option.label}
                      </button>
                    ))}
                    <button
                      type="button"
                      className="chip"
                      data-testid="voice-confirm-edit"
                      onClick={() => {
                        const base = voice.dismissConfirm();
                        if (!base) return;
                        // 채운 글은 지금 화면에서 고쳐 보내는 글이라, 입력칸에 친 것처럼 지금 화면을 잡습니다.
                        typedScope.current = activeCommand?.current?.scope ?? null;
                        setText(base);
                      }}
                    >
                      직접 고치기
                    </button>
                  </div>
                </li>
              )}
              {hasVoiceText && (
                <li className="chat-msg chat-user transcript-draft" data-testid="voice-transcript">
                  <div className="transcript-meta">
                    <strong>고객</strong>
                    <span>{hearing ? "받아쓰는 중" : "인식 내용 · 보내지 않음"}</span>
                    {draftAt && <time dateTime={draftAt}>{formatMessageTime(draftAt)}</time>}
                  </div>
                  <p className="transcript-content">
                    {finalText}
                    <span className="transcript-interim">
                      {finalText && interimText ? " " : ""}
                      {interimText}
                    </span>
                    <span className="transcript-caret" aria-hidden="true" />
                  </p>
                </li>
              )}
              {listeningCue && <ListeningCue level={level} detail={status.detail} />}
            </ol>
          </div>
        </History>
        {chips.length > 0 && (
          <div className="chips" role="group" aria-label="선택지">
            {chips.map((chip) => (
              <button
                type="button"
                key={`${chip.slot ?? ""}:${chip.value ?? chip.label}`}
                className="chip"
                disabled={busy}
                data-testid="chat-chip"
                onClick={() => choose(chip)}
              >
                {chip.label}
              </button>
            ))}
          </div>
        )}
        {controls?.inputHost ? createPortal(composer, controls.inputHost) : composer}
        {state.error && feedback?.previousError !== state && voice.state.error !== state.error && (
          <p className="error" role="alert">
            {state.error}
          </p>
        )}
      </div>
      {showTimings && (
        <VoiceTimingPanel
          timer={voice.timer}
          eot={voice.eot}
          barge={voice.barge}
          measureAmbient={voice.measureAmbient}
        />
      )}
      {mounted &&
        !consoleInView &&
        (voiceActive || voice.state.awaitingReply) &&
        createPortal(
          <VoiceBarContext.Provider value={bar}>
            <VoiceBar placement="dock" />
          </VoiceBarContext.Provider>,
          document.body,
        )}
    </section>
  );
}
