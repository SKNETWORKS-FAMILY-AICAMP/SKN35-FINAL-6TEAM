/**
 * 음성 턴의 시각 기록. 숫자만 남기고 받아쓴 글·답 글·소리는 남기지 않습니다.
 * 모든 지연 개선(말 끝 판정, 즉시 반응, 서버 스트리밍, 학습 모델)을 같은 자로 재려고 둡니다.
 */
import type { SpeakInfo } from "./browserSpeech";
import type { EndpointRule } from "./endpointPolicy";
import type { AmbientStats } from "./micActivity";

export type TurnMark =
  | "speechStart"
  | "speechEnd"
  | "endpoint"
  | "requestSent"
  | "firstReply"
  | "firstAudio"
  | "firstContentAudio"
  /** 서버 받아쓰기(누르고 말하기)가 글을 돌려준 시각. */
  | "transcribed"
  /** 받아쓴 글 교정을 보낸 시각과 받은 시각. */
  | "correctionStart"
  | "corrected"
  /** 답의 마지막 문장을 다 읽은 시각. */
  | "readingDone"
  /** 상품 이름을 보내기 전에 고객에게 묻기 시작한 시각. 이 턴은 상담 서버로 보내지 않습니다. */
  | "confirmAsked"
  /** 측정 화면에서 마이크 소리 크기로 잡은 실제 목소리 끝. 판정 전의 마지막 목소리입니다(voiceTrace). */
  | "voiceEnd"
  /** 판정 뒤 2초 안에 목소리가 다시 난 시각. 판정 때 목소리가 이어지고 있었으면 판정 시각입니다. */
  | "voiceAfterEndpoint"
  /** 말 끝 판정 B4 가 받아쓰기를 일찍 멈춘 시각(?eot=b). */
  | "flush"
  /** 이 턴의 답을 읽는 중에 끼어든 사람 목소리가 시작된 시각(감지기). */
  | "bargeVoice"
  /** 끼어들어 읽기를 멈춘 시각. */
  | "bargeStop"
  /** 끼어들기 B(?barge=b)가 사람 소리로 보고 읽는 소리를 처음 줄인 시각. */
  | "duck";

/** 받아쓴 글 확인 결과. 글은 남기지 않고 상태와 시간만 남깁니다. */
export interface CheckInfo {
  confirm: boolean;
  llm: string;
  catalog: string;
  serverMs: number | null;
  failed: boolean;
  mentions: { status: string; kind: string | null }[];
}

export interface TurnRecord {
  turnId: number;
  /** push 는 누르고 말하기(서버 받아쓰기). */
  source: "voice" | "text" | "push";
  endpointRule: EndpointRule | null;
  endpointDelayMs: number | null;
  marks: Partial<Record<TurnMark, number>>;
  ack: boolean;
  bargeIn: boolean;
  /** 답을 말하기용으로 줄여 읽고 나머지를 화면에 남겼는지. */
  shortened: boolean;
  /** 답이 늦어 진행 안내를 했는지(10초). */
  progress: boolean;
  /** 답이 너무 늦어 소리 없이 화면에만 둔 턴(90초). */
  late: boolean;
  /** 앞 답을 기다리는 동안 들은 말을 줄 세웠다가 보낸 턴. 말 시각과 말 끝 시각을 남기지 않습니다. */
  queued: boolean;
  /** 앞 문장이 끝나고 다음 문장 소리가 나기까지(ms). */
  sentenceGapsMs: number[];
  /** 읽은 경로별 문장 수와 서버 음성 받기 시간(ms). fallback 은 서버가 실패해 브라우저로 넘긴 수. */
  reading: { server: number; browser: number; fallback: number; fetchMs: number[] };
  /** 받아쓴 글 확인(상품 이름). 음성 턴에서 확인을 거친 경우만 있습니다. */
  check?: CheckInfo;
  /**
   * 말 끝 판정 B4 가 받아쓰기를 일찍 멈춰 보낸 턴(?eot=b). trigger 는 voice(목소리 끝) 또는 stall(소리는 이어지는데 글이 멈춤),
   * interim 은 브라우저가 확정하지 않아 잠정 글을 그대로 보낸 경우입니다. 아니면 null.
   */
  flush: { trigger: "voice" | "stall"; interim: boolean } | null;
  /**
   * 이 턴의 답을 읽다가 끼어들기로 멈춘 사정. trigger 는 voice(사람 소리가 이어짐) 또는 text(소리를 줄인 뒤 읽는 글과 다른 말이 들림),
   * ducked 는 멈추기 전에 소리를 줄였는지, carried 는 멈출 때 이미 받아써 다음 말로 넘긴 글자 수(끼어들기 B)입니다. 글은 남기지 않습니다.
   */
  barge: { trigger: "voice" | "text"; ducked: boolean; carried: number } | null;
}

