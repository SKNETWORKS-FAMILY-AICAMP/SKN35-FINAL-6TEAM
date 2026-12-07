import { describe, expect, it } from "vitest";
import { fixtureParts } from "./fixtures/snapshot.fixture";
import {
  intakeAnswer,
  selectionAnswer,
  settledAnswer,
  startFailed,
  surveyAnswer,
  type Heard,
} from "./screenReplies";
import {
  consultReducer,
  initialConsultState,
  NEW_BUILD_STEPS,
  selectedTotal,
  type ConsultEvent,
  type ConsultState,
} from "./state";
import type {
  Candidate,
  CandidateResult,
  Category,
  ConsultPlan,
  Quote,
  Survey,
  ValidationResult,
} from "./types";

// 제품 이름과 가격은 12-04 공용 DB 후보에서 옮겼습니다. 나머지 값은 팀 스냅샷의 같은 부품 행을 씁니다.
const pass: ValidationResult = { status: "PASS", checks: [], basis: "api" };
const conditional: ValidationResult = { status: "CONDITIONAL", checks: [], basis: "api" };
const unknown: ValidationResult = { status: "UNKNOWN", checks: [], basis: "api" };
const survey: Survey = {
  mode: "new",
  budget: 1_500_000,
  purposes: ["gaming"],
  resolution: "fhd",
  frameRate: "60",
  workScale: "basic",
  problems: [],
  problemNote: "",
  owned: {},
};
const allocations = Object.fromEntries(
  NEW_BUILD_STEPS.map((step) => [step, 150_000]),
) as ConsultPlan["allocations"];

let nextId = 5000;
function product(
  category: Category,
  name: string,
  price: number,
  { recommended = false, validation = pass } = {},
): Candidate {
  const row = fixtureParts.find((entry) => entry.category === category)!;
  return {
    part: { ...row, part_id: nextId++, source_key: name, name, current_price: price },
    validation,
    recommended,
    reason: "시험",
  };
}

const CPUS = [
  product("cpu", "Intel Core i5-14400F", 248_000, { recommended: true }),
  product("cpu", "AMD Ryzen 7 8700F", 279_000),
  product("cpu", "Intel Core i5-14600K", 312_000),
];
const BOARDS = [
  product("motherboard", "Asus ROG STRIX Z790-E GAMING WIFI II", 521_000, { recommended: true }),
  product("motherboard", "Asus ROG STRIX Z790-F GAMING WIFI II", 469_000),
];

function started(steps: Category[] = [...NEW_BUILD_STEPS]): ConsultState {
  return consultReducer(initialConsultState(), {
    type: "START",
    consultationId: "speech-test",
    survey,
    plan: { steps, reasons: {}, allocations, criteria: [] },
  });
}

function shown(state: ConsultState, passed: Candidate[], extra: Partial<CandidateResult> = {}) {
  const requested = consultReducer(state, { type: "REQUEST", requestId: 7 });
  return consultReducer(requested, {
    type: "CANDIDATES",
    requestId: 7,
    result: {
      passed,
      needsReview: [],
      rejectedCount: 0,
      missingColorCount: 0,
      sortLabel: "가격",
      criteria: [],
      basis: "api",
      ...extra,
    },
  });
}

const apply = (state: ConsultState, events: ConsultEvent[]) => events.reduce(consultReducer, state);
const heard = (patch: Partial<Heard> = {}): Heard => ({
  asked: null,
  recent: [],
  last: "",
  shown: null,
  next: null,
  budget: 400_000,
  ...patch,
});

