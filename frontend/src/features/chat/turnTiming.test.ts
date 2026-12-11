import { describe, expect, it } from "vitest";
import type { AmbientStats } from "./micActivity";
import {
  AMBIENT_LIMIT,
  TurnTimer,
  intervalValues,
  percentile,
  summarize,
  voiceChecks,
} from "./turnTiming";

describe("percentile", () => {
  it("uses nearest rank and handles empty and single values", () => {
    expect(percentile([], 50)).toBeNull();
    expect(percentile([7], 90)).toBe(7);
    expect(percentile([5, 1, 4, 2, 3], 50)).toBe(3);
    expect(percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 90)).toBe(9);
  });
});

describe("TurnTimer", () => {
  it("keeps only the first value of each mark and the first begin of a turn", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice", { speechEnd: 100, endpoint: 650 }, { rule: "final", delayMs: 550 });
    timer.begin(1, "text", { endpoint: 9999 });
    timer.mark(1, "firstAudio", 900);
    timer.mark(1, "firstAudio", 1200);
    timer.mark(2, "firstAudio", 1);
    const [record] = timer.snapshot();
    expect(record).toMatchObject({
      turnId: 1,
      source: "voice",
      endpointRule: "final",
      endpointDelayMs: 550,
      marks: { speechEnd: 100, endpoint: 650, firstAudio: 900 },
    });
    expect(timer.snapshot()).toHaveLength(1);
  });

  it("drops the oldest turns past the limit", () => {
    const timer = new TurnTimer(3);
    for (let turn = 1; turn <= 5; turn++) timer.begin(turn, "voice");
    expect(timer.snapshot().map((record) => record.turnId)).toEqual([3, 4, 5]);
  });

  it("summarizes intervals and skips turns with missing marks", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice", { speechEnd: 0, endpoint: 550 });
    timer.mark(1, "requestSent", 560);
    timer.mark(1, "firstAudio", 900);
    timer.mark(1, "firstReply", 2500);
    timer.mark(1, "firstContentAudio", 2600);
    timer.gap(1, 120);
    timer.gap(1, 80);
    timer.begin(2, "text");
    timer.mark(2, "requestSent", 0);
    timer.mark(2, "firstReply", 300);
    const records = timer.snapshot();
    expect(intervalValues(records, "endpointWait")).toEqual([550]);
    expect(intervalValues(records, "firstAudio")).toEqual([350]);
    expect(intervalValues(records, "firstContent")).toEqual([2050]);
    expect(intervalValues(records, "server")).toEqual([1940, 300]);
    expect(intervalValues(records, "gap")).toEqual([120, 80]);
    const server = summarize(records).find((row) => row.key === "server");
    expect(server).toMatchObject({ n: 2, p50: 300, p90: 1940 });
  });

  it("notifies subscribers and returns a stable snapshot until something changes", () => {
    const timer = new TurnTimer();
    let calls = 0;
    const unsubscribe = timer.subscribe(() => calls++);
    const before = timer.snapshot();
    expect(timer.snapshot()).toBe(before);
    timer.begin(1, "voice");
    timer.flag(1, "ack");
    timer.flag(1, "ack");
    expect(calls).toBe(2);
    expect(timer.snapshot()).not.toBe(before);
    unsubscribe();
    timer.clear();
    expect(calls).toBe(2);
    expect(timer.snapshot()).toEqual([]);
  });

  it("counts reading paths and summarizes server voice fetch time", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice");
    timer.read(1, { path: "server", fetchMs: 420.4 });
    timer.read(1, { path: "server", fetchMs: 180 });
    timer.read(1, { path: "browser", fallback: true });
    timer.read(1, undefined);
    timer.read(9, { path: "server", fetchMs: 1 });
    expect(timer.snapshot()[0].reading).toEqual({
      server: 2,
      browser: 2,
      fallback: 1,
      fetchMs: [420, 180],
    });
    expect(intervalValues(timer.snapshot(), "speechFetch")).toEqual([420, 180]);
  });

  it("exports relative times and no transcript text", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice", { speechStart: 1_700_000_000_000, endpoint: 1_700_000_000_800 });
    timer.mark(1, "firstAudio", 1_700_000_001_100);
    const parsed = JSON.parse(timer.exportJson({ note: "lab" }));
    expect(parsed.format).toBe("buildwise-voice-timing/1");
    expect(parsed.meta).toEqual({ note: "lab" });
    expect(parsed.turns[0].marks).toEqual({ speechStart: 0, endpoint: 800, firstAudio: 1100 });
    expect(Object.keys(parsed.turns[0]).sort()).toEqual(
      [
        "ack",
        "barge",
        "bargeIn",
        "endpointDelayMs",
        "endpointRule",
        "flush",
        "late",
        "marks",
        "progress",
        "queued",
        "reading",
        "sentenceGapsMs",
        "shortened",
        "source",
        "turnId",
      ].sort(),
    );
  });
});

