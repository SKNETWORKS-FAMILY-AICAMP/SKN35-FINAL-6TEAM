import { describe, expect, it } from "vitest";
import { createVoiceTrace, type TraceMark } from "./voiceTrace";

function traced() {
  const marks: { turnId: number; mark: TraceMark; at: number }[] = [];
  const trace = createVoiceTrace((turnId, mark, at) => marks.push({ turnId, mark, at }));
  return { trace, marks };
}

describe("createVoiceTrace", () => {
  it("판정 전에 끝난 목소리의 끝 시각을 돌려준다", () => {
    const { trace, marks } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 2000, false);
    expect(trace.decided(1, 2700)).toEqual({ voiceEnd: 2000 });
    expect(marks).toEqual([]);
  });

  it("중간에 쉬었다 이어 말하면 마지막 목소리 끝을 쓴다", () => {
    const { trace } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 1600, false);
    trace.activity(true, 2300, false);
    trace.activity(false, 3100, false);
    expect(trace.decided(1, 3800)).toEqual({ voiceEnd: 3100 });
  });

  it("판정 때 목소리가 이어지면 끝날 때 남기고, 판정 뒤로 오래 이어졌으면 끊김 의심도 남긴다", () => {
    const { trace, marks } = traced();
    trace.activity(true, 1000, false);
    expect(trace.decided(1, 1500)).toEqual({});
    trace.activity(false, 2600, false);
    expect(marks).toEqual([
      { turnId: 1, mark: "voiceEnd", at: 2600 },
      { turnId: 1, mark: "voiceAfterEndpoint", at: 1500 },
    ]);
  });

  it("감지기가 끝을 늦게 알려도(판정이 목소리 끝 0.4초 안) 실제 끝을 남기고 끊김으로 보지 않는다", () => {
    const { trace, marks } = traced();
    trace.activity(true, 1000, false);
    // 목소리는 2000 에 끝났지만 감지기는 2400 에 알립니다. 그 사이 2300 에 판정.
    expect(trace.decided(1, 2300)).toEqual({});
    trace.activity(false, 2000, false);
    expect(marks).toEqual([{ turnId: 1, mark: "voiceEnd", at: 2000 }]);
  });

  it("판정 뒤 2초 안에 다시 말하면 끊김 의심, 그 뒤는 아니다", () => {
    const { trace, marks } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 2000, false);
    trace.decided(1, 2600);
    trace.activity(true, 3400, false);
    trace.activity(false, 4000, false);
    trace.decided(2, 4700);
    trace.activity(true, 7000, false);
    expect(marks).toEqual([{ turnId: 1, mark: "voiceAfterEndpoint", at: 3400 }]);
  });

  it("상담원이 말하는 중에 시작한 소리는 말 끝으로 쓰지 않는다", () => {
    const { trace } = traced();
    trace.activity(true, 1000, true);
    trace.activity(false, 2000, true);
    expect(trace.decided(1, 2600)).toEqual({});
  });

  it("끼어들기로 받아들인 목소리는 상담원이 말하는 중에 시작했어도 말 끝으로 쓴다", () => {
    const { trace } = traced();
    trace.activity(true, 1000, true);
    trace.heard();
    trace.activity(false, 2000, false);
    expect(trace.decided(1, 2600)).toEqual({ voiceEnd: 2000 });
  });

  it("너무 오래된 목소리와 이미 쓴 목소리는 다음 턴에 쓰지 않는다", () => {
    const { trace } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 2000, false);
    expect(trace.decided(1, 9000)).toEqual({});
    trace.activity(true, 10_000, false);
    trace.activity(false, 11_000, false);
    expect(trace.decided(2, 11_600)).toEqual({ voiceEnd: 11_000 });
    expect(trace.decided(3, 15_000)).toEqual({});
  });

  it("재지 않는 턴 뒤에는 앞 목소리를 버린다", () => {
    const { trace, marks } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 2000, false);
    trace.forget();
    expect(trace.decided(1, 2600)).toEqual({});
    expect(marks).toEqual([]);
  });

  it("판정과 기록 사이에 다시 말하기 시작했으면 그 시각도 돌려준다", () => {
    const { trace } = traced();
    trace.activity(true, 1000, false);
    trace.activity(false, 2000, false);
    // 2600 에 판정했고, 기록은 다시 말하기 시작한(2700) 뒤에 합니다.
    trace.activity(true, 2700, false);
    expect(trace.decided(1, 2600)).toEqual({ voiceEnd: 2000, voiceAfterEndpoint: 2700 });
  });
});
