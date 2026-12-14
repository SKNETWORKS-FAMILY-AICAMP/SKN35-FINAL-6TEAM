import { describe, expect, it } from "vitest";
import { measureFit } from "./candidates";
import { parseNeeds } from "./parseNeeds";
import snapshot from "./data/interiorSnapshot.json";
import {
  canOpen,
  initialState,
  judge,
  quoteOf,
  recommendedQuote,
  reducer,
  type ConsultAction,
  type ConsultState,
} from "./state";
import type { Product } from "./types";

const products = snapshot as Product[];
const product = (sku: string) => products.find((item) => item.sku === sku)!;
const run = (actions: ConsultAction[], from: ConsultState = initialState()) =>
  actions.reduce(reducer, from);

const ready: ConsultAction[] = [
  { type: "ROOM", size: { width: 3000, depth: 4000 } },
  { type: "BUY", role: "bed", on: true },
  { type: "BUY", role: "desk", on: true },
  { type: "BUDGET", budget: 800_000 },
];

describe("가구 상담 상태", () => {
  it("방 크기와 살 가구가 있어야 가구 단계가 열린다", () => {
    const start = initialState();
    expect(canOpen(start, "pick")).toBe(false);
    expect(reducer(start, { type: "GO", step: "pick" }).step).toBe("room");
    expect(canOpen(run(ready.slice(0, 1)), "pick")).toBe(false);
    expect(run([...ready, { type: "GO", step: "pick" }]).step).toBe("pick");
  });

  it("고른 상품이 걸리지 않는 자리에 놓이고 합계가 맞는다", () => {
    const state = run([
      ...ready,
      { type: "PICK", product: product("00228705") },
      { type: "PICK", product: product("19621919") },
    ]);
    expect(state.items.map((item) => item.role)).toEqual(["bed", "desk"]);
    expect(judge(state).blocked).toBe(false);
    expect(quoteOf(state)).toMatchObject({ total: 397_677 + 147_609, missing: [] });
    expect(quoteOf(state).left).toBe(800_000 - 397_677 - 147_609);
  });

  it("자리를 잡은 뒤 같은 종류를 바꾸면 그 자리를 지킨다", () => {
    const first = run([...ready, { type: "PICK", product: product("00228705") }]);
    const moved = { ...first.items[0], x: 2100, y: 1000 };
    const next = run(
      [
        { type: "MOVE", item: moved },
        { type: "PICK", product: product("00595086") },
      ],
      first,
    );
    expect(next.items[0]).toMatchObject({ x: 2100, y: 1000, sku: "00595086" });
  });

  it("방을 줄이면 가구와 문이 방 안으로 들어온다", () => {
    const state = run([
      ...ready,
      { type: "PICK", product: product("00228705") },
      {
        type: "MOVE",
        item: {
          ...run([...ready, { type: "PICK", product: product("00228705") }]).items[0],
          x: 2130,
          y: 1950,
          turn: 0,
        },
      },
      { type: "OPENING", id: "door", change: { offset: 2200 } },
      { type: "ROOM", size: { width: 2400, depth: 3000 } },
    ]);
    expect(state.items[0].x + state.items[0].width).toBeLessThanOrEqual(2400);
    expect(state.items[0].y + state.items[0].depth).toBeLessThanOrEqual(3000);
    const door = state.room.openings.find((opening) => opening.id === "door")!;
    expect(door.offset + door.width).toBeLessThanOrEqual(2400);
  });

  it("확정한 뒤 무엇이든 바꾸면 확정이 풀린다", () => {
    const confirmed = run([
      ...ready,
      { type: "PICK", product: product("00228705") },
      { type: "CONFIRM", quoteId: "fixture", at: "2026-12-03T10:00:00Z" },
    ]);
    expect(confirmed.confirmedAt).not.toBeNull();
    expect(reducer(confirmed, { type: "BUDGET", budget: 1 }).confirmedAt).toBeNull();
    expect(reducer(confirmed, { type: "GO", step: "quote" }).confirmedAt).not.toBeNull();
  });

  it("자동 배치한 구성을 확인한 뒤 이전 배치로 돌려도 확정이 풀린다", () => {
    const picked = run([...ready, { type: "PICK", product: product("00228705") }]);
    const confirmed = run(
      [
        { type: "AUTO", items: picked.items.map((item) => ({ ...item, x: 2000 })) },
        { type: "CONFIRM", quoteId: "fixture", at: "2026-12-03T10:00:00Z" },
      ],
      picked,
    );
    const undone = reducer(confirmed, { type: "UNDO_AUTO" });
    expect(undone.items).toEqual(picked.items);
    expect(undone.confirmedAt).toBeNull();
  });

  it("크기가 같아도 문 여는 방식이 다르면 따로 잰다", () => {
    // 옷장 앞 문 여는 자리만큼만 모자란 방이다.
    const closet = (sku: string, product_type: string): Product => ({
      ...product("00228705"),
      sku,
      product_type,
      role: "wardrobe",
      width_mm: 1500,
      depth_mm: 600,
      height_mm: 2000,
    });
    const tight: ConsultState = {
      ...initialState(),
      room: { width: 1600, depth: 1000, height: 2300, openings: [] },
    };
    const swing = closet("swing", "Wardrobe");
    const slide = closet("slide", "Wardrobe with sliding doors");
    const fits = (list: Product[]) =>
      Object.fromEntries(measureFit(tight, list).map((item) => [item.product.sku, item.fit]));
    expect(fits([swing, slide])).toEqual({ swing: "blocked", slide: "fits" });
    expect(fits([slide, swing])).toEqual({ swing: "blocked", slide: "fits" });
  });

  it("글에서 읽은 조건을 칸에 옮긴다", () => {
    const state = reducer(initialState(), {
      type: "NEEDS",
      needs: parseNeeds("방은 2.7m x 3.3m 이고 침대랑 책상 90만원 안에서 보고 싶어요"),
    });
    expect(state).toMatchObject({ measured: true, budget: 900_000, buy: ["bed", "desk"] });
    expect(state.room).toMatchObject({ width: 2700, depth: 3300 });
  });

  it("이미 있는 가구는 놓지만 견적에는 넣지 않는다", () => {
    const state = run([
      ...ready,
      { type: "OWN", role: "wardrobe", size: { width: 1000, depth: 600, height: 2000 } },
    ]);
    expect(state.items.map((item) => item.label)).toEqual(["옷장(있는 것)"]);
    expect(quoteOf(state).lines).toEqual([]);
    expect(reducer(state, { type: "BUY", role: "wardrobe", on: true }).items).toEqual([]);
  });
});