describe("부품을 고르는 화면", () => {
  it("추천을 담고 남은 예산과 다음 부품을 알린다", () => {
    const state = shown(started(), CPUS);
    const answer = selectionAnswer(state, "추천으로 할게", heard())!;
    const after = apply(state, answer.events);
    expect(after.selected.cpu?.name).toBe("Intel Core i5-14400F");
    expect(answer.reply).toBe(
      "Intel Core i5-14400F 담았어요. 남은 예산은 약 125만 원이에요. 메인보드 후보를 찾고 있어요.",
    );
    expect(answer.next).toBe("tell");
  });

  it("번호만 말하면 화면이 방금 물었을 때만 담는다", () => {
    const state = shown(started(), CPUS);
    expect(selectionAnswer(state, "3번", heard())).toBeNull();
    const asked = heard({ asked: { kind: "pick", keys: [CPUS[0].part.source_key] } });
    const answer = selectionAnswer(state, "3번", asked)!;
    expect(apply(state, answer.events).selected.cpu?.name).toBe("Intel Core i5-14600K");
  });

  it("담겠다고 말한 번호는 화면 카드 번호다", () => {
    const state = shown(started(), CPUS);
    const answer = selectionAnswer(state, "2번으로 할게요", heard())!;
    expect(apply(state, answer.events).selected.cpu?.name).toBe("AMD Ryzen 7 8700F");
  });

  it("두 번째는 방금 말한 순서로 센다", () => {
    const state = shown(started(), CPUS);
    const asked = heard({
      asked: { kind: "pick", keys: [CPUS[2].part.source_key, CPUS[1].part.source_key] },
    });
    const answer = selectionAnswer(state, "두 번째 걸로", asked)!;
    expect(apply(state, answer.events).selected.cpu?.name).toBe("AMD Ryzen 7 8700F");
  });

  it("상담 답에 나온 제품을 '그걸로'로 담는다", () => {
    const state = shown(started(), CPUS);
    const last = "게임만 하신다면 AMD Ryzen 7 8700F도 괜찮아요.";
    const answer = selectionAnswer(state, "그걸로 할게", heard({ last }))!;
    expect(apply(state, answer.events).selected.cpu?.name).toBe("AMD Ryzen 7 8700F");
  });

  it("'네'는 화면이 물은 제품을 담는다. 묻지 않았으면 상담 직원에게 간다", () => {
    const state = shown(started(), CPUS);
    expect(selectionAnswer(state, "네", heard())).toBeNull();
    const asked = heard({ asked: { kind: "pick", keys: [CPUS[1].part.source_key] } });
    const answer = selectionAnswer(state, "네", asked)!;
    expect(apply(state, answer.events).selected.cpu?.name).toBe("AMD Ryzen 7 8700F");
  });

  it("이름 조각이 여러 후보에 맞으면 번호로 묻는다", () => {
    const state = shown(started(), CPUS);
    const answer = selectionAnswer(state, "인텔로 할게", heard())!;
    expect(answer.events).toEqual([]);
    expect(answer.reply).toBe(
      "맞는 후보는 1번 Intel Core i5-14400F 약 25만 원, 3번 Intel Core i5-14600K 약 31만 원이에요. 몇 번으로 할까요?",
    );
    expect(answer.ask).toEqual({
      kind: "pick",
      keys: ["Intel Core i5-14400F", "Intel Core i5-14600K"],
    });
  });

  it("다른 후보는 이미 말한 것을 빼고 둘씩 말한다", () => {
    const state = shown(started(), CPUS);
    const answer = selectionAnswer(
      state,
      "다른 거 보여 줘",
      heard({ recent: [CPUS[0].part.source_key] }),
    )!;
    expect(answer.reply).toBe(
      "다른 CPU 후보는 2번 AMD Ryzen 7 8700F 약 28만 원, 3번 Intel Core i5-14600K 약 31만 원이에요. 몇 번으로 할까요?",
    );
  });

  it("남은 건 추천대로 담겠다고 하면 하나 담고 다음 후보를 기다린다", () => {
    const state = shown(started(), CPUS);
    const answer = selectionAnswer(state, "남은 건 추천대로 담아 줘", heard())!;
    expect(answer.reply).toBe(
      "남은 부품은 추천 제품으로 차례로 담을게요. 멈추려면 ‘그만’이라고 말씀해 주세요. CPU는 Intel Core i5-14400F 담았어요. 메인보드 후보를 찾고 있어요.",
    );
    expect(answer.next).toBe("rest");
    const stop = selectionAnswer(
      shown(apply(state, answer.events), BOARDS),
      "그만",
      heard({ next: "rest" }),
    )!;
    expect(stop.next).toBeNull();
    expect(stop.reply).toBe("네, 여기까지만 담을게요. 지금은 메인보드를 고르는 차례예요.");
  });

  it("후보를 찾는 중에 고른 말은 후보가 나온 뒤 담는다", () => {
    const loading = consultReducer(started(), { type: "REQUEST", requestId: 3 });
    const answer = selectionAnswer(loading, "추천으로 할게", heard())!;
    expect(answer).toMatchObject({
      events: [],
      reply: "CPU 후보를 찾고 있어요. 나오면 추천 제품으로 담을게요.",
      next: "recommended",
    });
    const arrived = shown(started(), CPUS);
    const later = settledAnswer(arrived, loading, "recommended", 400_000)!;
    expect(apply(arrived, later.events).selected.cpu?.name).toBe("Intel Core i5-14400F");
  });

  it("확인이 필요한 후보와 담당자 확인 조건은 말로 담지 않는다", () => {
    const risky = product("cpu", "Intel Core i5-14400F", 248_000, { validation: unknown });
    const state = shown(started(), [risky]);
    expect(selectionAnswer(state, "1번으로 할게", heard())?.reply).toBe(
      "Intel Core i5-14400F 제품은 말로 담지 못했어요. 화면에서 확인하고 골라 주세요.",
    );
    const handoff = shown(started(), CPUS, {
      handoff: { required: true, reasons: ["시험"] } as CandidateResult["handoff"],
    });
    const answer = selectionAnswer(handoff, "추천으로 할게", heard())!;
    expect(answer.events).toEqual([]);
    expect(answer.reply).toContain("담당자 확인이 필요해서 말로는 담지 않아요");
  });

  it("말로 쿨러를 고르면 케이스 팬은 넣지 않았다고 알린다", () => {
    const row = fixtureParts.find((entry) => entry.category === "cooler")!;
    const fan = {
      ...row,
      part_id: nextId++,
      source_key: "시험 케이스 팬",
      name: "시험 케이스 팬",
      current_price: 9_000,
      specs: { ...row.specs, cooling_type: "case_fan" },
    };
    const cooler = product("cooler", "DEEPCOOL AK400", 39_000, { recommended: true });
    const state = shown(started(["cooler", "case"]), [cooler], { fans: [fan] });
    const answer = selectionAnswer(state, "추천으로 할게", heard())!;
    expect(answer.events).toEqual([{ type: "SELECT", candidate: cooler, spoken: true, fans: [] }]);
    expect(answer.reply).toContain("케이스 팬은 넣지 않았어요.");
  });

  it("조건부 호환이면 견적에서 확인할 것이 있다고 알린다", () => {
    const ram = product("ram", "G.Skill F5-6000J3636F32GX2-FX5 64 GB", 189_000, {
      recommended: true,
      validation: conditional,
    });
    const state = shown(started(["ram", "gpu"]), [ram]);
    expect(selectionAnswer(state, "추천으로 할게", heard())?.reply).toBe(
      "G.Skill F5-6000J3636F32GX2-FX5 64 GB 담았어요. 조건부 호환이라 견적에서 확인할 내용이 있어요. 남은 예산은 약 131만 원이에요. GPU 후보를 찾고 있어요.",
    );
  });

  it("묻는 말과 조건을 붙인 부탁은 상담 직원에게 간다", () => {
    const state = shown(started(), CPUS);
    for (const text of ["추천으로 하면 얼마야?", "더 싼 걸로 해 줘", "3번 어때요"])
      expect(selectionAnswer(state, text, heard())).toBeNull();
  });

  it("고른 부품을 다시 고르겠다고 하면 그 탭으로 돌아간다", () => {
    let state = shown(started(), CPUS);
    state = apply(state, selectionAnswer(state, "추천으로 할게", heard())!.events);
    state = shown(state, BOARDS);
    const answer = selectionAnswer(state, "CPU를 바꾸고 싶어", heard())!;
    expect(answer.events).toEqual([{ type: "VISIT_STEP", index: 0, spoken: true }]);
    expect(answer.next).toBe("tell");
    const back = shown(apply(state, answer.events), CPUS);
    expect(settledAnswer(back, apply(state, answer.events), "tell", 400_000)?.reply).toBe(
      "다른 CPU 후보는 2번 AMD Ryzen 7 8700F 약 28만 원, 3번 Intel Core i5-14600K 약 31만 원이에요. 몇 번으로 할까요?",
    );
  });

  it("후보를 불러오지 못했으면 다시 찾을지 묻고, 그러자고 하면 다시 찾는다", () => {
    const loading = consultReducer(started(), { type: "REQUEST", requestId: 4 });
    const failedState = consultReducer(loading, {
      type: "ERROR",
      requestId: 4,
      message: "후보를 불러오지 못했습니다.",
    });
    const told = settledAnswer(failedState, loading, "tell", 400_000)!;
    expect(told).toMatchObject({
      reply: "CPU 후보를 불러오지 못했어요. 다시 찾아 볼까요?",
      ask: { kind: "retry" },
    });
    const again = selectionAnswer(failedState, "네", heard({ asked: told.ask! }))!;
    expect(again).toMatchObject({ again: true, next: "tell" });
  });
});

