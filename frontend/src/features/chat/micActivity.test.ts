import { describe, expect, it } from "vitest";
import {
  DEFAULT_GATE,
  createEnergyGate,
  rmsToDb,
  summarizeAmbient,
  type GateEvent,
} from "./micActivity";

const FRAME = 25;

/** 시각 from 부터 to 까지 25ms 마다 프레임을 넣고 나온 사건을 시각과 함께 모읍니다. */
function run(
  gate: ReturnType<typeof createEnergyGate>,
  from: number,
  to: number,
  db: (at: number) => number,
  speaking: (at: number) => { speaking: boolean; utteranceStartedAt: number | null } = () => ({
    speaking: false,
    utteranceStartedAt: null,
  }),
) {
  const events: { at: number; event: GateEvent }[] = [];
  for (let at = from; at < to; at += FRAME) {
    const event = gate.update({ at, db: db(at), ...speaking(at) });
    if (event) events.push({ at, event });
  }
  return events;
}

describe("rmsToDb", () => {
  it("measures full scale and silence", () => {
    expect(rmsToDb([1, -1, 1, -1])).toBeCloseTo(0, 5);
    expect(rmsToDb(new Float32Array(16))).toBeLessThan(-150);
  });
});

describe("createEnergyGate", () => {
  it("learns the room during warm-up and catches sustained speech, then releases", () => {
    const gate = createEnergyGate();
    expect(run(gate, 0, 1000, () => -60)).toEqual([]);
    const events = run(gate, 1000, 2000, (at) => (at < 1500 ? -20 : -60));
    expect(events.map((item) => item.event)).toEqual(["start", "end"]);
    expect(events[0].at).toBeGreaterThanOrEqual(1250);
    expect(events[0].at).toBeLessThan(1400);
  });

  it("ignores a short click", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    expect(run(gate, 1000, 2000, (at) => (at >= 1200 && at < 1350 ? -10 : -60))).toEqual([]);
  });

  it("does not fire during warm-up even when it is loud", () => {
    const gate = createEnergyGate();
    expect(run(gate, 0, 450, () => -10)).toEqual([]);
  });

  it("treats our own voice coming back as echo, but still hears the user over it", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    const echo = (at: number) => ({ speaking: true, utteranceStartedAt: at < 3000 ? 1000 : 3000 });
    // 우리 목소리가 -35dB 로 되돌아옵니다. 문장 시작 직후에 바닥값을 배우므로 혼자서는 걸리지 않습니다.
    expect(run(gate, 1000, 3000, () => -35, echo)).toEqual([]);
    // 사용자가 그 위로 크게 말하면 걸립니다.
    const events = run(gate, 3000, 4500, (at) => (at >= 3600 ? -12 : -35), echo);
    expect(events[0]?.event).toBe("start");
    expect(events[0].at).toBeGreaterThanOrEqual(3600);
  });

  it("keeps hearing a user who was already talking when the next sentence starts", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    const sentences = (at: number) => ({
      speaking: true,
      utteranceStartedAt: at < 2150 ? 1000 : 2150,
    });
    // 첫 문장의 메아리(-50dB)는 배웁니다. 사용자가 2000ms 부터 말하는 중에 2150ms 에 다음 문장이 시작됩니다.
    // 그 문장의 보호 시간에 사용자 목소리를 메아리 기준으로 배우면 끝까지 못 알아챕니다.
    const events = run(gate, 1000, 3500, (at) => (at >= 2000 ? -25 : -50), sentences);
    expect(events[0]?.event).toBe("start");
    expect(events[0].at).toBeGreaterThanOrEqual(2150);
    expect(events[0].at).toBeLessThan(2500);
  });

  it("still learns the echo at a sentence start that follows quiet", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    const sentences = (at: number) => ({
      speaking: true,
      utteranceStartedAt: at < 2000 ? 1000 : 2000,
    });
    // 첫 문장의 메아리는 작고(-50dB), 다음 문장의 메아리는 커집니다(-30dB). 문장 사이가 조용했으니 새로 배웁니다.
    const db = (at: number) => (at < 1900 ? -50 : at < 2000 ? -60 : -30);
    expect(run(gate, 1000, 3500, db, sentences)).toEqual([]);
  });

  it("does not treat the fading tail of the previous sentence as a user who keeps talking", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    // 첫 문장(1000~1500ms) 메아리 -50dB, 문장 사이(1500~1600ms)에 남은 꼬리 -42dB, 다음 문장 메아리 -30dB.
    // 꼬리는 평소 문턱(-45dB)은 넘지만 말하는 중 문턱(메아리 -50dB 위 10dB)은 못 넘습니다.
    // 그래서 다음 문장은 보호 시간을 두고 새 메아리 크기를 배웁니다.
    const context = (at: number) =>
      at < 1500
        ? { speaking: true, utteranceStartedAt: 1000 }
        : at < 1600
          ? { speaking: false, utteranceStartedAt: null }
          : { speaking: true, utteranceStartedAt: 1600 };
    const db = (at: number) => (at < 1500 ? -50 : at < 1600 ? -42 : -30);
    expect(run(gate, 1000, 3000, db, context)).toEqual([]);
  });

  it("ignores the first moment of each sentence", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    const events = run(
      gate,
      1000,
      1300,
      () => -10,
      () => ({ speaking: true, utteranceStartedAt: 1000 }),
    );
    expect(events).toEqual([]);
  });

  it("reports when the voice itself started and ended, not when the gate decided", () => {
    const gate = createEnergyGate();
    run(gate, 0, 1000, () => -60);
    const loud = (at: number) => (at >= 1100 && at < 1800 ? -20 : -60);
    const edges: { event: GateEvent; at: number; voiceAt: number | null }[] = [];
    for (let at = 1000; at < 2600; at += FRAME) {
      const event = gate.update({ at, db: loud(at), speaking: false, utteranceStartedAt: null });
      if (event) edges.push({ event, at, voiceAt: gate.edgeAt });
    }
    expect(edges.map((item) => item.event)).toEqual(["start", "end"]);
    // 판정은 목소리보다 늦지만, 목소리 시각은 첫 큰 소리와 마지막 큰 소리입니다.
    expect(edges[0].voiceAt).toBe(1100);
    expect(edges[0].at).toBeGreaterThan(1100);
    expect(edges[1].voiceAt).toBe(1775);
    expect(edges[1].at - 1775).toBeGreaterThanOrEqual(DEFAULT_GATE.releaseMs);
  });

  it("remembers the last loud frame, even a short one that is not speech", () => {
    const gate = createEnergyGate();
    expect(gate.lastLoudAt).toBeNull();
    run(gate, 0, 1000, () => -60);
    expect(gate.lastLoudAt).toBeNull();
    // 말로 보지 않는 짧은 소리도 큰 소리 시각은 남습니다(말 끝 판정 B4 가 미룰지 정할 때 씁니다).
    const events = run(gate, 1000, 1400, (at) => (at >= 1100 && at < 1150 ? -20 : -60));
    expect(events).toEqual([]);
    expect(gate.lastLoudAt).toBe(1125);
  });
});

