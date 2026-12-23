import { describe, expect, it } from "vitest";
import { appendConsultTransition, initialConsultChatState, screenTurn } from "./consultTranscript";
import { fixtureParts } from "./fixtures/demoSnapshot.fixture";
import { demoQuoteAnswer, partRevisit, revisitMove, UPGRADE_NOTE } from "./partRevisit";
import { categoryBudget, consultReducer, initialConsultState, type ConsultState } from "./state";
import { designRevision } from "./designRevision";
import type { Candidate, Category, ConsultPlan, Part, Quote, SelectionMap } from "./types";

describe("partRevisit 말 읽기", () => {
  it.each<[string, Category]>([
    // 팀원이 시험에서 쓴 말
    ["CPU를 바꾸고 싶어", "cpu"],
    ["씨피유 다시 골라줘", "cpu"],
    // 부품 이름을 부르는 여러 방식
    ["시피유를 다시 골라 주세요.", "cpu"],
    ["프로세서를 바꿀래요", "cpu"],
    ["메인보드 다시 선택할래", "motherboard"],
    ["보드 바꿔 줘", "motherboard"],
    ["램 다시 고를게요", "ram"],
    ["메모리를 다른 걸로 바꿔 주세요", "ram"],
    ["그래픽 카드 다른 걸로", "gpu"],
    ["글카 바꿔줘", "gpu"],
    ["지피유 바꾸자", "gpu"],
    ["SSD 다시 보여줘", "storage"],
    ["저장장치 교체하고 싶습니다", "storage"],
    ["하드디스크 변경해 주세요", "storage"],
    ["CPU 쿨러 바꿔 줄래?", "cooler"],
    ["케이스 쿨러를 바꾸고 싶어요", "cooler"],
    ["파워 서플라이 다시 골라 볼래", "psu"],
    ["케이스 바꿔줘", "case"],
    // 부탁하는 여러 방식
    ["다른 CPU 보여 줘", "cpu"],
    ["다른 CPU로 할래", "cpu"],
    ["CPU 다른 걸로 해 주세요", "cpu"],
    ["아까 고른 CPU 바꾸고 싶은데요", "cpu"],
    ["음 저기 CPU를 좀 바꿔도 돼요?", "cpu"],
    ["CPU 바꿀 수 있어?", "cpu"],
    ["CPU로 돌아가 줘", "cpu"],
    ["CPU 선택으로 돌아가고 싶어", "cpu"],
    ["CPU 바꾸고 싶은데 어떻게 해야 돼?", "cpu"],
    ["CPU가 마음에 안 들어서 바꾸고 싶어", "cpu"],
    ["CPU 바꾸고 싶다고 했잖아", "cpu"],
    ["CPU 후보 다시 추천해 줘", "cpu"],
    ["CPU 변경", "cpu"],
    ["씨피유다시골라줘", "cpu"],
    // 남길 부품을 함께 말한 경우
    ["메인보드는 그대로 두고 CPU만 바꿔 줘", "cpu"],
    ["CPU 말고 그래픽카드 바꾸고 싶어", "gpu"],
    ["이 CPU 말고 다른 걸로 바꿔 줘", "cpu"],
  ])("%s", (text, category) =>
    expect(partRevisit(text)).toEqual({ category, others: [], plain: true }),
  );

  it.each<[string, Category]>([
    ["GPU", "gpu"],
    ["CPU도", "cpu"],
    ["ssd", "storage"],
    ["SSD 용량을 늘리고 싶어", "storage"],
    ["저장장치 화면 보여줘", "storage"],
    ["RAM 후보 열어줘", "ram"],
    ["케이스", "case"],
  ])("견적에서 %s 요청은 해당 부품 선택으로 이동한다", (text, category) => {
    expect(partRevisit(text, true)).toEqual({ category, others: [], plain: true });
  });

  it("부품에 관한 질문과 최초 설문의 부품명은 화면 이동으로 처리하지 않는다", () => {
    expect(partRevisit("SSD")).toBeNull();
    for (const text of ["SSD?", "CPU 성능이 어때?", "GPU가 얼마야?", "SSD 용량을 늘리면 얼마야?"])
      expect(partRevisit(text, true)).toBeNull();
  });

  it("여러 부품을 말하면 앞 단계부터 본다", () => {
    expect(partRevisit("그래픽카드랑 CPU 바꾸고 싶어")).toEqual({
      category: "cpu",
      others: ["gpu"],
      plain: true,
    });
  });

  it.each<[string, Category]>([
    ["더 싼 CPU로 바꿔 줘", "cpu"],
    ["CPU를 6코어 이상으로 바꿔 주세요", "cpu"],
    ["메인보드에 맞는 CPU로 바꿔 줘", "cpu"],
    ["CPU 성능에 맞는 그래픽카드로 바꿔 줘", "gpu"],
    ["예산 안에서 CPU 다시 골라줘", "cpu"],
    ["흰색 케이스로 바꿔 줘", "case"],
    ["VRAM 큰 걸로 바꿔 줘", "gpu"],
    ["수랭 쿨러로 바꿔 줘", "cooler"],
  ])("조건이 붙으면 서버에도 보낸다: %s", (text, category) =>
    expect(partRevisit(text)).toEqual({ category, others: [], plain: false }),
  );

  it.each([
    "GPU 성능을 올리면 얼마나 좋아져?",
    "GPU 성능을 높이고 싶지 않아",
    "CPU 성능을 올리지 마",
    "GPU 성능을 높이고 싶은데 가격 비교만 해줘",
    "CPU 쿨러 성능을 높이고 싶어",
    "GPU 예산을 올려보자",
    "CPU 바꾸지 말아 줘",
    "CPU 안 바꿀래",
    "CPU는 바꾸고 싶지 않아",
    "CPU 바꾸면 메인보드도 바꿔야 해?",
    "CPU를 바꾸면 얼마나 빨라져?",
    "CPU를 바꾸는 방법 알려줘",
    "CPU 꼭 바꿔야 하나요?",
    "CPU 바꿔줘야 하는 거야?",
    "만약 CPU를 다시 고르고 싶으면 어떻게 돼?",
    "CPU를 왜 추천했어?",
    "CPU 다시 확인해 줘",
    "CPU 추천해 줘",
    "그 CPU로 할게",
    "CPU 예산을 50만원으로 바꿔줘",
    "CPU 바꿔 달라는 게 아니야",
    "프로그램을 바꾸고 싶어",
    "키보드 바꿔 줘",
    "하드웨어를 다시 보여 줘",
    "조명을 바꾸고 싶어",
    "다시 골라줘",
    "모니터도 바꾸고 싶어",
    "파워포인트 다시 보여 줘",
  ])("질문, 가정, 거절, 다른 물건은 대화로 남긴다: %s", (text) =>
    expect(partRevisit(text)).toBeNull(),
  );
});

