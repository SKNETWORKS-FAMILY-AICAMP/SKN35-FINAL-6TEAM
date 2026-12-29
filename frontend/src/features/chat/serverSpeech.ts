/**
 * 서버 음성 읽기. 받아쓰기는 브라우저 그대로 두고, 읽기만 서버가 만든 음성(WAV)으로 바꿉니다.
 * 서버 음성이 꺼져 있거나 실패하면 그 문장은 브라우저 음성으로 읽습니다.
 *
 * - 문장 하나를 다 받은 뒤 재생합니다(서버는 끊긴 것으로 검출된 음성은 주지 않습니다).
 * - 받기와 디코딩을 합쳐 4초 안에 못 끝내면 그 문장은 브라우저로 읽습니다.
 * - 재생 중 오디오 시계가 멈추거나, 끝 신호 없이 음성 길이를 넘기면서 덜 읽었으면 문장 전체를 브라우저로 다시 읽습니다.
 * - 문장 하나의 stop 은 재생만 멈춥니다. 미리 받은 것은 cancelAll 이 버립니다.
 * - started 는 소리를 예약한 시각입니다. 실제 스피커 출력은 장치 지연만큼 늦습니다.
 */
import type { SpeakCallbacks, SpeakOptions, SpeechAdapter, SpeechStatus } from "./browserSpeech";
import { splitSentences } from "./sentenceSplitter";

export interface AudioBufferLike {
  duration: number;
}

export interface AudioSourceLike {
  buffer: AudioBufferLike | null;
  onended: (() => void) | null;
  connect(destination: unknown): unknown;
  start(): void;
  stop(): void;
}

export interface GainNodeLike {
  gain: {
    value: number;
    setTargetAtTime?(target: number, startTime: number, timeConstant: number): unknown;
  };
  connect(destination: unknown): unknown;
}

export interface AudioContextLike {
  readonly state: string;
  readonly currentTime: number;
  readonly destination: unknown;
  resume(): Promise<void>;
  decodeAudioData(data: ArrayBuffer): Promise<AudioBufferLike>;
  createBufferSource(): AudioSourceLike;
  /** 있으면 소리를 줄이는 마디(끼어들기 B)를 거쳐 냅니다. */
  createGain?(): GainNodeLike;
  close?(): Promise<void>;
}

/** 상담이 쓰는 서버 음성. PC 상담은 상담 세션 아래, 가구 상담은 로그인한 고객 아래에 주소가 있습니다. */
export interface VoiceServer {
  /** `/speech`, `/transcription`, `/transcript-correction`, `/transcript-check` 앞에 붙는 주소. */
  base: string;
  /** 요청마다 더할 것이 있을 때(가구 상담의 확인 헤더). 없으면 fetch 를 그대로 씁니다. */
  fetch?: typeof fetch;
  /** 영문 이름을 사전의 한글 이름으로 바꿔 보냅니다. 가구 시리즈 이름은 원문대로 보내면 영어로 읽습니다. */
  koreanNames?: boolean;
}

export interface ServerSpeechOptions {
  /** `/api/pc-consult/sessions/{id}/speech` */
  endpoint: string;
  /** 켜면 영문 이름도 말로 바꾼 글을 받습니다(VoiceServer.koreanNames). */
  koreanNames?: boolean;
  /** 받아쓰기와 대체 읽기. 보통 브라우저 음성입니다. */
  fallback: SpeechAdapter;
  fetch?: typeof fetch;
  createContext?: () => AudioContextLike | null;
  now?: () => number;
  /** ?tts=browser. 사전만 받고 읽기는 브라우저로 합니다. */
  forceBrowser?: boolean;
  timeoutMs?: number;
}

/** 서버가 받는 가장 긴 읽기 글. 넘으면 그 문장은 브라우저로 읽습니다. */
export const MAX_SERVER_CHARS = 500;
/**
 * 서버는 같은 글을 여러 번 만들어 고르느라 2~3초 걸립니다(2026-12-29 실측). 느린 인터넷에서 소리를 받는 시간까지 더했습니다.
 * 넘기면 그 문장만 브라우저 목소리로 들립니다. 상담 도중에 목소리가 바뀌는 것보다 조금 더 기다리는 편이 낫습니다.
 */
