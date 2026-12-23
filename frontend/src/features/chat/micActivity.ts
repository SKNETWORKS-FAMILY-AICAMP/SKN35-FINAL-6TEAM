/**
 * 끼어들기용 사람 소리 감지와 듣는 중 표시판의 소리 크기(meter).
 * 마이크 소리 크기만 브라우저 안에서 보고, 녹음하거나 어디에도 보내지 않습니다.
 * 판정(createEnergyGate)은 순수 함수라 합성 신호로 시험하고, 브라우저 연결(createMicActivityDetector)은 얇게 둡니다.
 * ActivityDetector 모양만 지키면 나중에 Silero VAD 로 바꿀 수 있습니다.
 */

export interface SpeakingContext {
  /** 지금 상담 직원 목소리가 나가는 중인지. */
  speaking: boolean;
  /** 지금 문장 소리가 시작된 시각(ms). 없으면 null. */
  utteranceStartedAt: number | null;
}

export interface ActivityDetector {
  supported: boolean;
  /**
   * 감지를 시작하고 멈추는 함수를 바로 돌려줍니다. 권한이 없으면 failed 를 부르고 상담은 계속됩니다.
   * listener 의 at 은 판정한 시각이고, voiceAt 은 실제로 목소리가 시작되거나 끝난 시각입니다.
   * 판정은 목소리보다 늦게 옵니다(시작은 약 0.3초, 끝은 약 0.4초). voiceAt 이 없으면 at 을 씁니다.
   */
  start(
    listener: (speaking: boolean, at: number, voiceAt?: number) => void,
    context: () => SpeakingContext,
    failed: (reason: string) => void,
    options?: DetectorOptions,
  ): () => void;
  /** 마지막으로 큰 소리가 난 프레임의 시각(ms). 감지 중이 아니거나 아직 없으면 null. 말 끝 판정 B4 가 씁니다. */
  lastLoudAt?(): number | null;
  /**
   * since 뒤에 끝난(또는 이어지는) 말소리 구간을 손님 목소리로 배웁니다. 보낸 음성 턴마다 부릅니다.
   * voiceFloor 로 켠 감지에서만 씁니다. 크기 값만 메모리에 두고 소리는 남기지 않습니다.
   */
  learnVoice?(since: number): void;
  /**
   * 주변 소리 재기(?voice-debug). 상담 마이크와 따로 마이크를 열어 정한 시간 동안 소리 크기만 보고,
   * 같은 판정기로 말소리로 잡힌 횟수를 셉니다. 소리는 남기지 않습니다.
   */
  measureAmbient?(durationMs: number): AmbientRun;
  /**
   * 듣는 중 표시판용 소리 크기. 끼어들기 감지와 따로 마이크를 열어 25ms 마다 크기(dBFS)만 넘기고,
   * 돌려준 함수로 닫습니다. 마이크를 열지 못하면 failed 를 부릅니다. 소리는 남기지 않습니다.
   * 휴대폰 브라우저에서는 없습니다.
   */
  meter?(onLevel: (at: number, db: number) => void, failed: () => void): () => void;
}

/**
 * 끼어들기 B(?barge=b). 상담원이 읽는 중에는 사람 소리가 STAGED_GATE.duckMs 이어지면 duck(true) 로 소리를 줄이고,
 * bargeMs 이어져야 끼어들기(listener 의 시작 신호)로 봅니다. 그 전에 소리가 그치면 duck(false) 가 옵니다.
 */
export interface DetectorOptions {
  staged?: boolean;
  duck?: (on: boolean, at: number, voiceAt: number) => void;
  /**
   * 손님 목소리 크기를 배워(learnVoice), 그보다 VOICE_MARGIN_DB 넘게 작은 소리는 말소리로 보지 않습니다.
   * 그런 소리가 말소리만큼 이어지면 ambient 로 알립니다(먼 주변 말소리, TV).
   */
  voiceFloor?: boolean;
  ambient?: (at: number) => void;
}