it("예시 상품은 크기·가격·출처가 모두 있다", () => {
  expect(products.length).toBeGreaterThan(60);
  for (const item of products) {
    expect(item.width_mm! > 0 && item.depth_mm! > 0 && item.height_mm! > 0).toBe(true);
    expect(item.price).toBeGreaterThan(0);
    expect(item.source_url).toMatch(/^https:\/\/www\.ikea\.com\//);
  }
});

it("추천을 수락해도 근거가 빠지거나 가격이 바뀐 구성은 한 품목도 담지 않는다", () => {
  const state = run(ready);
  const parts = ["00228705", "19621919"].map((sku) => ({ ...product(sku), stock: 1 }));
  const sources = parts.map((p) => ({ url: p.source_url, title: p.name }));
  expect(
    recommendedQuote(
      state,
      parts.map((p) => [p]),
      sources,
      parts,
    ),
  ).toMatchObject({ step: "quote" });
  expect(
    typeof recommendedQuote(
      state,
      parts.map((p) => [p]),
      sources.slice(0, 1),
      parts,
    ),
  ).toBe("string");
  expect(
    typeof recommendedQuote(
      state,
      parts.map((p) => [{ ...p, price: p.price + 1 }]),
      sources,
      parts,
    ),
  ).toBe("string");
  expect(state.picks).toEqual({});
});
