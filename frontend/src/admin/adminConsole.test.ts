import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ADMIN_DOMAINS, categoryLabel, categoryOrder } from "./domain/adminDomains";
import { josa, percent } from "./format";
import { INTERIOR_STORE } from "./preview/interiorData";
import { PC_STORE } from "./preview/pcData";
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

describe("업종마다 다른 말", () => {
  it("화면 파일에는 조립비처럼 한 업종의 말을 적지 않는다", () => {
    const pages = join(__dirname, "pages");
    for (const file of readdirSync(pages))
      expect(readFileSync(join(pages, file), "utf8"), file).not.toMatch(/조립비|설치비|그래픽카드/);
    expect(ADMIN_DOMAINS.pc.terms.assemblyFee).toBe("조립비");
    expect(ADMIN_DOMAINS.interior.terms.assemblyFee).toBe("설치비");
  });

  it("가구 업무팀은 글을 만드는 AI 로 적지 않는다", () => {
    const teams = Object.values(ADMIN_DOMAINS.interior.teams);
    expect(teams).toHaveLength(4);
    expect(teams.filter((team) => team.actor === "ai")).toEqual([]);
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

  it("조사는 앞말 받침을 따른다", () => {
    expect(josa("책상 5개 발주", "을", "를")).toBe("책상 5개 발주를");
    expect(josa("사다리차 비용 매장 부담 요청", "을", "를")).toBe("사다리차 비용 매장 부담 요청을");
    expect(josa("분류됨", "으로", "로")).toBe("분류됨으로");
    expect(josa("완료", "으로", "로")).toBe("완료로");
    expect(josa("서울", "으로", "로")).toBe("서울로");
  });

  it("비율은 분모가 0 이면 값을 지어내지 않는다", () => {
    expect(percent(0, 0)).toBe("–");
    expect(percent(3, 3)).toBe("100%");
    expect(percent(1, 3)).toBe("33.3%");
  });
});

describe("화면 견본의 숫자", () => {
  it.each([
    ["pc", PC_STORE],
    ["interior", INTERIOR_STORE],
  ] as const)("%s: 상담, 견적, 재고, 통계가 서로 맞는다", (domain, store) => {
    const codes = ADMIN_DOMAINS[domain].categories.map((item) => item.code);
    const quotes = store.sessions.flatMap((session) => session.quotes);
    const now = new Map<string, number | null>();
    for (const item of quotes.flatMap((quote) => quote.items)) {
      expect(store.stock.find((row) => row.name === item.part_name_snapshot)?.part_id).toBe(
        String(item.part_id),
      );
      expect(codes).toContain(item.category);
      // 같은 상품의 지금 가격은 어느 견적에서 봐도 같다.
      const name = item.part_name_snapshot!;
      const price = now.get(name) ?? item.current_price ?? null;
      expect(item.current_price).toBe(price);
      now.set(name, price);
    }
    for (const quote of quotes) {
      const sum = quote.items.reduce((total, item) => total + item.unit_price! * item.quantity!, 0);
      expect(quote.total_amount === sum).toBe(quote.validation.status !== "FAIL");
    }
    for (const order of store.purchaseOrders)
      if (now.get(order.item.name)) expect(order.reference_price).toBe(now.get(order.item.name));
    const started = new Map(
      store.sessions.map((session) => [session.session_id, session.created_at]),
    );
    for (const issue of store.issues)
      expect(issue.created_at >= started.get(issue.session_id)!).toBe(true);
    for (const { related, created_at } of store.approvals)
      if (related.session_id) expect(created_at >= started.get(related.session_id)!).toBe(true);

    const health = store.catalogHealth() as { categories: { category: string }[] };
    const stocked = health.categories.map((row) => row.category);
    for (const period of ["day", "week", "month"] as const) {
      const sales = store.sales(period);
      const sum = (rows: { amount: number }[]) =>
        rows.reduce((total, row) => total + row.amount, 0);
      expect(sum(sales.series)).toBe(sales.kpis.amount);
      expect(sum(sales.by_category)).toBe(sales.kpis.amount);
      expect(sales.series.every((row) => row.amount >= 0)).toBe(true);
      expect(sales.by_category.every((row) => stocked.includes(row.category))).toBe(true);
    }
    const week = store.sales("day").series.slice(-7);
    expect(week.reduce((total, row) => total + row.count, 0)).toBe(store.feedback.confirmed);
    expect(week.at(-1)!.count).toBe(quotes.filter((quote) => quote.status === "CONFIRMED").length);
  });
});
