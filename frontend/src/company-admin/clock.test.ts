// 이슈 #199: 관리자 PC의 시계·시간대를 바꿔도 화면의 표시 시각이 따라 움직이면 안 된다.
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  kst,
  noteServerTime,
  now,
  nowMs,
  resetServerTime,
  serverTimeKnown,
  untilText,
} from "./clock";
import { when } from "./format";

afterEach(() => {
  resetServerTime();
  vi.useRealTimers();
});

const headers = (date: string | null) => new Headers(date === null ? {} : { date });

describe("서버 시계 맞추기", () => {
  it("Date 헤더를 받으면 그 시각을 지금으로 삼는다", () => {
    vi.useFakeTimers();
    // PC 시계가 2시간 빠르게 맞춰져 있는 상황
    vi.setSystemTime(new Date("2026-12-27T12:00:00Z"));
    noteServerTime(headers("Sun, 27 Dec 2026 10:00:00 GMT"));

    expect(serverTimeKnown()).toBe(true);
    // 서버 기준 10:00:00.5 (헤더가 초 단위라 0.5초를 더한다)
    expect(nowMs()).toBe(Date.parse("2026-12-27T10:00:00.500Z"));
    expect(now().toISOString()).toBe("2026-12-27T10:00:00.500Z");
  });

  it("헤더가 없거나 읽을 수 없으면 PC 시계를 그대로 쓴다", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-27T12:00:00Z"));

    noteServerTime(headers(null));
    expect(serverTimeKnown()).toBe(false);
    expect(nowMs()).toBe(Date.parse("2026-12-27T12:00:00Z"));

    // 헤더 값에는 한글을 넣을 수 없어 날짜가 아닌 영문으로 시험한다
    noteServerTime(headers("not a date"));
    expect(serverTimeKnown()).toBe(false);
    expect(nowMs()).toBe(Date.parse("2026-12-27T12:00:00Z"));
  });
});

describe("상대 시각 표시", () => {
  it("PC 시계를 앞으로 돌려도 서버 기준이라 '방금'이 유지된다", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-27T10:00:00Z"));
    noteServerTime(headers("Sun, 27 Dec 2026 10:00:00 GMT"));

    const justNow = "2026-12-27T09:59:40Z";
    expect(when(justNow)).toBe("방금");

    // 사용자가 PC 시계를 5시간 앞으로 돌린다. 서버와의 차이를 알고 있으므로 표시는 그대로다.
    vi.setSystemTime(new Date("2026-12-27T15:00:00Z"));
    expect(when(justNow)).toBe("방금");
  });

  it("서버 시각을 모르면 PC 시계로 셈한다", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-27T10:30:00Z"));
    expect(when("2026-12-27T10:00:00Z")).toBe("30분 전");
  });
});

describe("한국 시간 고정", () => {
  const iso = "2026-12-27T15:30:00Z"; // 한국 시간 2026-12-28 00:30

  it("지난 날짜는 PC 시간대와 상관없이 한국 시간으로 적는다", () => {
    // 하루가 지난 뒤에 보는 상황으로 맞춘다 (그래야 "방금"이 아니라 날짜가 나온다)
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-29T00:00:00Z"));

    expect(when(iso)).toContain("12월 28일");
    expect(when(iso)).toContain("00:30");
  });

  it("정지 해제 시각도 한국 시간으로 적는다", () => {
    expect(untilText.format(new Date(iso))).toContain("2026");
    expect(untilText.format(new Date(iso))).toContain("12. 28.");
  });

  it("kst 포맷터는 timeZone 을 Asia/Seoul 로 고정한다", () => {
    expect(kst({ hour: "2-digit", minute: "2-digit" }).resolvedOptions().timeZone).toBe(
      "Asia/Seoul",
    );
    expect(untilText.resolvedOptions().timeZone).toBe("Asia/Seoul");
  });
});
