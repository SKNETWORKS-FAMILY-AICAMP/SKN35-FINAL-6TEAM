import { describe, expect, it } from "vitest";
import {
  DEFAULT_GATE,
  STAGED_GATE,
  UNDUCK_MS,
  VOICE_MARGIN_DB,
  createEnergyGate,
  mobileBrowser,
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

describe("끼어들기 B 판정(STAGED_GATE)", () => {
  /** 1000ms 부터 상담원이 읽고(메아리 -35dB), 3000ms 에 새 문장이 시작합니다. */
  const reading = (at: number) => ({ speaking: true, utteranceStartedAt: at < 3000 ? 1000 : 3000 });
  function staged() {
    const gate = createEnergyGate(STAGED_GATE);
    run(gate, 0, 1000, () => -60);
    run(gate, 1000, 2000, () => -35, reading);
    return gate;
  }

  it("읽는 중 사람 소리가 150ms 이어지면 소리를 줄이고, 400ms 이어지면 끼어들기로 본다", () => {
    const gate = staged();
    const events = run(gate, 2000, 2700, (at) => (at >= 2200 ? -12 : -35), reading);
    expect(events.map((item) => item.event)).toEqual(["duck", "start"]);
    const [duck, start] = events;
    // 사람 소리가 이어진 시간으로 잽니다. 목소리 시각은 첫 큰 소리입니다.
    expect(duck.at - 2200).toBe(STAGED_GATE.duckMs);
    expect(start.at - 2200).toBe(STAGED_GATE.bargeMs);
    expect(gate.edgeAt).toBe(2200);
  });

  it("짧은 소리(기침, 맞장구)는 소리만 줄였다가 되돌리고 끼어들기로 보지 않는다", () => {
    const gate = staged();
    const events = run(gate, 2000, 3000, (at) => (at >= 2200 && at < 2450 ? -12 : -35), reading);
    expect(events.map((item) => item.event)).toEqual(["duck", "unduck"]);
    // 마지막 큰 소리(2425) 뒤 UNDUCK_MS 에 되돌립니다.
    expect(events[1].at - 2425).toBeGreaterThanOrEqual(UNDUCK_MS);
    expect(events[1].at - 2425).toBeLessThan(UNDUCK_MS + 50);
  });

  it("새 문장이 시작되면 줄인 소리를 되돌린다", () => {
    const gate = staged();
    const events = run(gate, 2000, 3100, (at) => (at >= 2700 && at < 2875 ? -12 : -35), reading);
    expect(events.map((item) => item.event)).toEqual(["duck", "unduck"]);
    expect(events[1].at).toBe(3000);
  });

  it("음절 사이 짧은 틈은 이어진 말로 보고, 긴 틈이면 처음부터 다시 잰다", () => {
    const gate = staged();
    // 200ms 말하고 60ms 쉬기를 되풀이하면 400ms 를 넘겨 끼어들기로 봅니다.
    const syllables = (at: number) => (at >= 2200 && (at - 2200) % 260 < 200 ? -12 : -35);
    const events = run(gate, 2000, 2800, syllables, reading);
    expect(events.map((item) => item.event)).toEqual(["duck", "start"]);
    // 250ms 말하고 200ms 쉬면 구간이 끊겨, 다시 말한 뒤 400ms 를 새로 잽니다.
    const broken = staged();
    const gaps = (at: number) =>
      (at >= 2200 && at < 2450) || (at >= 2650 && at < 3000) ? -12 : -35;
    const again = run(broken, 2000, 3100, gaps, reading);
    expect(again.map((item) => item.event)).toEqual(["duck"]);
  });

  it("읽지 않을 때는 기본 판정(300ms)과 같다", () => {
    const quiet = () => ({ speaking: false, utteranceStartedAt: null });
    const stagedGate = createEnergyGate(STAGED_GATE);
    const plain = createEnergyGate(DEFAULT_GATE);
    const db = (at: number) => (at >= 1200 && at < 1800 ? -20 : -60);
    const a = run(stagedGate, 0, 2600, db, quiet);
    const b = run(plain, 0, 2600, db, quiet);
    expect(a).toEqual(b);
    expect(a.map((item) => item.event)).toEqual(["start", "end"]);
  });

  it("기본 판정은 읽는 중에도 소리를 줄이지 않고 300ms 에 끼어들기로 본다", () => {
    const gate = createEnergyGate(DEFAULT_GATE);
    run(gate, 0, 1000, () => -60);
    run(gate, 1000, 2000, () => -35, reading);
    const events = run(gate, 2000, 2700, (at) => (at >= 2200 ? -12 : -35), reading);
    expect(events.map((item) => item.event)).toEqual(["start"]);
    expect(events[0].at - 2200).toBeLessThan(DEFAULT_GATE.windowMs + 50);
  });
});

describe("손님 목소리 크기 배우기(B4)", () => {
  const LEARNING = { ...DEFAULT_GATE, voiceMarginDb: VOICE_MARGIN_DB };
  /** 조용한 방(-70dB)에서 손님이 -20, -22dB 로 두 번 말하고 그때마다 배웁니다. */
  function learned() {
    const gate = createEnergyGate(LEARNING);
    run(gate, 0, 1000, () => -70);
    const first = run(gate, 1000, 2400, (at) => (at < 1600 ? -20 : -70));
    gate.learnVoice(900);
    const second = run(gate, 2400, 4000, (at) => (at >= 2500 && at < 3100 ? -22 : -70));
    gate.learnVoice(2400);
    return { gate, first, second };
  }

  it("두 번 배운 뒤에는 손님 목소리보다 20dB 넘게 작은 말소리를 말로 보지 않고 주변 말소리로 한 번 알린다", () => {
    const { gate, first, second } = learned();
    expect(first.map((e) => e.event)).toEqual(["start", "end"]);
    expect(second.map((e) => e.event)).toEqual(["start", "end"]);
    expect(gate.voiceFloor).toBe(-41);
    // 먼 곳의 말소리(-45dB, 1초). 평소 문턱(-55dB)은 넘지만 손님 목소리 기준(-41dB)보다 작습니다.
    const far = run(gate, 4000, 5600, (at) => (at >= 4000 && at < 5000 ? -45 : -70));
    expect(far.map((e) => e.event)).toEqual(["ambient"]);
    expect(far[0].at).toBeGreaterThanOrEqual(4250);
    expect(far[0].at).toBeLessThan(4400);
    // 손님은 그대로 잡습니다.
    const near = run(gate, 5600, 6600, (at) => (at < 6200 ? -25 : -70));
    expect(near.map((e) => e.event)).toEqual(["start", "end"]);
  });

  it("주변 말소리가 이어져도 손님 말의 끝을 잡는다", () => {
    const { gate } = learned();
    // 손님 말(-20dB) 바로 뒤로 먼 말소리(-45dB)가 2초 이어집니다.
    const events = run(gate, 4000, 7000, (at) => (at < 4600 ? -20 : at < 6600 ? -45 : -70));
    const voice = events.filter((e) => e.event !== "ambient");
    expect(voice.map((e) => e.event)).toEqual(["start", "end"]);
    // 끝은 손님 말의 마지막 큰 소리(4575) 뒤 0.4초입니다. 먼 말소리가 그친 6600 까지 미뤄지지 않습니다.
    expect(voice[1].at).toBe(4975);
    expect(gate.edgeAt).toBe(4575);
  });

  it("배우기 전, 또는 배우기를 끄면 지금 판정 그대로다", () => {
    const fresh = createEnergyGate(LEARNING);
    run(fresh, 0, 1000, () => -70);
    expect(fresh.voiceFloor).toBeNull();
    expect(run(fresh, 1000, 2400, (at) => (at < 2000 ? -45 : -70)).map((e) => e.event)).toEqual([
      "start",
      "end",
    ]);
    const off = createEnergyGate(DEFAULT_GATE);
    run(off, 0, 1000, () => -70);
    run(off, 1000, 2400, (at) => (at < 1600 ? -20 : -70));
    off.learnVoice(900);
    run(off, 2400, 4000, (at) => (at >= 2500 && at < 3100 ? -22 : -70));
    off.learnVoice(2400);
    expect(off.voiceFloor).toBeNull();
  });

  it("상담원이 읽는 중에 들린 구간과 since 앞에 끝난 구간은 배우지 않고, 한 구간은 한 번만 배운다", () => {
    const gate = createEnergyGate(LEARNING);
    run(gate, 0, 1000, () => -70);
    // 읽는 중 끼어든 말(메아리 섞임).
    run(
      gate,
      1000,
      2400,
      (at) => (at < 1600 ? -20 : -70),
      (at) => ({ speaking: at < 1800, utteranceStartedAt: 0 }),
    );
    gate.learnVoice(900);
    run(gate, 2400, 4000, (at) => (at >= 2500 && at < 3100 ? -22 : -70));
    gate.learnVoice(3500);
    gate.learnVoice(2400);
    gate.learnVoice(2400);
    expect(gate.voiceFloor).toBeNull();
  });

  it("한 번 크게 말한 것이 기준을 끌어올리지 않는다", () => {
    const gate = createEnergyGate(LEARNING);
    run(gate, 0, 1000, () => -70);
    run(gate, 1000, 2400, (at) => (at < 1600 ? -5 : -70));
    gate.learnVoice(900);
    run(gate, 2400, 4000, (at) => (at >= 2500 && at < 3100 ? -30 : -70));
    gate.learnVoice(2400);
    // 가운데값(-17.5)에서 20dB 내리면 -37.5 지만, 작게 말한 쪽(-30)보다 10dB 는 낮게 둡니다.
    expect(gate.voiceFloor).toBe(-40);
  });
});

describe("휴대폰 브라우저 가리기(mobileBrowser)", () => {
  const WINDOWS_CHROME =
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36";
  const MAC_SAFARI =
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";

  it("데스크톱 Chrome 과 Mac 은 휴대폰이 아니다", () => {
    expect(mobileBrowser({ userAgent: WINDOWS_CHROME, maxTouchPoints: 0 })).toBe(false);
    expect(mobileBrowser({ userAgent: MAC_SAFARI, maxTouchPoints: 0 })).toBe(false);
    expect(mobileBrowser(undefined)).toBe(false);
  });

  it("Android, iPhone, Mac 으로 자기를 알리는 iPad 는 휴대폰으로 본다", () => {
    expect(
      mobileBrowser({
        userAgent:
          "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36",
      }),
    ).toBe(true);
    expect(
      mobileBrowser({
        userAgent:
          "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
      }),
    ).toBe(true);
    expect(mobileBrowser({ userAgent: MAC_SAFARI, maxTouchPoints: 5 })).toBe(true);
    expect(mobileBrowser({ userAgent: WINDOWS_CHROME, userAgentData: { mobile: true } })).toBe(
      true,
    );
  });
});