describe("견적 화면", () => {
  function quoted(): { state: ConsultState; before: ConsultState } {
    let state = shown(started(["cpu"]), CPUS);
    state = apply(state, selectionAnswer(state, "추천으로 할게", heard())!.events);
    const before = state;
    const quote: Quote = {
      quote_id: "speech-quote",
      consultation_id: state.consultationId,
      version: 1,
      status: "DRAFT",
      currency: "KRW",
      total_amount: selectedTotal(state),
      created_at: "2026-12-07T00:00:00Z",
      items: Object.values(state.selected).map((value) => ({
        part_id: value.part_id,
        source_key: value.source_key,
        category: value.category,
        part_name_snapshot: value.name,
        unit_price: value.current_price!,
        quantity: 1,
        price_checked_at: value.price_checked_at,
      })),
      validation: pass,
    };
    state = consultReducer(state, { type: "QUOTE_REQUEST", requestId: 9 });
    state = consultReducer(state, { type: "QUOTE_READY", requestId: 9, quote });
    return { state, before };
  }

  it("견적이 나오면 부품 수와 금액을 알리고 확정은 화면에서 하게 한다", () => {
    const { state, before } = quoted();
    expect(settledAnswer(state, before, "tell", 0)?.reply).toBe(
      "견적이 나왔어요. 부품 1개에 248,000원이에요. 구성을 보시고 화면에서 확정해 주세요.",
    );
    expect(settledAnswer(state, state, "tell", 0)).toBeNull();
  });

  it("말로는 승인하지 않는다", () => {
    const { state } = quoted();
    for (const text of ["승인할게요", "이대로 확정할게", "이걸로 결제할게요"]) {
      const answer = selectionAnswer(state, text, heard())!;
      expect(answer.events).toEqual([]);
      expect(answer.reply).toBe(
        "확정은 말로 하지 않아요. 금액과 구성을 보시고 화면에서 ‘이 견적으로 확정’을 눌러 주세요.",
      );
    }
  });
});