describe("revisitMove 화면 동작", () => {
  const STEPS: Category[] = ["cpu", "motherboard", "ram", "gpu", "storage"];
  const part = (category: Category, nth = 0): Part =>
    fixtureParts.filter((entry) => entry.category === category)[nth] as Part;
  const choice = (entry: Part): Candidate =>
    ({
      part: entry,
      validation: { status: "PASS", checks: [], basis: "api" },
      recommended: false,
      reason: "",
    }) as unknown as Candidate;
  const plan = {
    steps: STEPS,
    reasons: {},
    criteria: [],
    allocations: Object.fromEntries(STEPS.map((step) => [step, 1_000_000])),
  } as unknown as ConsultPlan;

  /** 앞에서부터 count 개를 고른 부품 선택 화면. */
  function selecting(count: number): ConsultState {
    const selected: SelectionMap = {};
    for (const step of STEPS.slice(0, count)) selected[step] = part(step);
    return {
      ...initialConsultState(),
      screen: "selection",
      survey: {
        mode: "new",
        budget: 5_000_000,
        purposes: ["gaming"],
        resolution: "fhd",
        frameRate: "60",
        workScale: "basic",
        problems: [],
        problemNote: "",
        owned: {},
      },
      plan,
      selected,
      stepIndex: Math.min(count, STEPS.length - 1),
      awaitingSelection: count < STEPS.length,
    };
  }
  const run = (state: ConsultState, category: Category) => {
    const move = revisitMove(state, { category, others: [] })!;
    return { move, next: move.events.reduce(consultReducer, state) };
  };

  it.each([
    ["gpu성능을 높이고 싶어", "gpu", []],
    ["90만원이 남았으니까 gpu나 cpu성능을 올려보자", "gpu", ["cpu"]],
    ["CPU는 그대로 두고 그래픽카드 성능을 올려 줘", "gpu", []],
    ["남은 돈으로 CPU 업그레이드해줘", "cpu", []],
    ["더 좋은 GPU 추천해 줘", "gpu", []],
  ] as const)("견적 유지 및 상향 후보 조회 %s", (text, category, others) => {
    const base = selecting(5);
    const state: ConsultState = {
      ...base,
      screen: "quote",
      survey: { ...base.survey!, budget: 2000000 },
      quotes: [{ version: 1, status: "DRAFT", total_amount: 1100000 } as Quote],
    };
    for (const role of STEPS)
      state.selected[role] = {
        ...state.selected[role]!,
        current_price: role === "gpu" ? 300000 : 200000,
      };
    const request = partRevisit(text)!;
    expect(designRevision(text)).toBeNull();
    expect(request).toEqual({ category, others, plain: true, upgrade: true });
    const move = revisitMove(state, request)!;
    expect(move.reply).toContain("900,000");
    const next = move.events.reduce(consultReducer, state);
    expect(next).toMatchObject({
      screen: "selection",
      editingCategory: category,
      awaitingSelection: true,
      conditions: { note: UPGRADE_NOTE },
    });
    expect(next.selected).toEqual(state.selected);
    expect(categoryBudget(next.survey!, next.plan!, next.selected, category)).toBe(
      900000 + state.selected[category]!.current_price!,
    );
    expect(consultReducer(next, { type: "CANCEL_EDIT" }).quotes).toEqual(state.quotes);
    expect(revisitMove({ ...state, savePending: true }, request)).toBeNull();
    expect(revisitMove(base, request)).toBeNull();
  });

  it("상향 화면에서 다시 물어도 한 부품씩 교체할 수 있는 금액을 알려 준다", () => {
    const base = selecting(5);
    for (const role of STEPS)
      base.selected[role] = {
        ...base.selected[role]!,
        current_price: role === "gpu" ? 300_000 : 200_000,
      };
    const items = Object.values(base.selected).map((p) => ({
      category: p.category,
      part_id: p.part_id,
      unit_price: p.current_price!,
      quantity: 1,
    }));
    const state: ConsultState = {
      ...base,
      screen: "quote",
      survey: { ...base.survey!, budget: 2_000_000 },
      quotes: [{ status: "DRAFT", version: 1, total_amount: 1_100_000, items } as Quote],
    };
    expect(demoQuoteAnswer(state, "남은 예산 얼마예요?")).toContain("잔액은 ₩900,000");
    expect(demoQuoteAnswer(state, "그 GPU로 바꾸면 얼마 남아?")).toBeNull();
    expect(demoQuoteAnswer({ ...state, quotePending: true }, "총액 알려줘")).toBeNull();
    const single = revisitMove(state, partRevisit("gpu성능을 높이고 싶어")!)!;
    expect(single.reply).toContain("GPU 최대 ₩1,200,000");
    expect(single.reply).not.toContain("CPU");
    const opened = single.events.reduce(consultReducer, state);
    const both = partRevisit("90만원이 남았으니까 gpu나 cpu성능을 올려보자")!;
    const again = revisitMove(opened, both)!;
    expect(again.events).toEqual([]);
    expect(again.reply).toContain("GPU 최대 ₩1,200,000 또는 CPU 최대 ₩1,100,000");
    expect(again.reply).toContain("하나만");
    const limited = revisitMove({ ...state, plan: { ...plan, gpuBudgetLimit: 500_000 } }, both)!;
    expect(limited.reply).toContain("GPU 최대 ₩500,000 또는 CPU 최대 ₩1,100,000");
    const changed = revisitMove(
      { ...state, survey: { ...state.survey!, budget: 2_050_000 } },
      both,
    )!;
    expect(changed.reply).toContain("잔액은 ₩950,000");
    expect(changed.reply).toContain("GPU 최대 ₩1,250,000 또는 CPU 최대 ₩1,150,000");
    expect(opened.quotes).toEqual(state.quotes);
  });

  it("탭을 누른 것과 같은 상태가 되고 고른 부품은 남는다", () => {
    const state = selecting(3);
    const { move, next } = run(state, "cpu");
    expect(next).toEqual(consultReducer(state, { type: "VISIT_STEP", index: 0 }));
    expect(next.selected).toEqual(state.selected);
    expect(next.awaitingSelection).toBe(true);
    expect(move.reply).toBe(
      "CPU 후보를 다시 보여 드릴게요. 고르신 부품은 그대로 두었어요. 다른 CPU로 바꾸시면 메인보드와 RAM도 맞는지 다시 확인해요.",
    );
  });

  it("다른 CPU를 고르면 메인보드부터 다시 확인하고 자동으로 넘어가지 않는다", () => {
    const { next } = run(selecting(3), "cpu");
    const other = choice(part("cpu", 1));
    const shown = {
      ...next,
      candidates: { passed: [other], needsReview: [] },
    } as unknown as ConsultState;
    const changed = consultReducer(shown, { type: "SELECT", candidate: other });
    expect(changed.needsReview).toEqual(["motherboard", "ram"]);
    expect(STEPS[changed.stepIndex]).toBe("motherboard");
  });

  it("부품 이름에 맞는 조사를 쓴다", () => {
    expect(run(selecting(4), "ram").move.reply).toContain("다른 RAM으로 바꾸시면 GPU도 맞는지");
    expect(run(selecting(4), "cpu").move.reply).toContain("뒤에 고른 부품 3개도 맞는지");
    expect(run(selecting(1), "cpu").move.reply).toBe(
      "CPU 후보를 다시 보여 드릴게요. 고르신 부품은 그대로 두었어요.",
    );
  });

  it("고르기 전인 부품과 보고 있는 부품은 화면을 움직이지 않고 알려 준다", () => {
    const state = selecting(1);
    const ahead = run(state, "gpu");
    expect(ahead.next).toBe(state);
    expect(ahead.move).toEqual({
      events: [],
      reply: "아직 GPU를 고르기 전이에요. 지금은 메인보드를 고르는 차례예요.",
    });
    expect(run(selecting(2), "ram").move).toEqual({
      events: [],
      reply: "지금 RAM 후보를 보고 계세요. 화면에서 마음에 드는 제품을 골라 주세요.",
    });
  });

  it("교체 설계에 없는 부품은 있는 척하지 않는다", () => {
    const state = { ...selecting(1), plan: { ...plan, steps: ["ram", "gpu"] as Category[] } };
    expect(run(state, "cpu").move).toEqual({
      events: [],
      reply:
        "이번 교체 설계에는 CPU가 들어 있지 않아요. 설문에서 교체할 부품을 다시 확인해 주세요.",
    });
  });

  it("예산 화면에서는 적용하지 않은 제안을 접고 움직인다", () => {
    const budget = consultReducer(selecting(2), { type: "OPEN_BUDGET" });
    expect(budget.screen).toBe("budget");
    const { next } = run(budget, "cpu");
    expect(next).toMatchObject({ screen: "selection", stepIndex: 0, budgetProposal: null });
    expect(run(budget, "ram").next).toMatchObject({ screen: "selection", stepIndex: 2 });
  });

  it("견적을 만드는 동안에는 탭처럼 움직이지 않고, 견적이 나오면 변경 단추와 같다", () => {
    const complete = selecting(5);
    const pending = { ...complete, quotePending: true };
    expect(run(pending, "cpu").move.events).toEqual([]);
    const quoted: ConsultState = {
      ...complete,
      screen: "quote",
      quotes: [{ version: 1, status: "DRAFT" } as Quote],
    };
    const { next } = run(quoted, "gpu");
    expect(next).toMatchObject({ screen: "selection", editingCategory: "gpu" });
    expect(next.selected).toEqual(quoted.selected);
    // 고치던 부품을 바꿔 말하면 앞의 변경을 취소하고 옮깁니다.
    expect(run(next, "ram").next).toMatchObject({ screen: "selection", editingCategory: "ram" });
    expect(run(next, "gpu").move.events).toEqual([]);
  });

  it("저장한 견적과 다른 화면에서는 맡지 않는다", () => {
    const state = selecting(3);
    expect(
      revisitMove({ ...state, receipt: {} as never }, { category: "cpu", others: [] }),
    ).toBeNull();
    expect(revisitMove({ ...state, screen: "survey" }, { category: "cpu", others: [] })).toBeNull();
  });

  it("말로 옮긴 화면은 시연 대화에 고객 말을 지어 붙이지 않는다", () => {
    const state = selecting(3);
    const event = { type: "VISIT_STEP", index: 0 } as const;
    const next = consultReducer(state, event);
    const chat = initialConsultChatState("2026-12-04T11:00:00Z");
    expect(appendConsultTransition(chat, event, state, next).messages).toHaveLength(2);
    expect(appendConsultTransition(chat, { ...event, spoken: true }, state, next)).toBe(chat);
  });
});

it("화면이 처리한 말은 서버가 다음 번호를 주어도 자리가 바뀌지 않는다", () => {
  const chat = initialConsultChatState("2026-12-04T11:00:00Z");
  const first = screenTurn(chat.messages, " CPU 바꿔줘 ", "답", "s", "2026-12-04T11:00:01Z");
  const second = screenTurn([...chat.messages, ...first], "램도", "답", "s", "");
  const ids = [...first, ...second].map((message) => message.id);
  expect(ids).toEqual([...ids].sort((a, b) => a - b));
  expect(new Set(ids).size).toBe(4);
  expect(ids.every((id) => id > 1 && id < 2)).toBe(true);
  expect(first.map(({ role, content }) => [role, content])).toEqual([
    ["user", "CPU 바꿔줘"],
    ["assistant", "답"],
  ]);
});