export interface IntervalSummary {
  key: IntervalKey;
  label: string;
  n: number;
  p50: number | null;
  p90: number | null;
}

export type IntervalKey =
  | "voiceToEndpoint"
  | "voiceToSpeechEnd"
  | "voiceToRequest"
  | "endpointWait"
  | "stt"
  | "correction"
  | "firstAudio"
  | "firstContent"
  | "server"
  | "reading"
  | "gap"
  | "speechFetch"
  | "bargeStop";

/** signed 구간은 음수도 셉니다. 목소리가 끝나기 전에 판정했으면 음수로 남아야 해서입니다. */
const INTERVALS: {
  key: IntervalKey;
  label: string;
  from?: TurnMark;
  to?: TurnMark;
  signed?: boolean;
}[] = [
  {
    key: "voiceToEndpoint",
    label: "실제 말 끝 대기",
    from: "voiceEnd",
    to: "endpoint",
    signed: true,
  },
  {
    key: "voiceToSpeechEnd",
    label: "받아쓰기 끝 신호 지연",
    from: "voiceEnd",
    to: "speechEnd",
    signed: true,
  },
  {
    key: "voiceToRequest",
    label: "실제 말 끝부터 요청",
    from: "voiceEnd",
    to: "requestSent",
    signed: true,
  },
  { key: "endpointWait", label: "말 끝 대기", from: "speechEnd", to: "endpoint" },
  { key: "stt", label: "서버 받아쓰기", from: "speechEnd", to: "transcribed" },
  { key: "correction", label: "받아쓰기 교정", from: "correctionStart", to: "corrected" },
  { key: "firstAudio", label: "첫 소리", from: "endpoint", to: "firstAudio" },
  { key: "firstContent", label: "내용 첫 소리", from: "endpoint", to: "firstContentAudio" },
  { key: "server", label: "서버 응답", from: "requestSent", to: "firstReply" },
  { key: "reading", label: "답 읽는 시간", from: "firstContentAudio", to: "readingDone" },
  { key: "gap", label: "문장 사이 공백" },
  { key: "speechFetch", label: "서버 음성 받기" },
  { key: "bargeStop", label: "끼어든 목소리부터 읽기 멈춤", from: "bargeVoice", to: "bargeStop" },
];

export const TURN_LIMIT = 50;
/** 주변 소리 재기 결과는 최근 이만큼만 둡니다. */
export const AMBIENT_LIMIT = 5;

/** 가장 가까운 순위 방식 백분위. 값이 없으면 null. */
export function percentile(values: readonly number[], p: number): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const rank = Math.max(1, Math.ceil((p / 100) * sorted.length));
  return sorted[rank - 1];
}

export function intervalValues(records: readonly TurnRecord[], key: IntervalKey): number[] {
  if (key === "gap") return records.flatMap((record) => record.sentenceGapsMs);
  if (key === "speechFetch") return records.flatMap((record) => record.reading.fetchMs);
  const spec = INTERVALS.find((item) => item.key === key);
  if (!spec?.from || !spec.to) return [];
  const values: number[] = [];
  for (const record of records) {
    const from = record.marks[spec.from];
    const to = record.marks[spec.to];
    if (from !== undefined && to !== undefined && (spec.signed || to >= from))
      values.push(Math.round(to - from));
  }
  return values;
}

/** 실제 목소리 끝보다 판정이 이만큼 넘게 늦으면 '판정 늦음'으로 셉니다. */
export const SLOW_ENDPOINT_MS = 2000;