/** 주변 소리 재기 결과. 소리 크기(dBFS)와 판정 수만 담습니다. */
export interface AmbientStats {
  /** 잰 시간(초). */
  seconds: number;
  /** 판정기가 배운 평소 바닥값. */
  floorDb: number | null;
  /** 준비 시간 뒤 프레임 소리 크기의 가운데값과 90번째 값. */
  medianDb: number | null;
  p90Db: number | null;
  /** 이보다 큰 소리가 이어지면 말소리로 봅니다(바닥값과 여유, 최솟값으로 정함). */
  thresholdDb: number | null;
  /** 말하지 않았는데 말소리로 잡힌 횟수와 그 시간(ms). */
  starts: number;
  speechMs: number;
}

export interface AmbientRun {
  result: Promise<AmbientStats>;
  /** 재기를 멈추고 마이크를 닫습니다. result 는 실패로 끝납니다. */
  cancel(): void;
}

/** 실측 대본의 '가만히 30초'. */
export const AMBIENT_MS = 30_000;

export interface GateOptions {
  /** 마이크를 켠 뒤 바닥값만 배우는 시간. */
  warmupMs: number;
  /** 문장 소리가 시작된 직후 무시하는 시간. */
  utteranceGuardMs: number;
  /** 이 창 안에서 */
  windowMs: number;
  /** 이 비율 이상의 프레임이 문턱을 넘으면 말소리로 봅니다. */
  ratio: number;
  /** 평소 바닥값 위로 이만큼(dB). */
  idleMarginDb: number;
  /** 우리 목소리가 나갈 때의 바닥값 위로 이만큼(dB). 평소 기준과 둘 중 큰 쪽을 씁니다. */
  echoMarginDb: number;
  /** 말소리가 끝났다고 보는 조용한 시간. */
  releaseMs: number;
  /** 어떤 경우에도 이보다 작은 소리는 말로 보지 않습니다(dBFS). */
  minDb: number;
  /** 상담원이 읽는 중에 사람 소리가 이만큼 이어지면 소리를 줄입니다(duck). 0 이면 하지 않습니다. */
  duckMs: number;
  /** 상담원이 읽는 중에는 사람 소리가 이만큼 이어져야 끼어들기로 봅니다. 0 이면 windowMs 를 씁니다. */
  bargeMs: number;
  /** 배운 손님 목소리보다 이만큼(dB) 넘게 작은 소리는 말소리로 보지 않습니다. 0 이면 배우지 않습니다. */
  voiceMarginDb: number;
}

export const DEFAULT_GATE: GateOptions = {
  warmupMs: 500,
  utteranceGuardMs: 300,
  windowMs: 300,
  ratio: 0.8,
  idleMarginDb: 15,
  echoMarginDb: 10,
  releaseMs: 400,
  minDb: -55,
  duckMs: 0,
  bargeMs: 0,
  voiceMarginDb: 0,
};

/** 끼어들기 B: 150ms 에 소리를 줄이고 400ms 에 멈춥니다. 읽지 않을 때의 판정은 DEFAULT_GATE 와 같습니다. */
export const STAGED_GATE: GateOptions = { ...DEFAULT_GATE, duckMs: 150, bargeMs: 400 };
/** 소리를 줄인 뒤 사람 소리가 이만큼 없으면 되돌립니다. */
export const UNDUCK_MS = 300;
/** 끼어들기 B 가 재는 사람 소리 구간은 조용한 틈이 이보다 길면 끊긴 것으로 봅니다(음절 사이 틈은 이어짐). */
export const RUN_GAP_MS = 120;
/** 손님 목소리(최근 말의 가운데 크기)보다 이만큼 넘게 작은 소리는 말소리로 보지 않습니다(먼 주변 말소리, TV). */
export const VOICE_MARGIN_DB = 20;
/** 손님 목소리 크기는 이만큼의 말을 배운 뒤부터 씁니다. */
export const VOICE_MIN_SAMPLES = 2;
/** 최근 이만큼의 말로 손님 목소리 크기를 잡습니다. */
const VOICE_SAMPLES = 5;
/** 한 번 크게 말한 것이 기준을 끌어올리지 않게, 배운 말 가운데 가장 작은 것보다 이만큼은 낮게 둡니다. */
const VOICE_LOWEST_MARGIN_DB = 10;

export interface GateFrame {
  at: number;
  db: number;
  speaking: boolean;
  utteranceStartedAt: number | null;
}