describe("설문", () => {
  const surveyState = consultReducer(
    consultReducer(initialConsultState(), { type: "ENTER", account: "personal" }),
    { type: "CHOOSE_MODE", mode: "new" },
  );

  it("말한 값을 칸에 적고 빠진 것을 묻는다", () => {
    const answer = surveyAnswer(surveyState, surveyState.survey!, "예산 200으로", null, false)!;
    expect(answer.draft?.budget).toBe(2_000_000);
    expect(answer.reply).toBe(
      "예산 200만 원으로 적었어요. 주로 어떤 용도로 쓰세요? 게임, 영상 편집, 사진 편집, 사무 중에 말씀해 주세요.",
    );
  });

  it("다 적었으면 시작할지 묻고, '네'로 시작한다", () => {
    const filled = { ...surveyState.survey!, purposes: ["gaming" as const] };
    const answer = surveyAnswer(surveyState, filled, "QHD 144로 해 줘", null, false)!;
    expect(answer.reply).toBe("QHD, 144프레임으로 적었어요. 이대로 시작할까요?");
    expect(surveyAnswer(surveyState, filled, "네", null, false)).toBeNull();
    const yes = surveyAnswer(surveyState, filled, "네", answer.ask!, false)!;
    expect(yes.start).toBe(true);
    expect(yes.events).toEqual([{ type: "SURVEY_REVIEW", survey: filled, spoken: true }]);
  });

  it("이대로 시작해 달라고 하면 확인 화면을 거쳐 바로 시작한다", () => {
    const filled = { ...surveyState.survey!, purposes: ["video" as const] };
    const answer = surveyAnswer(surveyState, filled, "이대로 시작해 줘", null, false)!;
    expect(answer).toMatchObject({ start: true, reply: "부품 순서를 정하고 있어요. 조금 걸려요." });
  });

  it("알아들은 값 밖에 다른 말이 남으면 값을 적지 않고 상담 직원에게 보낸다", () => {
    const filled = { ...surveyState.survey!, budget: 1_500_000, purposes: ["gaming" as const] };
    const reviewing = consultReducer(surveyState, { type: "SURVEY_REVIEW", survey: filled });
    for (const text of [
      "예산은 200만 원이고 조용했으면 좋겠어요",
      "300만 원은 아니야",
      "QHD는 필요 없어",
      "144프레임은 싫어",
      "예산 300만 원은 너무 많아",
    ]) {
      expect(surveyAnswer(surveyState, filled, text, null, false)).toBeNull();
      expect(surveyAnswer(reviewing, filled, text, null, false)).toBeNull();
    }
  });

  it("묻는 말과 설문에 없는 말은 상담 직원에게 간다", () => {
    for (const text of ["설문지에 적었잖아요", "잘 모르겠어요", "QHD랑 4K 차이가 뭐예요?"])
      expect(surveyAnswer(surveyState, surveyState.survey!, text, null, false)).toBeNull();
  });

  it("설계를 시작한 뒤에는 값을 바꾸지 않는다", () => {
    expect(surveyAnswer(surveyState, surveyState.survey!, "예산 300", null, true)?.reply).toBe(
      "지금 조건으로 부품 순서를 정하고 있어요. 정해지면 바꿀 수 있어요.",
    );
  });
});