export interface VoiceChecks {
  /** 실제 목소리 끝을 잰 턴. */
  measured: number;
  /** 판정 뒤 2초 안에 목소리가 다시 난 턴(말을 끊었을 수 있음). */
  cutoffSuspected: number;
  /** 그 가운데 상담원 소리가 이미 나기 시작한 뒤였던 턴. 스피커 소리가 섞였을 수 있습니다. */
  cutoffDuringAudio: number;
  /** 실제 목소리 끝에서 판정까지 2초가 넘은 턴. */
  slowEndpoint: number;
  /** 말 끝 판정 B4 가 받아쓰기를 일찍 멈춰 보낸 턴과, 그 가운데 주변 소리 상한으로 멈춘 턴, 잠정 글을 보낸 턴. */
  flushed: number;
  flushStall: number;
  flushInterim: number;
}

export function voiceChecks(records: readonly TurnRecord[]): VoiceChecks {
  const checks: VoiceChecks = {
    measured: 0,
    cutoffSuspected: 0,
    cutoffDuringAudio: 0,
    slowEndpoint: 0,
    flushed: 0,
    flushStall: 0,
    flushInterim: 0,
  };
  for (const { marks, flush } of records) {
    if (flush) {
      checks.flushed++;
      if (flush.trigger === "stall") checks.flushStall++;
      if (flush.interim) checks.flushInterim++;
    }
    if (marks.voiceEnd !== undefined) {
      checks.measured++;
      if (marks.endpoint !== undefined && marks.endpoint - marks.voiceEnd > SLOW_ENDPOINT_MS)
        checks.slowEndpoint++;
    }
    const resumed = marks.voiceAfterEndpoint;
    if (resumed === undefined) continue;
    checks.cutoffSuspected++;
    if (marks.firstAudio !== undefined && resumed >= marks.firstAudio) checks.cutoffDuringAudio++;
  }
  return checks;
}

export function summarize(records: readonly TurnRecord[]): IntervalSummary[] {
  return INTERVALS.map(({ key, label }) => {
    const values = intervalValues(records, key);
    return {
      key,
      label,
      n: values.length,
      p50: percentile(values, 50),
      p90: percentile(values, 90),
    };
  });
}

export class TurnTimer {
  private records: TurnRecord[] = [];
  private ambientRuns: readonly AmbientStats[] = [];
  /** 손님 목소리보다 한참 작은 말소리(먼 주변 말소리)가 들린 횟수(B4). 턴 기록을 비우면 같이 비웁니다. */
  private ambientTalkCount = 0;
  private listeners = new Set<() => void>();
  private version = 0;
  private snapshotCache: { version: number; records: readonly TurnRecord[] } = {
    version: 0,
    records: [],
  };

  constructor(private readonly limit = TURN_LIMIT) {}

  /** 같은 턴을 두 번 시작하면 첫 기록을 지킵니다(StrictMode 로 효과가 두 번 돌 때). */
  begin(
    turnId: number,
    source: TurnRecord["source"],
    marks: Partial<Record<TurnMark, number>> = {},
    endpoint: {
      rule: EndpointRule;
      delayMs: number;
      flush?: { trigger: "voice" | "stall"; interim: boolean };
    } | null = null,
  ): void {
    if (this.find(turnId)) return;
    this.records.push({
      turnId,
      source,
      endpointRule: endpoint?.rule ?? null,
      endpointDelayMs: endpoint?.delayMs ?? null,
      marks: { ...marks },
      ack: false,
      bargeIn: false,
      shortened: false,
      progress: false,
      late: false,
      queued: false,
      sentenceGapsMs: [],
      reading: { server: 0, browser: 0, fallback: 0, fetchMs: [] },
      flush: endpoint?.flush
        ? { trigger: endpoint.flush.trigger, interim: endpoint.flush.interim }
        : null,
      barge: null,
    });
    if (this.records.length > this.limit) this.records.splice(0, this.records.length - this.limit);
    this.changed();
  }

  /** 시각은 처음 것만 남깁니다. */
  mark(turnId: number, mark: TurnMark, at: number): void {
    const record = this.find(turnId);
    if (!record || record.marks[mark] !== undefined) return;
    record.marks[mark] = at;
    this.changed();
  }

  flag(
    turnId: number,
    flag: "ack" | "bargeIn" | "shortened" | "progress" | "late" | "queued",
  ): void {
    const record = this.find(turnId);
    if (!record || record[flag]) return;
    record[flag] = true;
    this.changed();
  }