/**
 * duck·unduck 은 STAGED_GATE 처럼 duckMs 가 있을 때 상담원이 읽는 중에만 나옵니다.
 * ambient 는 voiceMarginDb 가 있고 손님 목소리를 배운 뒤, 평소 문턱은 넘지만 손님 목소리보다 한참 작은 소리가
 * 말소리만큼 이어질 때 구간마다 한 번 나옵니다(상담원이 읽지 않을 때만).
 */
export type GateEvent = "start" | "end" | "duck" | "unduck" | "ambient" | null;

function median(values: readonly number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** 바닥값을 천천히 따라가는 비율. 말소리일 때는 배우지 않습니다. */
const FLOOR_ALPHA = 0.05;
const FAST_ALPHA = 0.3;
const INITIAL_FLOOR_DB = -70;
/** 문장이 시작되기 직전 이만큼의 시간에 */
const CARRY_WINDOW_MS = 150;
/**
 * '말하는 중' 문턱(우리 목소리가 되돌아온 크기보다 큰 소리)을 넘은 프레임이 이 비율 이상이면
 * 사람이 이미 말하는 중으로 봅니다. 평소 문턱으로 세면 앞 문장 소리의 꼬리까지 사람 말로 셉니다.
 */
const CARRY_SHARE = 0.5;

export function rmsToDb(samples: ArrayLike<number>): number {
  let sum = 0;
  for (let index = 0; index < samples.length; index++) sum += samples[index] * samples[index];
  const rms = Math.sqrt(sum / Math.max(1, samples.length));
  return 20 * Math.log10(rms + 1e-9);
}

export function createEnergyGate(options: GateOptions = DEFAULT_GATE) {
  let startedAt: number | null = null;
  let idleFloor = INITIAL_FLOOR_DB;
  let echoFloor = INITIAL_FLOOR_DB;
  let active = false;
  let lastLoudAt = 0;
  /** 마지막 사건의 실제 목소리 시각. 시작이면 창 안의 첫 큰 소리, 끝이면 마지막 큰 소리입니다. */
  let edgeAt: number | null = null;
  /** 보호 시간을 둘지 정한 문장(시작 시각). 문장마다 한 번만 정합니다. */
  let decidedUtterance: number | null = null;
  /** 이 문장은 보호 시간을 두지 않습니다. */
  let carryOver = false;
  /** 상담원이 읽는 중에 사람 소리로 보여 소리를 줄인 상태(STAGED_GATE). */
  let ducked = false;
  /** 끼어들기 B: 지금 이어지는 큰 소리 구간의 첫 프레임 시각. RUN_GAP_MS 넘게 조용하면 끊습니다. */
  let runStart: number | null = null;
  /** loud 는 손님 목소리 기준까지 넘은 프레임, base 는 평소 문턱만 넘은 프레임입니다(목소리를 배우기 전에는 같음). */
  const window: { at: number; db: number; loud: boolean; base: boolean }[] = [];
  /** 최근 손님 말의 가운데 크기(dB). */
  const voiceSamples: number[] = [];
  /** 지금 말소리 구간의 큰 프레임 크기와, 그 사이 상담원이 읽은 적이 있는지(그런 구간은 메아리가 섞여 배우지 않음). */
  let segment: { dbs: number[]; speaking: boolean; learned: boolean } | null = null;
  /** 마지막으로 끝난 말소리 구간. */
  let lastSegment: { endAt: number; db: number; speaking: boolean; learned: boolean } | null = null;
  /** 평소 문턱만 넘은 소리가 말소리만큼 이어져 ambient 를 알린 구간이 아직 이어지는지. */
  let ambientOpen = false;
  let lastBaseLoudAt = 0;

  /** 기본 판정: 최근 windowMs 창이 차 있고 큰 프레임이 비율 이상이면 창 안 첫 큰 소리 시각, 아니면 null. */
  function held(at: number, key: "loud" | "base" = "loud"): number | null {
    const recent = window.filter((item) => at - item.at <= options.windowMs);
    if (!recent.length || at - recent[0].at < options.windowMs * 0.9) return null;
    const loud = recent.filter((item) => item[key]);
    return loud.length && loud.length / recent.length >= options.ratio ? loud[0].at : null;
  }

  /** 손님 목소리 기준(dB). 배우지 않았거나 덜 배웠으면 null. */
  function voiceFloor(): number | null {
    if (options.voiceMarginDb <= 0 || voiceSamples.length < VOICE_MIN_SAMPLES) return null;
    return Math.min(
      median(voiceSamples) - options.voiceMarginDb,
      Math.min(...voiceSamples) - VOICE_LOWEST_MARGIN_DB,
    );
  }

  /**
   * 지금 큰 소리 구간이 첫 큰 소리부터 마지막 큰 소리까지 length 넘게 이어졌고 그 사이 큰 프레임이 비율 이상이면
   * 첫 큰 소리 시각, 아니면 null. 끝에 붙은 조용한 프레임은 이어진 시간으로 세지 않습니다.
   */
  function lasted(length: number): number | null {
    if (runStart === null || lastLoudAt - runStart < length) return null;
    const start = runStart;
    const since = window.filter((item) => item.at >= start && item.at <= lastLoudAt);
    const loud = since.filter((item) => item.loud).length;
    return since.length && loud / since.length >= options.ratio ? start : null;
  }

  function recentLoudShare(at: number): number {
    const recent = window.filter((item) => at - item.at <= CARRY_WINDOW_MS);
    if (recent.length < 2) return 0;
    const bar = threshold(true);
    return recent.filter((item) => item.db > bar).length / recent.length;
  }

  function threshold(speaking: boolean): number {
    const idle = idleFloor + options.idleMarginDb;
    const value = speaking ? Math.max(idle, echoFloor + options.echoMarginDb) : idle;
    return Math.max(value, options.minDb);
  }

  return {
    update(frame: GateFrame): GateEvent {
      startedAt ??= frame.at;
      const warming = frame.at - startedAt < options.warmupMs;
      if (
        frame.speaking &&
        frame.utteranceStartedAt !== null &&
        frame.utteranceStartedAt !== decidedUtterance
      ) {
        decidedUtterance = frame.utteranceStartedAt;
        // 문장이 시작될 때 이미 큰 소리가 이어지고 있었으면 우리 목소리가 되돌아온 것이 아니라 사람 말로 봅니다.
        // 그 소리를 보호 시간에 메아리 기준으로 배우면, 남은 읽기 내내 끼어들기를 놓칩니다.
        carryOver = recentLoudShare(frame.at) >= CARRY_SHARE;
      }
      const guarded =
        !carryOver &&
        frame.speaking &&
        frame.utteranceStartedAt !== null &&
        frame.at - frame.utteranceStartedAt < options.utteranceGuardMs;
      const base = !warming && !guarded && frame.db > threshold(frame.speaking);
      const floor = voiceFloor();
      const loud = base && (floor === null || frame.db > floor);

      if (!active) {
        // 바닥값은 말소리가 아닐 때만 배웁니다. 준비 시간과 문장 시작 직후에는 빨리 배웁니다.
        // 문장 시작 직후에 들리는 소리는 거의 우리 목소리가 되돌아온 것이라 그 크기를 기준으로 삼습니다.
        // 손님 목소리보다 작아 말로 보지 않은 소리(base)도 바닥값으로는 배우지 않습니다.
        if (frame.speaking) {
          if (guarded || !base)
            echoFloor += (guarded ? FAST_ALPHA : FLOOR_ALPHA) * (frame.db - echoFloor);
        } else if (!base) {
          idleFloor += (warming ? FAST_ALPHA : FLOOR_ALPHA) * (frame.db - idleFloor);
        }
      }
      if (warming || guarded) {
        window.length = 0;
        runStart = null;
        // 새 문장 첫머리(보호 시간)에는 줄인 소리를 되돌립니다. 그 문장 소리로 다시 판정합니다.
        if (ducked) {
          ducked = false;
          return "unduck";
        }
        return null;
      }

      window.push({ at: frame.at, db: frame.db, loud, base });
      const keep = Math.max(options.windowMs, options.bargeMs);
      while (window.length && frame.at - window[0].at > keep) window.shift();
      if (loud) {
        runStart ??= frame.at;
        lastLoudAt = frame.at;
      } else if (runStart !== null && frame.at - lastLoudAt > RUN_GAP_MS) runStart = null;
      if (base) lastBaseLoudAt = frame.at;
      if (ambientOpen && frame.at - lastBaseLoudAt >= options.releaseMs) ambientOpen = false;
      if (active && segment) {
        if (loud) segment.dbs.push(frame.db);
        if (frame.speaking) segment.speaking = true;
      }

      if (!active) {
        // 상담원이 읽는 중에는 끼어들기 B 기준(사람 소리가 bargeMs 이어짐)을 씁니다. 읽지 않을 때는 그대로입니다.
        const staged = frame.speaking && options.bargeMs > 0;
        const run = staged ? lasted(options.bargeMs) : held(frame.at);
        if (run !== null) {
          active = true;
          ducked = false;
          edgeAt = run;
          segment = {
            dbs: window.filter((item) => item.loud && item.at >= run).map((item) => item.db),
            speaking: frame.speaking,
            learned: false,
          };
          return "start";
        }
        if (staged && options.duckMs > 0 && !ducked) {
          const onset = lasted(options.duckMs);
          if (onset !== null) {
            ducked = true;
            edgeAt = onset;
            return "duck";
          }
        }
        if (ducked && (!frame.speaking || frame.at - lastLoudAt >= UNDUCK_MS)) {
          ducked = false;
          return "unduck";
        }
        // 손님 목소리보다 한참 작은 소리가 말소리만큼 이어집니다(먼 주변 말소리). 구간마다 한 번 알립니다.
        if (floor !== null && !frame.speaking && !ambientOpen && held(frame.at, "base") !== null) {
          ambientOpen = true;
          return "ambient";
        }
        return null;
      }
      if (frame.at - lastLoudAt >= options.releaseMs) {
        active = false;
        window.length = 0;
        runStart = null;
        edgeAt = lastLoudAt;
        if (segment?.dbs.length)
          lastSegment = {
            endAt: lastLoudAt,
            db: median(segment.dbs),
            speaking: segment.speaking,
            learned: segment.learned,
          };
        segment = null;
        return "end";
      }
      return null;
    },
    /**
     * since 뒤에 끝난(또는 아직 이어지는) 말소리 구간을 손님 목소리로 배웁니다. 상담원이 읽는 중에 들린 구간은
     * 메아리가 섞여 배우지 않고, 한 구간은 한 번만 배웁니다.
     */
    learnVoice(since: number) {
      if (options.voiceMarginDb <= 0) return;
      let db: number | null = null;
      if (active && segment && !segment.speaking && !segment.learned && segment.dbs.length) {
        segment.learned = true;
        db = median(segment.dbs);
      } else if (
        !active &&
        lastSegment &&
        !lastSegment.speaking &&
        !lastSegment.learned &&
        lastSegment.endAt >= since
      ) {
        lastSegment.learned = true;
        db = lastSegment.db;
      }
      if (db === null) return;
      voiceSamples.push(db);
      if (voiceSamples.length > VOICE_SAMPLES) voiceSamples.shift();
    },
    /** 손님 목소리 기준(dB). 배우기 전이면 null. */
    get voiceFloor() {
      return voiceFloor();
    },
    get floors() {
      return { idleFloor, echoFloor };
    },
    /** 상담원이 말하지 않을 때 말소리로 보는 문턱(dBFS). */
    get idleThreshold() {
      return threshold(false);
    },
    get edgeAt() {
      return edgeAt;
    },
    get lastLoudAt(): number | null {
      return lastLoudAt > 0 ? lastLoudAt : null;
    },
  };
}

const FRAME_INTERVAL_MS = 25;

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}

