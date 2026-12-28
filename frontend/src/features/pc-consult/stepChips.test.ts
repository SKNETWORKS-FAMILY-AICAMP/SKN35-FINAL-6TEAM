import { describe, expect, it } from "vitest";
import { chipHint, chipMode } from "./stepChips";

const selection = { screen: "selection", stale: false } as const;

describe("부품 단계 칩", () => {
  it("지금 단계는 막혀 있어도 current 로 본다", () => {
    expect(chipMode({ here: true, disabled: false, selected: false })).toBe("current");
    expect(chipMode({ here: true, disabled: true, selected: true })).toBe("current");
  });

  it("고른 부품이고 누를 수 있으면 done, 아직 안 골랐으면 open 이다", () => {
    expect(chipMode({ here: false, disabled: false, selected: true })).toBe("done");
    expect(chipMode({ here: false, disabled: false, selected: false })).toBe("open");
  });

  it("누를 수 없으면 고른 것은 busy, 못 고른 것은 locked 이다", () => {
    expect(chipMode({ here: false, disabled: true, selected: true })).toBe("busy");
    expect(chipMode({ here: false, disabled: true, selected: false })).toBe("locked");
  });

  it("돌아갈 수 있는 칩은 다시 고를 수 있다고 알려 준다", () => {
    expect(chipHint("done", "CPU", selection)).toBe("CPU 단계로 돌아가 다시 고를 수 있어요.");
  });

  it("다시 확인이 필요한 칩은 그 이유를 말한다", () => {
    expect(chipHint("done", "그래픽카드", { screen: "selection", stale: true })).toContain(
      "다시 확인이 필요해요",
    );
  });

  it("부품을 고르는 화면에서 못 누르는 칩은 왜인지 말한다", () => {
    expect(chipHint("locked", "메인보드", selection)).toBe("앞 부품을 먼저 고르면 열려요.");
    expect(chipHint("busy", "CPU", selection)).toBe("지금은 다른 작업 중이라 누를 수 없어요.");
  });

  it("견적 화면에서 못 누르는 칩은 변경 요청 길을 알려 준다", () => {
    const quote = { screen: "quote", stale: false } as const;
    expect(chipHint("busy", "CPU", quote)).toContain("변경 요청");
    expect(chipHint("locked", "CPU", quote)).toContain("변경 요청");
  });

  it("그 밖의 화면에서는 지금 누를 수 없다고만 말한다", () => {
    const other = { screen: "other", stale: false } as const;
    expect(chipHint("busy", "CPU", other)).toBe("지금 화면에서는 누를 수 없어요.");
    expect(chipHint("locked", "CPU", other)).toBe("지금 화면에서는 누를 수 없어요.");
  });

  it("지금 단계와 열린 단계의 설명", () => {
    expect(chipHint("current", "램", selection)).toBe("지금 고르는 램 단계예요.");
    expect(chipHint("open", "램", selection)).toBe("램 단계로 가기");
  });
});