  /** 끼어들기로 읽기를 멈춘 사정. 한 턴에 처음 것만 남깁니다. */
  barge(turnId: number, info: NonNullable<TurnRecord["barge"]>): void {
    const record = this.find(turnId);
    if (!record || record.barge) return;
    record.barge = { ...info };
    this.changed();
  }

  gap(turnId: number, ms: number): void {
    const record = this.find(turnId);
    if (!record || !(ms >= 0)) return;
    record.sentenceGapsMs.push(Math.round(ms));
    this.changed();
  }

  /** 받아쓴 글 확인 결과(글 없이). */
  check(
    turnId: number,
    outcome: Omit<CheckInfo, "mentions"> & {
      mentions: readonly { status: string; kind: string | null }[];
    },
  ): void {
    const record = this.find(turnId);
    if (!record) return;
    record.check = {
      confirm: outcome.confirm,
      llm: outcome.llm,
      catalog: outcome.catalog,
      serverMs: outcome.serverMs,
      failed: outcome.failed,
      mentions: outcome.mentions.map(({ status, kind }) => ({ status, kind })),
    };
    this.changed();
  }

  /** 문장 하나를 어느 경로로 읽기 시작했는지. */
  read(turnId: number, info: SpeakInfo | undefined): void {
    const record = this.find(turnId);
    if (!record) return;
    const reading = record.reading;
    if (info?.path === "server") {
      reading.server += 1;
      if (info.fetchMs !== undefined && info.fetchMs >= 0)
        reading.fetchMs.push(Math.round(info.fetchMs));
    } else {
      reading.browser += 1;
      if (info?.fallback) reading.fallback += 1;
    }
    this.changed();
  }

  clear(): void {
    this.records = [];
    this.ambientTalkCount = 0;
    this.changed();
  }

  /** 먼 주변 말소리가 한 번 들렸습니다(B4). 시각과 소리는 남기지 않고 횟수만 셉니다. */
  noteAmbientTalk(): void {
    this.ambientTalkCount++;
    this.changed();
  }

  ambientTalk = (): number => this.ambientTalkCount;

  /** 주변 소리 재기 결과를 남깁니다(최근 AMBIENT_LIMIT 번). 턴 기록을 비워도 남깁니다. */
  addAmbient(stats: AmbientStats): void {
    this.ambientRuns = [...this.ambientRuns, { ...stats }].slice(-AMBIENT_LIMIT);
    this.changed();
  }

  ambient = (): readonly AmbientStats[] => this.ambientRuns;

  snapshot = (): readonly TurnRecord[] => {
    if (this.snapshotCache.version !== this.version) {
      this.snapshotCache = {
        version: this.version,
        records: this.records.map((record) => ({
          ...record,
          marks: { ...record.marks },
          sentenceGapsMs: [...record.sentenceGapsMs],
          reading: { ...record.reading, fetchMs: [...record.reading.fetchMs] },
          check: record.check
            ? { ...record.check, mentions: record.check.mentions.map((m) => ({ ...m })) }
            : undefined,
          flush: record.flush ? { ...record.flush } : null,
          barge: record.barge ? { ...record.barge } : null,
        })),
      };
    }
    return this.snapshotCache.records;
  };

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /** 내보내기 JSON. 시각은 첫 기록 기준 상대값(ms)이라 기기 시계를 드러내지 않습니다. */
  exportJson(meta: Record<string, string | number | boolean | null> = {}): string {
    const records = this.snapshot();
    const origin = Math.min(
      ...records.flatMap((record) => Object.values(record.marks)),
      Number.POSITIVE_INFINITY,
    );
    const relative = (at: number) => Math.round(at - origin);
    return JSON.stringify(
      {
        format: "buildwise-voice-timing/1",
        meta,
        summary: summarize(records),
        voiceChecks: voiceChecks(records),
        ambient: this.ambientRuns,
        ambientTalk: this.ambientTalkCount,
        turns: records.map((record) => ({
          ...record,
          marks: Object.fromEntries(
            Object.entries(record.marks).map(([key, value]) => [key, relative(value)]),
          ),
        })),
      },
      null,
      2,
    );
  }

  private find(turnId: number): TurnRecord | undefined {
    return this.records.find((record) => record.turnId === turnId);
  }

  private changed() {
    this.version++;
    for (const listener of this.listeners) listener();
  }
}
