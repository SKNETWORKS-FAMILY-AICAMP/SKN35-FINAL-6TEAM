import { describe, expect, it } from "vitest";
import { parseNeeds } from "./parseNeeds";
import { screenContext, heard, settle } from "./reply";
import { initialState, reducer } from "./state";
import type { Product } from "./types";

const bed: Product = {
  sku: "b1",
  role: "bed",
  name: "가상 침대",
  product_type: "Bed frame",
  color: "white",
  price: 300_000,
  width_mm: 1000,
  depth_mm: 2000,
  height_mm: 500,
  image_url: null,
  source_url: null,
};
const desk: Product = {
  ...bed,
  sku: "d1",
  role: "desk",
  price: 90_000,
  width_mm: 1200,
  depth_mm: 600,
};

describe("상담 모델에 전달하는 화면 조건", () => {
  it("실측하지 않은 방과 선택하지 않은 가구를 구분한다", () => {
    const context = screenContext(initialState());
    expect(context.room_mm).toBeNull();
    expect(context.budget_krw).toBeNull();
    expect(context.selected).toEqual([]);
  });

  it("선택한 상품과 금액, 치수를 보낸다", () => {
    const state = [bed, desk].reduce(
      (current, product) => reducer(current, { type: "PICK", product }),
      initialState(),
    );
    const context = screenContext(state);
    expect(context.subtotal_krw).toBe(390_000);
    expect(context.selected[0]).toMatchObject({
      role: "bed",
      price_krw: 300_000,
      size_mm: [1000, 2000, 500],
    });
    expect(context.selected[1].role).toBe("desk");
  });
});

describe("칸에 옮긴 것만 옮겼다고 한다", () => {
  const size = { width: 1000, depth: 2000, height: 500 };
  const owning = reducer(initialState(), { type: "OWN", role: "bed", size });
  const say = (text: string, state = owning) => {
    const { needs, notes } = settle(parseNeeds(text, state.measured), state);
    return { text: heard(needs), notes, next: reducer(state, { type: "NEEDS", needs }) };
  };

  it("집에 있는 가구는 살 가구로 바꾸지 않고 이유를 적는다", () => {
    const said = say("침대랑 책상 추천해 주세요");
    expect(said.text).toContain("살 가구 책상");
    expect(said.text).not.toContain("침대");
    expect(said.notes[0]).toContain("침대는 이미 있는 가구로 적혀 있어요");
    expect(said.next.buy).toEqual(["desk"]);
  });

  it("이미 살 가구에 있으면 어디서 고르는지 알린다", () => {
    const buying = reducer(initialState(), { type: "BUY", role: "bed", on: true });
    const said = say("퀸 160x200 침대 추천해 주세요", buying);
    expect(said.text).toBeNull();
    expect(said.notes[0]).toContain("침대는 이미 살 가구에 있어요");
    expect(said.next.room).toEqual(buying.room);
  });

  it("빼 달라고 하면 집에 있는 가구도 방에서 뺀다", () => {
    const said = say("침대는 빼 주세요");
    expect(said.text).toContain("빼는 가구 침대");
    expect(said.next.items).toEqual([]);
    expect(say("옷장은 빼 주세요")).toMatchObject({
      text: null,
      notes: ["옷장은 지금 목록에 없어요."],
    });
  });

  it("이미 있다고 하면 살 가구에서 빼고 크기를 묻는다", () => {
    const buying = reducer(initialState(), { type: "BUY", role: "bed", on: true });
    const said = say("침대는 이미 있고 책상만 사려고요", buying);
    expect(said.next.buy).toEqual(["desk"]);
    expect(said.notes[0]).toContain("크기와 함께");
  });
});