/**
 * 주변 소리 재기의 순수 판정. 끼어들기와 B4 가 쓰는 판정기(createEnergyGate)에 상담원이 말하지 않는 프레임으로 넣습니다.
 * 소리 크기 분포는 준비 시간(바닥값만 배우는 때) 뒤의 프레임으로 셉니다.
 */
export function summarizeAmbient(
  frames: readonly { at: number; db: number }[],
  options: GateOptions = DEFAULT_GATE,
): AmbientStats {
  const gate = createEnergyGate(options);
  let starts = 0;
  let speechMs = 0;
  let since: number | null = null;
  for (const { at, db } of frames) {
    const event = gate.update({ at, db, speaking: false, utteranceStartedAt: null });
    if (event === "start") {
      starts++;
      since = gate.edgeAt ?? at;
    } else if (event === "end" && since !== null) {
      speechMs += (gate.edgeAt ?? at) - since;
      since = null;
    }
  }
  const first = frames.at(0)?.at;
  const last = frames.at(-1)?.at;
  if (since !== null && last !== undefined) speechMs += last - since;
  const levels =
    first === undefined
      ? []
      : frames
          .filter(({ at }) => at - first >= options.warmupMs)
          .map(({ db }) => db)
          .sort((a, b) => a - b);
  const pick = (share: number) =>
    levels.length
      ? round1(levels[Math.min(levels.length - 1, Math.floor(share * levels.length))])
      : null;
  const measured = levels.length > 0;
  return {
    seconds: first !== undefined && last !== undefined ? round1((last - first) / 1000) : 0,
    floorDb: measured ? round1(gate.floors.idleFloor) : null,
    medianDb: pick(0.5),
    p90Db: pick(0.9),
    thresholdDb: measured ? round1(gate.idleThreshold) : null,
    starts,
    speechMs: Math.round(speechMs),
  };
}

