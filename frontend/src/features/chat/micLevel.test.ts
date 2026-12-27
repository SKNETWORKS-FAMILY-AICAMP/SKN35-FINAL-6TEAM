import { describe, expect, it } from "vitest";
import {
  METER_BARS,
  MIC_LEVEL,
  createLevelMeter,
  createMicLevelStore,
  levelStep,
  type LevelMeter,
} from "./micLevel";

const FRAME_MS = 25;

/** 같은 크기의 프레임을 ms 동안 넣고, 넣은 뒤의 시각과 단계들을 돌려줍니다. */
function feed(meter: LevelMeter, from: number, ms: number, db: number) {
  const steps: number[] = [];
  let at = from;
  for (; at < from + ms; at += FRAME_MS) steps.push(meter.push(at, db));
  return { at, steps };
}

describe("듣는 중 표시판의 소리 크기 단계", () => {
  it("조용한 방에서는 0단계에 머문다", () => {
    const meter = createLevelMeter();
    const { steps } = feed(meter, 0, 4000, -72);
    expect(new Set(steps)).toEqual(new Set([0]));
  });

  it("말소리가 들리면 바로 4단계로 오르고, 그치면 0.1초에 한 단계씩 0까지 내려온다", () => {
    const meter = createLevelMeter();
    let { at } = feed(meter, 0, 2000, -72);
    expect(meter.push(at, -30)).toBe(4);
    at += FRAME_MS;
    const fall = feed(meter, at, 600, -72).steps;
    // 0.1초(4프레임)마다 한 단계씩: 4 → 3 → 2 → 1 → 0.
    expect(fall.slice(0, 16)).toEqual([4, 4, 4, 3, 3, 3, 3, 2, 2, 2, 2, 1, 1, 1, 1, 0]);
    expect(fall.at(-1)).toBe(0);
  });

  it("시끄러운 곳에서는 바닥보다 10dB 넘게 커야 1단계이고 6dB 마다 한 단계씩 오른다", () => {
    const floor = -60;
    expect(levelStep(floor + 9, floor)).toBe(0);
    expect(levelStep(floor + 10, floor)).toBe(1);
    expect(levelStep(floor + 16, floor)).toBe(2);
    expect(levelStep(floor + 22, floor)).toBe(3);
    expect(levelStep(floor + 28, floor)).toBe(4);
    expect(levelStep(floor + 60, floor)).toBe(4);
  });

  it("조용한 방에서는 -58dBFS 를 넘어야 1단계다", () => {
    // 잡음 억제 뒤 조용한 방의 바닥(-90dBFS)에서 벽 너머 세탁기 소리의 큰 쪽(-59dBFS)은 0단계입니다.
    expect(levelStep(-59, -90)).toBe(0);
    expect(levelStep(MIC_LEVEL.minDb, -90)).toBe(1);
    expect(levelStep(-46, -90)).toBe(3);
    // 말소리(-35dBFS 보다 큼)는 4단계입니다.
    expect(levelStep(-35, -90)).toBe(4);
    expect(levelStep(Number.NaN, -90)).toBe(0);
  });

  it("마이크가 처음 열릴 때의 무음(-180dBFS)과 조용한 바닥에서는 0단계다", () => {
    const meter = createLevelMeter();
    const start = feed(meter, 0, 400, -180);
    const quiet = feed(meter, start.at, 3000, -89);
    expect(new Set([...start.steps, ...quiet.steps])).toEqual(new Set([0]));
  });

  it("연 직후 1초는 바닥 소리를 쓰지 않아, 앞에 무음 없이 이미 말하는 중이어도 막대가 오른다", () => {
    const meter = createLevelMeter();
    // 끼어든 뒤 다시 열 때처럼 첫 프레임부터 말소리입니다(-30dBFS 는 -58dBFS 보다 28dB 큼).
    const { steps } = feed(meter, 0, 900, -30);
    expect(new Set(steps)).toEqual(new Set([4]));
  });

  it("계속 나는 소리(세탁기, 에어컨)는 2초쯤 지나면 바닥이 되어 0단계로 내려간다", () => {
    const meter = createLevelMeter();
    let { at } = feed(meter, 0, 2000, -72);
    const hum = feed(meter, at, 3000, -45);
    at = hum.at;
    // 처음에는 문턱(-58dBFS)보다 13dB 커서 3단계입니다.
    expect(hum.steps[0]).toBe(3);
    // 하위 10% 가 새 소리로 바뀌는 1.8초 뒤부터 내려와, 2.5초 뒤에는 0단계입니다.
    expect(hum.steps[Math.round(2500 / FRAME_MS)]).toBe(0);
    expect(hum.steps.at(-1)).toBe(0);
    // 그 소리 위로 말하면 다시 오릅니다(바닥 -45dB 보다 30dB 큼).
    expect(meter.push(at, -15)).toBe(4);
  });

  it("잡음 억제가 만든 순간 무음 몇 프레임은 바닥을 끌어내리지 않는다", () => {
    const meter = createLevelMeter();
    let at = 0;
    for (let index = 0; index < 80; index++, at += FRAME_MS)
      meter.push(at, index % 16 === 0 ? -120 : -50);
    // 무음 5프레임(6%)은 하위 10% 에 들지 않아 바닥은 -50dB 그대로이고, 문턱은 -40dB 입니다.
    // 바닥이 무음에 끌려 내려갔다면 -45dB 가 3단계로 보였을 것입니다.
    expect(meter.push(at, -45)).toBe(0);
    expect(meter.push(at + FRAME_MS, -40)).toBe(1);
  });

  it("단계 표는 0부터 4까지 막대 다섯 개씩이고, 단계가 오를수록 낮아지는 막대가 없다", () => {
    expect(METER_BARS).toHaveLength(5);
    METER_BARS.forEach((bars, step) => {
      expect(bars).toHaveLength(5);
      bars.forEach((height) => expect(height % 4).toBe(0));
      if (step > 0)
        bars.forEach((height, bar) =>
          expect(height).toBeGreaterThanOrEqual(METER_BARS[step - 1][bar]),
        );
    });
  });
});

describe("소리 크기 저장소", () => {
  it("단계가 바뀔 때만 구독자를 부르고, 구독을 끊으면 부르지 않는다", () => {
    const store = createMicLevelStore();
    let calls = 0;
    const stop = store.subscribe(() => calls++);
    store.set(0);
    expect(calls).toBe(0);
    store.set(3);
    store.set(3);
    expect(calls).toBe(1);
    expect(store.snapshot()).toBe(3);
    stop();
    store.set(1);
    expect(calls).toBe(1);
    expect(store.snapshot()).toBe(1);
  });
});
