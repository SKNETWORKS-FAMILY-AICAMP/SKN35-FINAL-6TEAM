import { describe, expect, it } from "vitest";
import { parseNeeds } from "./parseNeeds";
import { answerFromScreen, heard, settle } from "./reply";
import { initialState, judge, reducer } from "./state";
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

describe("화면 값으로 하는 답", () => {
  const state = [bed, desk].reduce(
    (current, product) => reducer(current, { type: "PICK", product }),
    initialState(),
  );
  const ask = (text: string) => answerFromScreen(text, state, judge(state));

  it("고른 가구의 합계와 배치는 바로 답한다", () => {
    expect(ask("다 해서 얼마예요?")).toContain("390,000원");
    expect(ask("배치에 막히는 곳 있어요?")).toContain("걸리는 곳이 없어요");
  });

  it("한 가구를 물으면 그 가구의 가격과 크기를 답한다", () => {
    expect(ask("침대는 얼마예요?")).toContain("침대 300,000원");
    expect(ask("침대 길이가 얼마예요?")).toContain("침대 100 × 200 × 50cm");
    expect(ask("소파는 얼마예요?")).toBeNull();
  });

  it.each(["배송비는 얼마예요?", "설치도 견적에 들어가요?"])(
    "판매점이 정하는 일은 가구 합계로 답하지 않는다: %s",
    (text) => expect(ask(text)).toBeNull(),
  );

  it.each([
    "책상 앞 통로는 얼마나 필요해요?",
    "옷장 문 여는 공간은 얼마나 비워야 하나요?",
    "창문 앞에 침대를 놓아도 되나요?",
    "막내 방인데 어떤 침대가 좋아요?",
    "침대 머리를 어디로 두면 좋을까요?",
  ])("고르는 기준은 상담 자료가 답하게 둔다: %s", (text) => expect(ask(text)).toBeNull());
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
