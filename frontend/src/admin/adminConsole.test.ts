import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ADMIN_DOMAINS, categoryLabel, categoryOrder } from "./domain/adminDomains";
import { percent } from "./format";
import { MENU_GROUPS, PENDING, isConnected, pageFromHash } from "./pages/adminMenu";

const COMPONENTS = join(__dirname, "components");

describe("관리자 화면 도메인 분리", () => {
  it("공용 컴포넌트에는 PC 하드웨어 용어가 없다", () => {
    const pcTerms = /부품|CPU|GPU|그래픽카드|메인보드|파워|쿨러|pc-admin/;
    for (const file of readdirSync(COMPONENTS)) {
      const text = readFileSync(join(COMPONENTS, file), "utf8");
      expect(text, file).not.toMatch(pcTerms);
    }
  });

  it("분류 이름과 순서는 도메인 설정에서 온다", () => {
    const pc = ADMIN_DOMAINS.pc;
    expect(categoryLabel(pc, "gpu")).toBe("그래픽카드");
    expect(categoryLabel(pc, "unknown-code")).toBe("unknown-code");
    expect(categoryOrder(pc, "cpu")).toBeLessThan(categoryOrder(pc, "cooler"));
    expect(categoryOrder(pc, "unknown-code")).toBe(pc.categories.length);
  });

  it("인테리어는 서버에 있는 재고만 연결된 화면으로 연다", () => {
    const interior = ADMIN_DOMAINS.interior;
    const connected = MENU_GROUPS.flatMap((group) => group.items)
      .filter((item) => isConnected(item.id, interior))
      .map((item) => item.id);
    expect(connected).toEqual(["today", "stock"]);
  });
});

describe("관리자 메뉴", () => {
  it("해시 뒤쪽을 화면으로 읽고 모르는 값은 오늘 화면", () => {
    expect(pageFromHash("#admin-pc")).toBe("today");
    expect(pageFromHash("#admin-pc/catalog")).toBe("catalog");
    expect(pageFromHash("#inventory/stock")).toBe("stock");
    expect(pageFromHash("#admin-pc/../secret")).toBe("today");
  });

  it("연결 전 화면마다 설명이 있다", () => {
    for (const item of MENU_GROUPS.flatMap((group) => group.items)) {
      if (item.id === "today") continue;
      expect(PENDING[item.id].purpose.length, item.id).toBeGreaterThan(10);
      expect(PENDING[item.id].now.length, item.id).toBeGreaterThan(10);
    }
  });

  it("비율은 분모가 0 이면 값을 지어내지 않는다", () => {
    expect(percent(0, 0)).toBe("–");
    expect(percent(3, 3)).toBe("100%");
    expect(percent(1, 3)).toBe("33.3%");
  });
});