it("시연 첫 화면에서 견적을 부탁하면 조건 입력을 열고 말한 값을 읽어 준다", () => {
  const start = consultReducer(initialConsultState(), { type: "ENTER", account: "personal" });
  const answer = intakeAnswer(start, { budget: 3_000_000, purposes: ["gaming"] });
  expect(apply(start, answer.events).survey).toMatchObject({
    budget: 3_000_000,
    purposes: ["gaming"],
  });
  expect(answer.reply).toBe(
    "예산 300만 원, 고사양 게임, FHD, 60프레임으로 적었어요. 이대로 시작할까요?",
  );
  expect(intakeAnswer(start, { budget: 0, purposes: ["gaming"] }).reply).toBe(
    "전체 예산은 얼마까지 생각하세요?",
  );
});

it("설계팀이 되물으면 그 물음만 전하고, 다른 실패는 다시 시작할지 묻는다", () => {
  expect(
    startFailed(
      "가벼운 작업에서도 꺼지나요?\n설문 창을 접어 채팅으로 답한 뒤, 설문 확인 창에서 ‘다시 시도’를 눌러 주세요.",
    ),
  ).toMatchObject({ reply: "가벼운 작업에서도 꺼지나요?", ask: { kind: "clarify" } });
  expect(startFailed("요청이 실패했습니다.")).toMatchObject({
    reply: "상담을 준비하지 못했어요. 다시 시작할까요?",
    ask: { kind: "start" },
  });
});