describe("주변 소리 재기(summarizeAmbient)", () => {
  function frames(to: number, db: (at: number) => number) {
    const list: { at: number; db: number }[] = [];
    for (let at = 0; at <= to; at += FRAME) list.push({ at, db: db(at) });
    return list;
  }
  const quiet = (at: number) => -62 + ((at / FRAME) % 3) - 1;

  it("조용한 방은 말소리로 잡지 않고, 바닥값과 말소리 문턱을 알려 준다", () => {
    const stats = summarizeAmbient(frames(30_000, quiet));
    expect(stats).toMatchObject({ seconds: 30, starts: 0, speechMs: 0 });
    expect(stats.medianDb).toBeCloseTo(-62, 0);
    expect(stats.floorDb).toBeCloseTo(-62, 0);
    // 바닥값 위로 15dB(평소 여유)입니다. -55dB 보다 작게 잡지는 않습니다.
    expect(stats.thresholdDb).toBeCloseTo(-62 + DEFAULT_GATE.idleMarginDb, 0);
  });

  it("말소리 크기의 소리가 이어지면 그 횟수와 시간을 센다", () => {
    const stats = summarizeAmbient(
      frames(30_000, (at) => (at >= 15_000 && at < 15_600 ? -35 : quiet(at))),
    );
    expect(stats.starts).toBe(1);
    // 첫 큰 프레임(15000)부터 마지막 큰 프레임(15575)까지입니다.
    expect(stats.speechMs).toBe(575);
    expect(stats.p90Db).toBeLessThan(-55);
  });

  it("말소리가 이어지는 중에 재기가 끝나면 끝까지를 말소리 시간으로 센다", () => {
    const stats = summarizeAmbient(frames(10_000, (at) => (at >= 9_000 ? -30 : quiet(at))));
    expect(stats.starts).toBe(1);
    expect(stats.speechMs).toBe(1000);
  });

  it("준비 시간의 큰 소리는 세지 않는다", () => {
    const stats = summarizeAmbient(frames(5_000, (at) => (at < 400 ? -20 : quiet(at))));
    expect(stats.starts).toBe(0);
  });

  it("프레임이 없으면 크기 값을 비워 둔다", () => {
    expect(summarizeAmbient([])).toEqual({
      seconds: 0,
      floorDb: null,
      medianDb: null,
      p90Db: null,
      thresholdDb: null,
      starts: 0,
      speechMs: 0,
    });
  });
});
