import { describe, expect, it } from "vitest";
import { answerFromScreen } from "./reply";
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

describe("화면 값으로 하는 답", () => {
  const state = reducer(initialState(), { type: "PICK", product: bed });
  const ask = (text: string) => answerFromScreen(text, state, judge(state));

  it("고른 가구의 합계와 배치는 바로 답한다", () => {
    expect(ask("다 해서 얼마예요?")).toContain("300,000원");
    expect(ask("배치에 막히는 곳 있어요?")).toContain("걸리는 곳이 없어요");
  });

  it("판매점이 정하는 일은 가구 합계로 답하지 않는다", () => {
    expect(ask("배송비는 얼마예요?")).toBeNull();
    expect(ask("설치도 견적에 들어가요?")).toBeNull();
  });
});