interface MicSupport {
  media: MediaDevices;
  AudioContextClass: typeof AudioContext;
}

function micSupport(): MicSupport | null {
  const media = typeof navigator === "undefined" ? undefined : navigator.mediaDevices;
  const AudioContextClass =
    typeof window === "undefined"
      ? undefined
      : (window.AudioContext ??
        (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext);
  return media?.getUserMedia && AudioContextClass ? { media, AudioContextClass } : null;
}

/**
 * 소리 크기를 재는 대역(Hz). 사람 말소리가 많은 대역만 재서, 벽 너머 세탁기, 에어컨, 차 소리 같은 낮은 웅웅
 * 소리는 말소리로 세지 않습니다. 아래쪽은 두 번 걸러(24dB/옥타브) 100Hz 소리를 약 38dB 줄입니다.
 */
export const SPEECH_BAND_HZ = { low: 300, high: 4000 } as const;

/** input 뒤에 말소리 대역만 남기는 거르개를 잇고 마지막 거르개를 돌려줍니다. */
function speechBand(audio: AudioContext, input: AudioNode): AudioNode {
  let node = input;
  for (const type of ["highpass", "highpass", "lowpass"] as const) {
    const filter = audio.createBiquadFilter();
    filter.type = type;
    filter.frequency.value = type === "lowpass" ? SPEECH_BAND_HZ.high : SPEECH_BAND_HZ.low;
    filter.Q.value = Math.SQRT1_2;
    node.connect(filter);
    node = filter;
  }
  return node;
}

/**
 * 마이크를 열어 FRAME_INTERVAL_MS 마다 소리 크기(dBFS)를 넘깁니다. 돌려준 함수로 닫습니다.
 * 크기는 말소리 대역(SPEECH_BAND_HZ)만 잽니다.
 * 숨은 탭에서도 돌도록 rAF 대신 setInterval 로 잽니다. 소리는 크기만 보고 남기지 않습니다.
 */
function openMicLevels(
  support: MicSupport,
  onFrame: (at: number, db: number) => void,
  failed: () => void,
): () => void {
  let cancelled = false;
  let stream: MediaStream | null = null;
  let audio: AudioContext | null = null;
  let timer: ReturnType<typeof setInterval> | null = null;
  support.media
    .getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false },
    })
    .then((opened) => {
      if (cancelled) {
        // 정리한 뒤에 열린 스트림은 바로 닫아 마이크 표시등이 남지 않게 합니다.
        opened.getTracks().forEach((track) => track.stop());
        return;
      }
      stream = opened;
      audio = new support.AudioContextClass();
      void audio.resume().catch(() => {});
      const analyser = audio.createAnalyser();
      analyser.fftSize = 1024;
      speechBand(audio, audio.createMediaStreamSource(opened)).connect(analyser);
      const samples = new Float32Array(analyser.fftSize);
      timer = setInterval(() => {
        if (cancelled) return;
        analyser.getFloatTimeDomainData(samples);
        onFrame(Date.now(), rmsToDb(samples));
      }, FRAME_INTERVAL_MS);
    })
    .catch(() => {
      if (!cancelled) failed();
    });
  return () => {
    cancelled = true;
    if (timer) clearInterval(timer);
    stream?.getTracks().forEach((track) => track.stop());
    void audio?.close().catch(() => {});
    stream = null;
    audio = null;
  };
}

