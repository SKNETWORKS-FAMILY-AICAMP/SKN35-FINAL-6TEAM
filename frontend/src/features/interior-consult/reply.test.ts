import { describe, expect, it } from "vitest";
import { parseNeeds } from "./parseNeeds";
import { screenContext, heard, restoreSurvey, settle } from "./reply";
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

it("이전 상담에서 빠진 치수와 보유 가구를 복원하고 직접 입력한 예산을 보존한다", () => {
  const state = { ...initialState(), budget: 4500000 };
  const messages = [
    { role: "user", content: "방크기는 600,700 정도 되고 책상이랑 의자는 집에 있어." },
    { role: "assistant", content: "단위가 무엇인지 알려 주세요(600×700 mm인지, cm인지)." },
    {
      role: "user",
      content: "당연히 cm지. 그리고 난 침대, 옷장, 소파를 사고 싶어. 예산은 500만원.",
    },
    {
      role: "assistant",
      content: "세 가구를 추천해요.",
      sources: [{ title: "가상 침대", url: null }],
    },
  ] as const;
  const history = {
    memory: null,
    messages: messages.map((m, id) => ({
      ...m,
      id,
      created_at: "2026-12-09T01:00:00Z",
      sources: "sources" in m ? [...m.sources] : [],
    })),
  };
  const result = restoreSurvey(state, history);
  expect(result).toMatchObject({
    room: { width: 6000, depth: 7000 },
    measured: true,
    own: { desk: {}, chair: {} },
    items: [],
    buy: ["bed", "wardrobe", "sofa"],
    budget: 4500000,
    recommendedSources: [{ title: "가상 침대" }],
  });
  expect(restoreSurvey(result, history)).toBe(result);
});

it("상담 답변을 기다리는 동안 직접 수정한 방과 예산에는 이전 응답을 적용하지 않는다", () => {
  const sent = initialState();
  const edited = reducer(reducer(sent, { type: "ROOM", size: { width: 4000, depth: 5000 } }), {
    type: "BUDGET",
    budget: 500000,
  });
  const result = reducer(edited, {
    type: "ANSWER",
    sent,
    previous: null,
    answer: {
      kind: "quote",
      text: "가상 견적",
      sources: [{ title: "가상 침대", url: null }],
      memory: {
        requirements: { active: true, room_mm: [6000, 7000] },
        basket: { active: true, pending_constraint: false, budget: 900000, categories: [] },
      },
    },
  });
  expect(result).toMatchObject({
    room: { width: 4000, depth: 5000 },
    budget: 500000,
    recommendedSources: [],
  });
});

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
    const { needs, notes } = settle(parseNeeds(text, state.measured, undefined, state.own), state);
    return { text: heard(needs), notes, next: reducer(state, { type: "NEEDS", needs }) };
  };

  const survey = say(
    "방은 320×400cm이고 예산 50만원으로 침대랑 책상을 맞춰줘.",
    initialState(),
  ).next;

  it.each([
    "배송비가 3만 원이면 예산 안에 들어?",
    "설치비가 5만 원 더 붙어도 돼?",
    "책상 가격이 20만 원이면 얼마 남지?",
    "예산을 10만 원 줄이면 어때?",
    "예산을 10만 원 줄이지 마",
  ])("금액 문의나 가정은 기존 조건을 유지한다: %s", (question) => {
    const result = say(question, survey);
    expect(result.next).toBe(survey);
    expect(result.text).toBeNull();
    expect(screenContext(result.next).budget_krw).toBe(500_000);
  });

  it.each([
    ["예산을 10만 원 줄여줘.", 400_000],
    ["예산을 10만 원으로 줄여줘.", 100_000],
    ["예산을 30,000원 더 늘려줘", 530_000],
    ["예산을 3만 5천 원만큼 낮춰 줘", 465_000],
    ["예산을 50만 원에서 35만 원으로 바꿔줘", 350_000],
    ["배송비는 3만 원이고 전체 예산은 60만 원이야", 600_000],
    ["예산을 60만 원 줄여줘", 500_000],
  ] as const)("증감과 새 한도를 구별한다: %s", (question, budget) => {
    expect(screenContext(say(question, survey).next)).toMatchObject({
      budget_krw: budget,
      room_mm: [3200, 4000],
      wanted: ["bed", "desk"],
    });
  });

  it("현재 예산 없이 증감액만 주면 새 예산을 만들지 않는다", () => {
    expect(say("예산을 10만 원 줄여줘.", initialState()).next.budget).toBeNull();
  });

  it("복원 시에도 예산 변경과 보유 가구는 반영하고 가격 질문은 건너뛴다", () => {
    const messages = [
      "침대와 책상 예산은 50만 원",
      "침대는 이미 있어. 예산을 10만 원 줄여줘.",
      "책상 가격이 20만 원이면 얼마 남지?",
    ].map((content, id) => ({
      role: "user" as const,
      content,
      id,
      created_at: "2026-12-09T01:00:00Z",
      sources: [],
    }));
    expect(restoreSurvey(initialState(), { messages, memory: null })).toMatchObject({
      budget: 400_000,
      buy: ["desk"],
      own: { bed: {} },
    });
  });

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
    expect(said.notes[0]).toContain("너비×깊이×높이");
  });

  it("대화에서 보유 가구 치수를 배치에 반영하고 구매 후보나 가정의 치수는 보존하지 않는다", () => {
    const survey = say("책상이랑 의자는 집에 있어요").next;
    const measured = say("책상은 120×60×75cm, 의자는 45 곱하기 45 곱하기 85cm야", survey);
    expect(measured.next.own.desk).toEqual({ width: 1200, depth: 600, height: 750 });
    expect(measured.next.own.chair).toEqual({ width: 450, depth: 450, height: 850 });
    expect(measured.next.items).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ role: "desk", height: 750 }),
        expect.objectContaining({ role: "chair", height: 850 }),
      ]),
    );
    for (const text of [
      "의자가 65×55×85cm면 어때?",
      "의자 65x55x85cm를 추천해줘",
      "의자 0x50x50cm",
    ]) {
      expect(say(text, measured.next).next.own).toEqual(measured.next.own);
    }
    const together = say("책상 120×60×75cm가 집에 있어요", initialState());
    expect(together.next.own.desk).toEqual(measured.next.own.desk);
    expect(together.next.room).toEqual(initialState().room);
  });
});
