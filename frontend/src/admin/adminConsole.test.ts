import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ADMIN_DOMAINS, categoryLabel, categoryOrder } from "./domain/adminDomains";
import { percent } from "./format";
import {
  MENU_GROUPS,
  detailFromHash,
  isConnected,
  pageFromHash,
  pageLabel,
} from "./pages/adminMenu";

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

  it("인테리어는 서버에 있는 재고와 상품 데이터만 연결된 화면으로 연다", () => {
    const interior = ADMIN_DOMAINS.interior;
    const connected = MENU_GROUPS.flatMap((group) => group.items)
      .filter((item) => isConnected(item.id, interior))
      .map((item) => item.id);
    expect(connected).toEqual(["today", "stock", "catalog"]);
  });
});

describe("관리자 메뉴", () => {
  it("해시 뒤쪽을 화면으로 읽고 모르는 값은 오늘 화면", () => {
    expect(pageFromHash("#admin-pc")).toBe("today");
    expect(pageFromHash("#admin-pc/catalog")).toBe("catalog");
    expect(pageFromHash("#inventory/stock")).toBe("stock");
    expect(pageFromHash("#admin-pc/../secret")).toBe("today");
  });

  it("메뉴마다 이름이 있고 상담 ID 는 형식이 맞을 때만 읽는다", () => {
    for (const item of MENU_GROUPS.flatMap((group) => group.items))
      expect(pageLabel(item.id), item.id).not.toBe("");
    expect(detailFromHash("#admin-pc/consultations/00000000-0000-4000-8000-000000000001")).toBe(
      "00000000-0000-4000-8000-000000000001",
    );
    expect(detailFromHash("#admin-pc/consultations/../../x")).toBeNull();
  });

  it("PC 는 상담 기록에서 읽는 화면까지 서버에 있고, 승인함 같은 화면은 연결 전이다", () => {
    const pc = ADMIN_DOMAINS.pc;
    expect(isConnected("runs", pc)).toBe(true);
    expect(isConnected("handoffs", pc)).toBe(true);
    expect(isConnected("approvals", pc)).toBe(false);
    expect(isConnected("policy", pc)).toBe(false);
  });

  it("비율은 분모가 0 이면 값을 지어내지 않는다", () => {
    expect(percent(0, 0)).toBe("–");
    expect(percent(3, 3)).toBe("100%");
    expect(percent(1, 3)).toBe("33.3%");
  });
});