export const REQUEST_TIMEOUT_MS = 6000;
/** 이보다 긴 글은 한 글자에 이만큼씩 더 기다립니다. 2026-12-28 실측으로 50자는 1.7초, 135자는 3.3초 걸렸습니다. */
const LONG_TEXT_CHARS = 60;
const MS_PER_LONG_CHAR = 25;
/**
 * 이보다 짧은 글은 따로 만들지 않고 이웃 문장에 붙입니다. 같은 글을 여러 번 만들어 보면 짧을수록 목소리 높이가
 * 흔들립니다(2026-12-28, 18자 문장 네 번에 163~222Hz). 따로 읽으면 그 문장만 다른 사람 목소리처럼 들립니다.
 */
export const MIN_PIECE_CHARS = 30;
/** 이어서 만드는 글의 상한. 숫자를 한글로 풀면 길어지므로 서버가 받는 길이의 절반만 씁니다. */
export const MAX_PIECE_CHARS = 250;
/** 재생 중 오디오 시계가 이만큼 안 움직이면 브라우저로 넘깁니다. */
export const STALL_MS = 600;
/** 재생 진행을 보는 간격. */
export const PROGRESS_MS = 300;
/** 끝 신호가 오지 않을 때 음성 길이에 더해 기다리는 시간. */
export const END_SLACK_MS = 2000;
export const CIRCUIT_OPEN_MS = 60_000;
/** 끼어들기 B 가 사람 소리를 잡았을 때 읽는 소리 크기(약 -10dB). */
export const DUCK_GAIN = 0.3;
/** 소리 크기를 바꿀 때 따라가는 시간 상수(초). 딸깍 소리가 나지 않을 만큼만 부드럽게 바꿉니다. */
const DUCK_TIME_CONSTANT_S = 0.02;
const FAILURES_TO_OPEN = 2;
/** 미리 받는 답 문장 수 상한. 계속 들고 있는 고정 문장(즉시 반응·진행 안내)은 세지 않습니다. */
const MAX_ENTRIES = 6;
const MAX_BYTES = 8_000_000;

type Failure = "provider" | "limit" | "rejected" | "aborted";
type Result =
  | { ok: true; buffer: AudioBufferLike; fetchMs: number; bytes: number }
  | { ok: false; failure: Failure; retryAfterMs?: number };

interface Entry {
  keep: boolean;
  controller: AbortController;
  promise: Promise<Result>;
  settled: Result | null;
  /** cancelAll·밀어내기로 버린 요청. 늦게 끝나도 회로에 반영하지 않습니다. */
  cancelled: boolean;
}

/**
 * 답 문장들을 합성 요청 단위로 묶습니다. 첫 덩어리는 빨리 읽기 시작하려고 짧게 두고, 나머지는 한 번에 만들어
 * 같은 목소리로 잇습니다. 나머지가 짧으면 앞 덩어리에 붙입니다.
 */
export function groupSentences(sentences: readonly string[]): string[] {
  const pieces: string[] = [];
  for (const sentence of sentences) {
    const last = pieces.at(-1);
    const open = pieces.length > 1 || (last !== undefined && last.length < MIN_PIECE_CHARS);
    if (last !== undefined && open && last.length + sentence.length < MAX_PIECE_CHARS)
      pieces[pieces.length - 1] = `${last} ${sentence}`;
    else pieces.push(sentence);
  }
  const tail = pieces.at(-1);
  const before = pieces.at(-2);
  if (tail === undefined || before === undefined || tail.length >= MIN_PIECE_CHARS) return pieces;
  if (before.length + tail.length >= MAX_PIECE_CHARS) return pieces;
  return [...pieces.slice(0, -2), `${before} ${tail}`];
}

