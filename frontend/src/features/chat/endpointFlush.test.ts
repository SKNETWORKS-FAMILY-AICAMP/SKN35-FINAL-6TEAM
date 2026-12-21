import { describe, expect, it } from "vitest";
import {
  FLUSH_DELAY_MS,
  STALE_VOICE_MS,
  STALL_MS,
  planFlush,
  type FlushInput,
} from "./endpointFlush";
import { endpointDelayB } from "./endpointPolicy";

function input(overrides: Partial<FlushInput>): FlushInput {
  return {
    text: "그래픽카드 추천해 주세요",
    textSince: 1000,
    textAt: 1800,
    speaking: false,
    speakingSince: null,
    voiceEnd: 2000,
    lastLoud: 1975,
    context: { listening: true },
    ...overrides,
  };
}

const plan = (overrides: Partial<FlushInput>) => planFlush(input(overrides), endpointDelayB);

describe("말 끝 판정 B4: 받아쓰기를 일찍 확정할 때", () => {
  it("끝맺은 말은 목소리 끝에서 정한 시간 뒤에 멈춘다", () => {
    expect(plan({})).toEqual({
      at: 2000 + (FLUSH_DELAY_MS.final ?? 0),
      trigger: "voice",
      decision: { rule: "final", delayMs: FLUSH_DELAY_MS.final },
    });
  });

  it("규칙마다 기다림이 다르고, 질문 뒤의 짧은 답이 가장 짧다", () => {
    const answer = plan({ text: "네", context: { listening: true, askedQuestion: true } });
    const short = plan({ text: "네" });
    const fallback = plan({ text: "RTX 4070 노트북" });
    expect(answer?.decision.rule).toBe("answer");
    expect(short?.decision.rule).toBe("short");
    expect(fallback?.decision.rule).toBe("default");
    expect(answer!.at).toBeLessThan(plan({})!.at);
    expect(plan({})!.at).toBeLessThan(short!.at);
    expect(short!.at).toBeLessThan(fallback!.at);
  });

  it("이어질 조짐(조사, 연결어미, 채움말)이면 일찍 멈추지 않는다", () => {
    for (const text of [
      "노트북을",
      "게임도 하는데",
      "그래서",
      "음",
      "그런데",
      "게임용으로 쓸 건데",
    ])
      expect(plan({ text })).toBeNull();
  });

  it("받아쓴 글이 없거나 감지기가 목소리 끝을 모르면 멈추지 않는다", () => {
    expect(plan({ text: "  " })).toBeNull();
    expect(plan({ voiceEnd: null })).toBeNull();
  });

  it("지금 글보다 한참 전에 끝난 목소리는 이 말의 끝으로 보지 않는다", () => {
    expect(plan({ textSince: 5000, textAt: 5200, voiceEnd: 5000 - STALE_VOICE_MS - 1 })).toBeNull();
    // 짧은 말은 목소리가 끝난 뒤에 글이 처음 생기기도 합니다.
    expect(plan({ textSince: 2400, textAt: 2400, voiceEnd: 2000 })?.trigger).toBe("voice");
  });

  it("목소리 끝 뒤에 큰 소리가 나면 그 뒤로 미루되 상한을 넘기지 않는다", () => {
    const delay = FLUSH_DELAY_MS.final ?? 0;
    expect(plan({ lastLoud: 2300 })?.at).toBe(2300 + delay);
    expect(plan({ lastLoud: 3500 })?.at).toBe(2000 + Math.max(delay, STALL_MS));
  });

  it("글이 생긴 뒤에 다시 말하기 시작했으면 주변 소리 상한을 그때부터 잰다", () => {
    expect(plan({ speaking: true, speakingSince: 2600 })?.at).toBe(2600 + STALL_MS);
    // 소리가 글보다 먼저 시작돼 이어지면(주변 말소리) 글이 멈춘 때부터 잽니다.
    expect(plan({ speaking: true, speakingSince: 500, voiceEnd: null })?.at).toBe(1800 + STALL_MS);
  });

  it("감지기가 목소리라고 하는데 글이 멈췄으면 주변 소리 상한으로 판정한다", () => {
    expect(plan({ speaking: true, voiceEnd: null })).toEqual({
      at: 1800 + STALL_MS,
      trigger: "stall",
      decision: { rule: "final", delayMs: STALL_MS },
    });
    // 이어질 조짐이면 소리가 이어지는 동안에도 기다립니다.
    expect(plan({ speaking: true, text: "노트북을" })).toBeNull();
  });
});
