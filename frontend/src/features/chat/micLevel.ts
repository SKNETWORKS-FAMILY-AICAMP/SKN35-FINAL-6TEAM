/**
 * 듣는 중 표시판의 소리 크기 단계(0~4). 마이크 소리 크기(dBFS, 25ms 마다)만 보고 소리는 남기지 않습니다.
 *
 * 1단계 문턱은 '바닥 소리보다 10dB 큰 값'과 -58dBFS 가운데 큰 쪽이고, 그 위로 6dB 마다 한 단계씩 4단계까지 갑니다.
 * - 바닥 소리는 최근 2초 프레임의 하위 10% 값입니다. 잡음 억제가 만든 순간 무음 몇 프레임에 끌려 내려가지 않고,
 *   계속 나는 소리(에어컨, 세탁기)는 2초쯤 지나면 바닥이 되어 막대를 올리지 않습니다.
 * - 조용한 방에서는 잡음 억제 뒤 바닥이 -90dBFS 안팎이라, 바닥만 보면 벽 너머 세탁기 소리(-73~-59dBFS)도
 *   크게 보입니다. 그래서 -58dBFS 아래는 늘 0단계입니다. 말소리는 -35dBFS 보다 커서 3~4단계가 됩니다(RESULTS 15절).
 * - 열고 1초가 안 됐으면 바닥 소리를 아직 모르는 것으로 보고 -58dBFS 만 씁니다. 끼어든 뒤처럼 이미 말하는 중에
 *   열려도 첫 프레임들이 바닥이 되어 막대가 눌리지 않게 합니다.
 * 커지면 바로 올라가고, 작아지면 0.1초에 한 단계씩 내려옵니다.
 */
import { useSyncExternalStore } from "react";

export const MIC_LEVEL = {
  /** 바닥 소리를 고르는 기간(ms). */
  floorWindowMs: 2000,
  /** 바닥 소리로 쓰는 하위 비율. */
  floorQuantile: 0.1,
  /** 연 뒤 이 시간(ms)이 지나야 바닥 소리를 씁니다. 그 전에는 minDb 만 봅니다. */
  warmupMs: 1000,
  /** 바닥 소리보다 이만큼 커야 1단계입니다. */
  startDb: 10,
  /** 한 단계의 폭(dB). */
  stepDb: 6,
  /** 이보다 작은 소리는 늘 0단계입니다. */
  minDb: -58,
  /** 한 단계 내려오는 데 걸리는 시간(ms). */
  releaseMs: 100,
} as const;

export type MicLevelStep = 0 | 1 | 2 | 3 | 4;

const TOP: MicLevelStep = 4;

/**
 * 표시판 막대 다섯 개의 단계별 높이(SVG 단위, 56 칸 표시판 기준). 가운데가 가장 높습니다.
 * 기록 아래 '듣고 있어요' 줄은 같은 값을 반으로 줄여(px) 씁니다.
 */
export const METER_BARS: readonly (readonly number[])[] = [
  [4, 4, 4, 4, 4],
  [4, 8, 12, 8, 4],
  [8, 16, 20, 12, 8],
  [8, 20, 28, 20, 12],
  [12, 28, 36, 24, 16],
];

export interface LevelMeter {
  /** 프레임 하나를 넣고 지금 보일 단계를 돌려줍니다. at 은 ms 시각, db 는 그 프레임의 소리 크기입니다. */
  push(at: number, db: number): MicLevelStep;
}

/** 바닥 소리와 문턱으로 정한 이 프레임의 단계(내려오는 속도는 보지 않음). */
export function levelStep(db: number, floorDb: number): MicLevelStep {
  const threshold = Math.max(floorDb + MIC_LEVEL.startDb, MIC_LEVEL.minDb);
  if (!(db >= threshold)) return 0;
  return Math.min(TOP, 1 + Math.floor((db - threshold) / MIC_LEVEL.stepDb)) as MicLevelStep;
}

export function createLevelMeter(): LevelMeter {
  const frames: { at: number; db: number }[] = [];
  let shown: MicLevelStep = 0;
  let changedAt = Number.NEGATIVE_INFINITY;
  let openedAt = Number.NaN;
  return {
    push(at, db) {
      if (Number.isNaN(openedAt)) openedAt = at;
      frames.push({ at, db: Number.isFinite(db) ? db : -200 });
      while (frames.length > 1 && frames[0].at < at - MIC_LEVEL.floorWindowMs) frames.shift();
      const sorted = frames.map((frame) => frame.db).sort((a, b) => a - b);
      const floor =
        at - openedAt < MIC_LEVEL.warmupMs
          ? Number.NEGATIVE_INFINITY
          : sorted[Math.floor((sorted.length - 1) * MIC_LEVEL.floorQuantile)];
      const step = levelStep(db, floor);
      if (step >= shown) {
        shown = step;
        changedAt = at;
      } else if (at - changedAt >= MIC_LEVEL.releaseMs) {
        shown = (shown - 1) as MicLevelStep;
        changedAt = at;
      }
      return shown;
    },
  };
}

/** 지금 단계를 담는 작은 저장소. 단계가 바뀔 때만 구독자를 부릅니다. */
export interface MicLevelStore {
  subscribe(listener: () => void): () => void;
  snapshot(): MicLevelStep;
  set(step: MicLevelStep): void;
}

export function createMicLevelStore(): MicLevelStore {
  let value: MicLevelStep = 0;
  const listeners = new Set<() => void>();
  return {
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    snapshot: () => value,
    set(step) {
      if (step === value) return;
      value = step;
      listeners.forEach((listener) => listener());
    },
  };
}

const NO_SUBSCRIBE = () => () => {};
const ZERO = (): MicLevelStep => 0;

/**
 * 저장소의 지금 단계. 이 값을 쓰는 작은 부품만 다시 그려서, 막대가 움직여도 대화 칸 전체를 다시 그리지 않습니다.
 * 저장소가 없으면 늘 0입니다.
 */
export function useMicLevel(store: MicLevelStore | null | undefined): MicLevelStep {
  return useSyncExternalStore(
    store?.subscribe ?? NO_SUBSCRIBE,
    store?.snapshot ?? ZERO,
    store?.snapshot ?? ZERO,
  );
}