function audioConstructor(): typeof AudioContext | undefined {
  if (typeof window === "undefined") return undefined;
  return (
    window.AudioContext ??
    (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
  );
}

function defaultContext(): AudioContextLike | null {
  const Constructor = audioConstructor();
  return Constructor ? (new Constructor() as unknown as AudioContextLike) : null;
}

export function createServerSpeech(options: ServerSpeechOptions): SpeechAdapter & {
  /** 시험용: 지금 서버 경로를 쓰는지. */
  usingServer(): boolean;
} {
  const fallback = options.fallback;
  const request = options.fetch ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const now = options.now ?? (() => Date.now());
  const timeoutMs = options.timeoutMs ?? REQUEST_TIMEOUT_MS;
  const createContext = options.createContext ?? defaultContext;
  // 화면을 그릴 때마다 오디오 장치를 열지 않도록, 지원 여부만 먼저 봅니다.
  const audioSupported = options.createContext !== undefined || audioConstructor() !== undefined;
  const entries = new Map<string, Entry>();
  let context: AudioContextLike | null | undefined;
  /** 서버 음성이 거쳐 나가는 소리 크기 마디. 장치(context)마다 하나입니다. */
  let output: { context: AudioContextLike; node: GainNodeLike } | null = null;
  let ducked = false;
  let enabled = false;
  let failures = 0;
  let openUntil = 0;
  let trialRunning = false;
  /** 회로가 열릴 때마다 올립니다. 열리기 전에 시작한 요청의 성공은 회로를 닫지 못합니다. */
  let epoch = 0;

  function audio(): AudioContextLike | null {
    if (context === undefined) {
      try {
        context = createContext();
      } catch {
        context = null;
      }
    }
    return context;
  }

  /** 소리를 내보낼 곳. 소리 크기 마디를 만들 수 있으면 그것을 거칩니다. */
  function destination(context: AudioContextLike): unknown {
    if (!context.createGain) return context.destination;
    if (output?.context !== context) {
      const node = context.createGain();
      node.connect(context.destination);
      node.gain.value = ducked ? DUCK_GAIN : 1;
      output = { context, node };
    }
    return output.node;
  }

  function setDuck(on: boolean) {
    ducked = on;
    if (!output) return;
    const target = on ? DUCK_GAIN : 1;
    const { gain } = output.node;
    if (gain.setTargetAtTime)
      gain.setTargetAtTime(target, output.context.currentTime, DUCK_TIME_CONSTANT_S);
    else gain.value = target;
  }

  /** 회로: 닫힘이면 씀. 열린 시간이 지나면 시험 요청 하나만 보냅니다. */
  function available(): boolean {
    if (!enabled || options.forceBrowser || !audioSupported || context === null) return false;
    if (openUntil === 0) return true;
    if (now() < openUntil) return false;
    return !trialRunning;
  }

  function open(until: number) {
    // 여러 429 가 겹쳐도 더 긴 대기를 지킵니다.
    openUntil = Math.max(openUntil, until);
    failures = 0;
    epoch += 1;
  }

  function record(result: Result, trial: boolean, startedEpoch: number) {
    if (trial) trialRunning = false;
    if (result.ok) {
      if (startedEpoch !== epoch) return;
      failures = 0;
      if (trial) openUntil = 0;
      return;
    }
    if (result.failure === "limit") {
      open(now() + (result.retryAfterMs ?? CIRCUIT_OPEN_MS));
      return;
    }
    if (result.failure !== "provider") return; // 취소·거절(422 등)은 장애로 세지 않습니다.
    if (startedEpoch !== epoch && !trial) return;
    failures += 1;
    if (trial || failures >= FAILURES_TO_OPEN) open(now() + CIRCUIT_OPEN_MS);
  }

  function drop(text: string, entry: Entry) {
    if (!entry.settled) {
      entry.cancelled = true;
      entry.controller.abort();
    }
    entries.delete(text);
  }

  function totalBytes(): number {
    let total = 0;
    for (const entry of entries.values()) if (entry.settled?.ok) total += entry.settled.bytes;
    return total;
  }

  function evict() {
    let loose = 0;
    for (const entry of entries.values()) if (!entry.keep) loose += 1;
    for (const [text, entry] of entries) {
      if (loose <= MAX_ENTRIES && totalBytes() <= MAX_BYTES) return;
      if (entry.keep) continue;
      drop(text, entry);
      loose -= 1;
    }
  }

  function start(text: string, keep: boolean): Entry {
    const controller = new AbortController();
    const trial = openUntil !== 0;
    if (trial) trialRunning = true;
    const startedEpoch = epoch;
    const startedAt = now();
    const entry: Entry = {
      keep,
      controller,
      settled: null,
      cancelled: false,
      promise: Promise.resolve({ ok: false, failure: "aborted" }),
    };
    const work = (async (): Promise<Result> => {
      try {
        const response = await request(options.endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
          credentials: "same-origin",
          signal: controller.signal,
        });
        if (!response.ok) {
          if (response.status === 429) {
            const seconds = Number(response.headers.get("Retry-After"));
            return {
              ok: false,
              failure: "limit",
              retryAfterMs: Number.isFinite(seconds) && seconds > 0 ? seconds * 1000 : undefined,
            };
          }
          return {
            ok: false,
            failure: response.status >= 500 ? "provider" : "rejected",
          };
        }
        const data = await response.arrayBuffer();
        // 받는 사이에 놓았으면(release) 오디오 장치를 다시 열지 않습니다.
        if (entry.cancelled) return { ok: false, failure: "aborted" };
        // 디코딩이 버퍼를 비우기 전에 크기를 잽니다.
        const bytes = data.byteLength;
        const context = audio();
        if (!context || !bytes) return { ok: false, failure: "provider" };
        const buffer = await context.decodeAudioData(data);
        if (entry.cancelled) return { ok: false, failure: "aborted" };
        return { ok: true, buffer, fetchMs: now() - startedAt, bytes };
      } catch {
        if (entry.cancelled) return { ok: false, failure: "aborted" };
        return { ok: false, failure: "provider" };
      }
    })();
    // 받기와 디코딩 전체를 한도에 묶습니다. 디코딩이 끝나지 않아도 결과는 정해집니다.
    let timer: ReturnType<typeof setTimeout> | undefined;
    const waitMs = timeoutMs + Math.max(0, text.length - LONG_TEXT_CHARS) * MS_PER_LONG_CHAR;
    const deadline = new Promise<Result>((resolve) => {
      timer = setTimeout(() => {
        controller.abort();
        resolve({ ok: false, failure: "provider" });
      }, waitMs);
    });
    entry.promise = Promise.race([work, deadline]).finally(() => clearTimeout(timer));
    void entry.promise.then((result) => {
      entry.settled = result;
      if (entry.cancelled) return;
      record(result, trial, startedEpoch);
      if (!result.ok && entries.get(text) === entry) entries.delete(text);
      evict();
    });
    entries.set(text, entry);
    evict();
    return entry;
  }

  function prepare(text: string, prepareOptions?: { keep?: boolean }) {
    if (!text || text.length > MAX_SERVER_CHARS || !available()) return;
    const existing = entries.get(text);
    if (existing) {
      if (prepareOptions?.keep) existing.keep = true;
      return;
    }
    // 회로 시험 중에는 미리 받기를 하지 않습니다.
    if (openUntil !== 0) return;
    start(text, prepareOptions?.keep ?? false);
  }

  function cancelAll() {
    for (const [text, entry] of entries) if (!entry.keep) drop(text, entry);
  }

  /** 묶은 글도 브라우저로는 문장마다 읽습니다. Chrome 은 긴 발화를 중간에 끊습니다. */
  function speakWithBrowser(text: string, callbacks: SpeakCallbacks, fallbackUsed: boolean) {
    const sentences = splitSentences(text);
    if (!sentences.length) sentences.push(text);
    let stopped = false;
    let stop: () => void = () => undefined;
    const read = (index: number) => {
      stop = fallback.speak(sentences[index], {
        started: () => {
          if (index === 0) callbacks.started?.({ path: "browser", fallback: fallbackUsed });
        },
        ended: () => {
          if (stopped) return;
          if (index + 1 < sentences.length) read(index + 1);
          else callbacks.ended();
        },
        failed: callbacks.failed,
      });
    };
    read(0);
    return () => {
      stopped = true;
      stop();
    };
  }

  function speak(text: string, callbacks: SpeakCallbacks, speakOptions?: SpeakOptions): () => void {
    const browserText = speakOptions?.browserText ?? text;
    const cached = entries.get(text);
    if (!cached && (text.length > MAX_SERVER_CHARS || !available())) {
      return speakWithBrowser(browserText, callbacks, false);
    }
    const entry = cached ?? start(text, false);
    let stopped = false;
    let done = false;
    let source: AudioSourceLike | null = null;
    let stopBrowser: (() => void) | null = null;
    const timers: ReturnType<typeof setTimeout>[] = [];
    let watch: ReturnType<typeof setInterval> | undefined;
    const clearTimers = () => {
      for (const timer of timers) clearTimeout(timer);
      clearInterval(watch);
    };

    const finish = (report: () => void) => {
      if (stopped || done) return;
      done = true;
      clearTimers();
      if (!entry.keep && entries.get(text) === entry) entries.delete(text);
      report();
    };
    const silence = () => {
      if (!source) return;
      source.onended = null;
      try {
        source.stop();
      } catch {
        /* 이미 끝남 */
      }
      source = null;
    };
    const toBrowser = () => {
      if (stopped || done || stopBrowser) return;
      clearTimers();
      silence();
      stopBrowser = speakWithBrowser(
        browserText,
        {
          started: callbacks.started,
          ended: () => finish(callbacks.ended),
          failed: (reason) => finish(() => callbacks.failed(reason)),
        },
        true,
      );
    };
    const play = (buffer: AudioBufferLike, fetchMs: number) => {
      const context = audio();
      if (stopped || done || !context) return toBrowser();
      if (context.state !== "running") return toBrowser();
      const node = context.createBufferSource();
      node.buffer = buffer;
      node.connect(destination(context));
      node.onended = () => {
        if (source !== node) return;
        source = null;
        finish(callbacks.ended);
      };
      source = node;
      const scheduledAt = context.currentTime;
      try {
        node.start();
      } catch {
        source = null;
        return toBrowser();
      }
      callbacks.started?.({ path: "server", fetchMs });
      const played = () => context.currentTime - scheduledAt;
      const nearEnd = () => played() >= buffer.duration - 0.1;
      // 재생 중 오디오 시계가 멈추면(탭 백그라운드·장치 문제) 문장 전체를 브라우저로 다시 읽습니다.
      let lastTime = context.currentTime;
      let stillMs = 0;
      watch = setInterval(() => {
        if (source !== node || nearEnd()) return;
        if (context.currentTime > lastTime) {
          lastTime = context.currentTime;
          stillMs = 0;
          return;
        }
        stillMs += PROGRESS_MS;
        if (stillMs >= STALL_MS) toBrowser();
      }, PROGRESS_MS);
      timers.push(
        setTimeout(
          () => {
            if (source !== node) return;
            // 끝 신호만 놓쳤으면 정상 종료, 덜 읽었으면 잘린 채 끝내지 않고 다시 읽습니다.
            if (nearEnd()) {
              silence();
              finish(callbacks.ended);
            } else {
              toBrowser();
            }
          },
          buffer.duration * 1000 + END_SLACK_MS,
        ),
      );
    };

    void entry.promise
      .then(async (result) => {
        if (stopped || done) return;
        if (!result.ok) return toBrowser();
        const context = audio();
        if (context && context.state !== "running") {
          // 사용자 동작 없이 읽게 된 경우 한 번 깨워 보고, 안 되면 브라우저로 읽습니다.
          await Promise.race([
            context.resume().catch(() => undefined),
            new Promise((resolve) => setTimeout(resolve, 300)),
          ]);
        }
        play(result.buffer, result.fetchMs);
      })
      .catch(() => toBrowser());

    return () => {
      if (done || stopped) return;
      stopped = true;
      clearTimers();
      silence();
      stopBrowser?.();
    };
  }

  return {
    get recognitionSupported() {
      return fallback.recognitionSupported;
    },
    get synthesisSupported() {
      return fallback.synthesisSupported || (enabled && audioSupported);
    },
    listen: (callbacks) => fallback.listen(callbacks),
    // 받아쓰기는 늘 브라우저 몫이라 일찍 확정(B4)도 그대로 넘깁니다.
    ...(fallback.finish ? { finish: () => fallback.finish?.() } : {}),
    speak,
    prepare,
    cancelAll,
    duck: setDuck,
    voiceLocality() {
      // 즉시 반응을 미리 받아 두므로 서버 경로는 기기 음성처럼 바로 읽힙니다.
      return available() ? "local" : (fallback.voiceLocality?.() ?? null);
    },
    reset() {
      cancelAll();
      fallback.reset?.();
    },
    release() {
      // 즉시 반응까지 버리고 오디오 장치를 닫습니다. 다음 unlock 에서 새로 엽니다.
      for (const [text, entry] of entries) drop(text, entry);
      const opened = context;
      context = undefined;
      output = null;
      ducked = false;
      if (opened) void opened.close?.().catch(() => undefined);
      fallback.release?.();
    },
    unlock() {
      const context = audio();
      if (context && context.state !== "running") void context.resume().catch(() => undefined);
    },
    async load(): Promise<SpeechStatus | null> {
      try {
        const response = await request(options.endpoint, {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        });
        if (!response.ok) return null;
        const status = (await response.json()) as SpeechStatus;
        enabled = status.enabled === true;
        return {
          enabled: enabled && !options.forceBrowser && audioSupported,
          dictionary: Array.isArray(status.dictionary) ? status.dictionary : [],
          transcription: status.transcription === true,
          correction: status.correction === true,
        };
      } catch {
        return null;
      }
    },
    usingServer: () => available(),
    group: (sentences) => (available() ? groupSentences(sentences) : [...sentences]),
    keepsNames: () => !options.koreanNames && available(),
  };
}
