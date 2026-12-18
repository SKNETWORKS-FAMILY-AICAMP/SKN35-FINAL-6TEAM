/**
 * 음성 턴의 시각 기록. 숫자만 남기고 받아쓴 글·답 글·소리는 남기지 않습니다.
 * 모든 지연 개선(말 끝 판정, 즉시 반응, 서버 스트리밍, 학습 모델)을 같은 자로 재려고 둡니다.
 */
import type { SpeakInfo } from "./browserSpeech";
import type { EndpointRule } from "./endpointPolicy";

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
  | "confirmAsked";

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
}

export interface IntervalSummary {
  key: IntervalKey;
  label: string;
  n: number;
  p50: number | null;
  p90: number | null;
}

export type IntervalKey =
  | "endpointWait"
  | "stt"
  | "correction"
  | "firstAudio"
  | "firstContent"
  | "server"
  | "reading"
  | "gap"
  | "speechFetch";

const INTERVALS: { key: IntervalKey; label: string; from?: TurnMark; to?: TurnMark }[] = [
  { key: "endpointWait", label: "말 끝 대기", from: "speechEnd", to: "endpoint" },
  { key: "stt", label: "서버 받아쓰기", from: "speechEnd", to: "transcribed" },
  { key: "correction", label: "받아쓰기 교정", from: "correctionStart", to: "corrected" },
  { key: "firstAudio", label: "첫 소리", from: "endpoint", to: "firstAudio" },
  { key: "firstContent", label: "내용 첫 소리", from: "endpoint", to: "firstContentAudio" },
  { key: "server", label: "서버 응답", from: "requestSent", to: "firstReply" },
  { key: "reading", label: "답 읽는 시간", from: "firstContentAudio", to: "readingDone" },
  { key: "gap", label: "문장 사이 공백" },
  { key: "speechFetch", label: "서버 음성 받기" },
];

export const TURN_LIMIT = 50;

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
    if (from !== undefined && to !== undefined && to >= from) values.push(Math.round(to - from));
  }
  return values;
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
    endpoint: { rule: EndpointRule; delayMs: number } | null = null,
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
    this.changed();
  }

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