/** 재기를 멈췄을 때 result 가 끝나는 오류 문구. 화면은 이 경우 오류를 띄우지 않습니다. */
export const AMBIENT_CANCELLED = "cancelled";

/** 정한 시간 동안 소리 크기만 모아 summarizeAmbient 로 판정합니다. 시간은 첫 프레임부터 잽니다(권한 묻는 시간 제외). */
function measureAmbientWith(support: MicSupport, durationMs: number): AmbientRun {
  const frames: { at: number; db: number }[] = [];
  let settle: { resolve: (stats: AmbientStats) => void; reject: (error: Error) => void } | null =
    null;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let close: () => void = () => {};
  const result = new Promise<AmbientStats>((resolve, reject) => {
    settle = { resolve, reject };
  });
  const finish = (error?: Error) => {
    const done = settle;
    if (!done) return;
    settle = null;
    clearTimeout(timeout);
    close();
    if (error) done.reject(error);
    else done.resolve(summarizeAmbient(frames));
  };
  close = openMicLevels(
    support,
    (at, db) => {
      if (!frames.length) timeout = setTimeout(() => finish(), durationMs);
      frames.push({ at, db });
    },
    () => finish(new Error("마이크를 열지 못했습니다.")),
  );
  return { result, cancel: () => finish(new Error(AMBIENT_CANCELLED)) };
}

