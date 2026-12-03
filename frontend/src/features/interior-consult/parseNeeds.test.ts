import { describe, expect, it } from "vitest";
import { parseNeeds } from "./parseNeeds";

describe("글에서 조건 읽기", () => {
  it.each([
    ["방이 3m x 4m 예요", { width: 3000, depth: 4000 }],
    ["가로 270 세로 330 방", { width: 2700, depth: 3300 }],
    ["300*400cm", { width: 3000, depth: 4000 }],
    ["3미터 곱하기 4.2미터", { width: 3000, depth: 4200 }],
    ["방 3000mm × 4000mm", { width: 3000, depth: 4000 }],
  ])("방 크기: %s", (text, room) => expect(parseNeeds(text).room).toEqual(room));

  it.each([
    ["침대랑 책상 80만원 안에서", 800_000],
    ["예산은 150만 원", 1_500_000],
    ["1,200,000원까지", 1_200_000],
    ["백오십만원", null],
  ])("예산: %s", (text, budget) => expect(parseNeeds(text).budget).toBe(budget));

  it("살 가구를 찾고 빼 달라는 가구는 뺀다", () => {
    expect(parseNeeds("침대랑 책상이 필요해요").add).toEqual(["bed", "desk"]);
    const changed = parseNeeds("옷장은 빼고 소파 추가해 주세요");
    expect(changed.add).toEqual(["sofa"]);
    expect(changed.remove).toEqual(["wardrobe"]);
  });

  it("묻기만 한 가구는 살 가구로 옮기지 않는다", () => {
    expect(parseNeeds("침대 머리를 어디로 두면 좋을까요?").add).toEqual([]);
    expect(parseNeeds("30만 원짜리 책상 추천해 줄 수 있나요?").add).toEqual(["desk"]);
  });

  it("조건이 없는 질문에서는 아무것도 읽지 않는다", () => {
    expect(parseNeeds("배송비는 얼마예요?")).toEqual({
      room: null,
      budget: null,
      passage: null,
      add: [],
      remove: [],
    });
    expect(parseNeeds("통로는 70cm 이상이면 좋겠어요").passage).toBe(700);
  });

  it("가구 크기나 말이 안 되는 크기를 방으로 읽지 않는다", () => {
    expect(parseNeeds("침대 90x200 놓고 싶어요").room).toBeNull();
    expect(parseNeeds("방 30x40").room).toBeNull();
  });
});
