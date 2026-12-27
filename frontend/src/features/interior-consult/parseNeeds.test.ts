import { describe, expect, it } from "vitest";
import { parseNeeds } from "./parseNeeds";
import type { Role } from "./types";

describe("글에서 조건 읽기", () => {
  it.each([
    ["방이 3m x 4m 예요", { width: 3000, depth: 4000 }],
    ["가로 270 세로 330 방", { width: 2700, depth: 3300 }],
    ["300*400cm", { width: 3000, depth: 4000 }],
    ["3미터 곱하기 4.2미터", { width: 3000, depth: 4200 }],
    ["방 3000mm × 4000mm", { width: 3000, depth: 4000 }],
    ["방 300×400, 침대랑 책상 80만 원 안에서", { width: 3000, depth: 4000 }],
    ["방 300x400 침대랑 책상", { width: 3000, depth: 4000 }],
    ["방 크기는 200x210이에요", { width: 2000, depth: 2100 }],
    ["침대 90x200 들어갈 방 300x400", { width: 3000, depth: 4000 }],
    ["침대 놓을 건데 300x400", { width: 3000, depth: 4000 }],
    ["300x400에 침대 놓으려고요", { width: 3000, depth: 4000 }],
    ["가로 3m 세로 4.5m", { width: 3000, depth: 4500 }],
    ["가로 3m, 세로 4.5m 입니다", { width: 3000, depth: 4500 }],
    ["가로 3미터 세로 4.5미터", { width: 3000, depth: 4500 }],
    ["가로는 3m, 세로는 4.5m예요", { width: 3000, depth: 4500 }],
    ["가로 300cm 세로 450cm", { width: 3000, depth: 4500 }],
    ["세로 4.5m 가로 3m", { width: 3000, depth: 4500 }],
    ["세로는 450 가로는 300", { width: 3000, depth: 4500 }],
  ])("방 크기: %s", (text, room) => expect(parseNeeds(text).room).toEqual(room));

  it.each([
    "침대 90x200 놓고 싶어요",
    "퀸 160x200 침대 추천해 주세요",
    "150x200 침대 사고 싶어요",
    "방에 놓을 침대 160x200 사려고요",
    "160x200짜리 퀸 침대 있어요?",
    "침대 크기는 가로 160 세로 200",
    "160x200 추천해 주세요",
    "소파 3280x2570 들어가나요",
    "방 30x40",
  ])("방으로 읽지 않는 크기: %s", (text) => expect(parseNeeds(text).room).toBeNull());

  it("이미 잰 방은 방이라고 말했을 때만 바꾼다", () => {
    expect(parseNeeds("300x400", true).room).toBeNull();
    expect(parseNeeds("방을 300x400으로 바꿔 주세요", true).room).toEqual({
      width: 3000,
      depth: 4000,
    });
  });

  it.each(["가로 3m 세로 4.5m", "가로는 3m, 세로는 4.5m예요", "세로 4.5m 가로 3m"])(
    "이미 잰 방도 가로와 세로를 짚어 말하면 바꾼다: %s",
    (text) => expect(parseNeeds(text, true).room).toEqual({ width: 3000, depth: 4500 }),
  );

  it.each([
    "소파 가로 3m 세로 2.5m",
    "침대 크기는 가로 160 세로 200",
    "침대 가로 2m 세로 2.2m",
    "가로 3m 세로 2.5m 소파 들어가나요",
    "책상 가로 120 세로 60",
  ])("이미 잰 방은 가구 크기를 말할 때 바꾸지 않는다: %s", (text) =>
    expect(parseNeeds(text, true).room).toBeNull(),
  );

  it.each([
    ["침대랑 책상 80만원 안에서", 800_000],
    ["예산은 150만 원", 1_500_000],
    ["1,200,000원까지", 1_200_000],
    ["1,200만 원", 12_000_000],
    ["30만 5천원", 305_000],
    ["30만 5000원", 305_000],
    ["1.5만 원", 15_000],
    ["50만 원에 의자 2개", 500_000],
    ["20만~30만 원", 300_000],
    ["예산을 100만 원에서 80만 원으로", 800_000],
    ["백오십만원", null],
  ])("예산: %s", (text, budget) => expect(parseNeeds(text).budget).toBe(budget));

  // 글, 살 가구, 빼는 가구, 있는 가구
  it.each<[string, Role[], Role[], Role[]]>([
    ["침대랑 책상이 필요해요", ["bed", "desk"], [], []],
    ["침대, 책상이요", ["bed", "desk"], [], []],
    ["살 가구는 침대와 소파예요", ["bed", "sofa"], [], []],
    ["침대 90x200 놓고 싶어요", ["bed"], [], []],
    ["옷장은 빼고 소파 추가해 주세요", ["sofa"], ["wardrobe"], []],
    ["침대 말고 책상 추천해 주세요", ["desk"], ["bed"], []],
    ["침대랑 책상은 빼 주세요", [], ["bed", "desk"], []],
    ["옷장 안 살래요", [], ["wardrobe"], []],
    ["옷장은 안 사요", [], ["wardrobe"], []],
    ["의자는 필요 없어요", [], ["chair"], []],
    ["침대는 이미 있고 책상만 사려고요", ["desk"], [], ["bed"]],
    ["침대랑 옷장은 있어요. 책상 추천해 주세요", ["desk"], [], ["bed", "wardrobe"]],
    ["침대가 있었으면 좋겠어요, 추천해 주세요", ["bed"], [], []],
    ["30만 원짜리 책상 추천해 줄 수 있나요?", ["desk"], [], []],
    ["침대 머리를 어디로 두면 좋을까요?", [], [], []],
    ["책상 설치비 알려 주세요", [], [], []],
    ["침대 배치를 바꿔 주세요", [], [], []],
    ["책상 앞 통로는 얼마나 필요해요?", [], [], []],
    ["창문 앞에 침대를 놓아도 되나요?", [], [], []],
    ["침대를 빼면 얼마예요?", [], [], []],
    ["침대가 너무 커요", [], [], []],
  ])("가구: %s", (text, add, remove, owned) =>
    expect(parseNeeds(text)).toMatchObject({ add, remove, owned }),
  );

  it("조건이 없는 질문에서는 아무것도 읽지 않는다", () => {
    expect(parseNeeds("배송비는 얼마예요?")).toEqual({
      room: null,
      budget: null,
      passage: null,
      add: [],
      remove: [],
      owned: [],
    });
    expect(parseNeeds("통로는 70cm 이상이면 좋겠어요").passage).toBe(700);
  });
});

it("방 입력에서 쉼표 쌍은 cm로 읽고 금액이나 가구 치수는 방에 넣지 않는다", () => {
  expect(parseNeeds("300,600").room).toEqual({ width: 3000, depth: 6000 });
  expect(parseNeeds("3000,6000mm").room).toEqual({ width: 3000, depth: 6000 });
  expect(parseNeeds("300,600원").room).toBeNull();
  expect(
    parseNeeds("300,600", false, { question: "책상 살래", reply: "책상 치수를 알려주세요" }).room,
  ).toBeNull();
});