export function createMicActivityDetector(): ActivityDetector {
  const support = micSupport();
  /** 지금 도는 판정기. 감지를 다시 켜면 새것으로 바뀝니다. */
  let running: ReturnType<typeof createEnergyGate> | null = null;
  return {
    supported: support !== null,
    lastLoudAt: () => running?.lastLoudAt ?? null,
    learnVoice: (since) => running?.learnVoice(since),
    start(listener, context, failed, options) {
      if (!support) {
        failed("이 브라우저에서는 끼어들기를 쓸 수 없습니다.");
        return () => {};
      }
      const gate = createEnergyGate({
        ...(options?.staged ? STAGED_GATE : DEFAULT_GATE),
        voiceMarginDb: options?.voiceFloor ? VOICE_MARGIN_DB : 0,
      });
      running = gate;
      const close = openMicLevels(
        support,
        (now, db) => {
          const { speaking, utteranceStartedAt } = context();
          const event = gate.update({ at: now, db, speaking, utteranceStartedAt });
          if (event === "duck") options?.duck?.(true, now, gate.edgeAt ?? now);
          else if (event === "unduck") options?.duck?.(false, now, now);
          else if (event === "ambient") options?.ambient?.(now);
          else if (event) listener(event === "start", now, gate.edgeAt ?? now);
        },
        () => failed("마이크를 열지 못해 끼어들기를 껐습니다. 그만 읽기 버튼으로 멈출 수 있어요."),
      );
      return () => {
        if (running === gate) running = null;
        close();
      };
    },
    ...(support
      ? {
          measureAmbient: (ms: number) => measureAmbientWith(support, ms),
          // 휴대폰에서 받아쓰기와 따로 마이크를 여는 조합은 아직 확인하지 못해, 그곳에서는 소리 크기를 재지 않습니다.
          ...(mobileBrowser()
            ? {}
            : {
                meter: (onLevel: (at: number, db: number) => void, failed: () => void) =>
                  openMicLevels(support, onLevel, failed),
              }),
        }
      : {}),
  };
}

interface BrowserIdentity {
  userAgent: string;
  maxTouchPoints?: number;
  userAgentData?: { mobile?: boolean };
}

/** 휴대폰이나 태블릿 브라우저인지. iPadOS 는 Mac 으로 자기를 알려서 터치 지점 수로 가립니다. */
export function mobileBrowser(
  identity: BrowserIdentity | undefined = typeof navigator === "undefined" ? undefined : navigator,
): boolean {
  if (!identity) return false;
  if (identity.userAgentData?.mobile) return true;
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(identity.userAgent)) return true;
  return /Macintosh/.test(identity.userAgent) && (identity.maxTouchPoints ?? 0) > 1;
}