describe("실제 말 끝 측정", () => {
  it("음수도 세는 실제 말 끝 구간과 끊김 의심, 판정 늦음을 센다", () => {
    const timer = new TurnTimer();
    // 1: 목소리 끝 0.7초 뒤 판정. 2: 목소리가 끝나기 0.2초 전에 판정하고 곧 다시 말함.
    // 3: 목소리 끝 2.5초 뒤 판정. 4: 목소리를 못 잼(마이크 소리가 작음).
    timer.begin(1, "voice", { voiceEnd: 1000, speechEnd: 1300, endpoint: 1700, requestSent: 1710 });
    timer.begin(2, "voice", { voiceEnd: 5200, speechEnd: 4800, endpoint: 5000, requestSent: 5010 });
    timer.mark(2, "voiceAfterEndpoint", 5000);
    timer.begin(3, "voice", { voiceEnd: 9000, speechEnd: 10_400, endpoint: 11_500 });
    timer.mark(3, "firstAudio", 11_850);
    timer.mark(3, "voiceAfterEndpoint", 12_000);
    timer.begin(4, "voice", { speechEnd: 20_000, endpoint: 20_550 });
    const records = timer.snapshot();

    expect(intervalValues(records, "voiceToEndpoint")).toEqual([700, -200, 2500]);
    expect(intervalValues(records, "voiceToSpeechEnd")).toEqual([300, -400, 1400]);
    expect(intervalValues(records, "voiceToRequest")).toEqual([710, -190]);
    // 기존 구간은 그대로 음수를 버립니다.
    expect(intervalValues(records, "endpointWait")).toEqual([400, 200, 1100, 550]);
    expect(voiceChecks(records)).toEqual({
      measured: 3,
      cutoffSuspected: 2,
      cutoffDuringAudio: 1,
      slowEndpoint: 1,
      flushed: 0,
      flushStall: 0,
      flushInterim: 0,
    });
    expect(summarize(records)[0]).toMatchObject({ key: "voiceToEndpoint", n: 3, p50: 700 });
  });

  it("내보내기에 측정 수를 싣는다", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice", { voiceEnd: 100, endpoint: 900 });
    const parsed = JSON.parse(timer.exportJson());
    expect(parsed.voiceChecks).toEqual({
      measured: 1,
      cutoffSuspected: 0,
      cutoffDuringAudio: 0,
      slowEndpoint: 0,
      flushed: 0,
      flushStall: 0,
      flushInterim: 0,
    });
    expect(parsed.turns[0].marks).toEqual({ voiceEnd: 0, endpoint: 800 });
    expect(parsed.turns[0].flush).toBeNull();
  });

  it("말 끝 판정 B4 가 일찍 멈춘 턴을 사정과 함께 세고 내보낸다", () => {
    const timer = new TurnTimer();
    timer.begin(
      1,
      "voice",
      { voiceEnd: 1000, flush: 1600, endpoint: 1650 },
      { rule: "final", delayMs: 600, flush: { trigger: "voice", interim: false } },
    );
    timer.begin(
      2,
      "voice",
      { voiceEnd: 5000, flush: 6500, endpoint: 6600 },
      { rule: "default", delayMs: 1500, flush: { trigger: "stall", interim: true } },
    );
    timer.begin(3, "voice", { voiceEnd: 9000, endpoint: 9900 }, { rule: "final", delayMs: 550 });
    const records = timer.snapshot();
    expect(records.map((record) => record.flush)).toEqual([
      { trigger: "voice", interim: false },
      { trigger: "stall", interim: true },
      null,
    ]);
    expect(voiceChecks(records)).toMatchObject({ flushed: 2, flushStall: 1, flushInterim: 1 });
    const parsed = JSON.parse(timer.exportJson({ eot: "b" }));
    expect(parsed.meta).toEqual({ eot: "b" });
    expect(parsed.turns[0]).toMatchObject({
      endpointRule: "final",
      endpointDelayMs: 600,
      flush: { trigger: "voice", interim: false },
      marks: { voiceEnd: 0, flush: 600, endpoint: 650 },
    });
  });
});

describe("주변 소리 재기 기록", () => {
  const stats = (starts: number): AmbientStats => ({
    seconds: 30,
    floorDb: -62,
    medianDb: -61.5,
    p90Db: -58,
    thresholdDb: -55,
    starts,
    speechMs: starts * 600,
  });

  it("턴 기록과 따로 남고, 비워도 지워지지 않으며, 내보내기에 실린다", () => {
    const timer = new TurnTimer();
    let changes = 0;
    timer.subscribe(() => changes++);
    timer.addAmbient(stats(1));
    expect(changes).toBe(1);
    timer.clear();
    expect(timer.ambient()).toEqual([stats(1)]);
    const parsed = JSON.parse(timer.exportJson({ eot: "a" }));
    expect(parsed.ambient).toEqual([stats(1)]);
    expect(parsed.turns).toEqual([]);
  });

  it(`최근 ${AMBIENT_LIMIT}번만 둔다`, () => {
    const timer = new TurnTimer();
    for (let starts = 0; starts < AMBIENT_LIMIT + 2; starts++) timer.addAmbient(stats(starts));
    expect(timer.ambient().map((run) => run.starts)).toEqual([2, 3, 4, 5, 6]);
  });
});

describe("끼어들기 기록", () => {
  it("끼어든 목소리부터 읽기 멈춤까지를 재고, 멈춘 사정은 처음 것만 남긴다", () => {
    const timer = new TurnTimer();
    timer.begin(1, "voice", { endpoint: 0 });
    timer.mark(1, "duck", 1150);
    timer.mark(1, "bargeVoice", 1000);
    timer.mark(1, "bargeStop", 1420);
    timer.barge(1, { trigger: "text", ducked: true, carried: 4 });
    timer.barge(1, { trigger: "voice", ducked: false, carried: 0 });
    const records = timer.snapshot();
    expect(records[0].barge).toEqual({ trigger: "text", ducked: true, carried: 4 });
    expect(intervalValues(records, "bargeStop")).toEqual([420]);
    expect(summarize(records).find((row) => row.key === "bargeStop")).toMatchObject({
      n: 1,
      p50: 420,
    });
  });
});
