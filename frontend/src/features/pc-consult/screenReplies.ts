/**
 * 화면이 바로 처리할 수 있는 말에 할 일과 답을 정합니다. 모델을 부르지 않습니다.
 * 할 일은 단추를 눌렀을 때와 같은 화면 동작이고, 답은 지금 화면에 있는 값으로만 만듭니다.
 */
import { PURPOSE_LABELS } from "./data/demoRules";
import {
  namedParts,
  numberedLine,
  partPick,
  partsNamedIn,
  pickList,
  type PartPick,
} from "./partPick";
import { partRevisit, revisitMove, withParticle } from "./partRevisit";
import type { QuoteIntake } from "./quoteIntake";
import {
  consultReducer,
  currentCategory,
  currentQuote,
  isSelectionComplete,
  remainingBudget,
  surveyErrors,
  type ConsultEvent,
  type ConsultState,
} from "./state";
import { applyConditions, surveySpeech } from "./surveySpeech";
import {
  CATEGORY_LABELS,
  itemCount,
  type Candidate,
  type CandidateResult,
  type Survey,
} from "./types";

/** 화면이 물은 것. 그 물음이 대화의 마지막 줄일 때만 "네"나 "3번"을 그 대답으로 봅니다. */
export type Ask =
  | { kind: "start" }
  | { kind: "pick"; keys: string[] }
  | { kind: "retry" }
  | { kind: "confirm" }
  /** 설계팀이 되물은 것. 대답은 상담 서버로 갑니다. */
  | { kind: "clarify" };

/** 찾고 있는 후보나 견적이 나오면 이어서 할 일. 제품을 이미 말했으면 그 제품을 담습니다. */
export type Next = "tell" | "recommended" | "rest" | { key: string };

export interface Answer {
  events: ConsultEvent[];
  /** 없으면 화면만 움직이고 답은 상담 서버에 맡깁니다. */
  reply?: string;
  /** 답 아래에 놓는 단추. 누르면 그대로 말한 것과 같습니다. */
  choices?: string[];
  ask?: Ask;
  /** null 이면 하려던 일을 그만둡니다. 없으면 하던 대로 둡니다. */
  next?: Next | null;
  /** 설문 칸에 보여 줄 값. null 이면 비웁니다. */
  draft?: Survey | null;
  /** 설문을 넘기고 상담을 시작합니다. */
  start?: true;
  /** 실패한 조회를 다시 합니다. */
  again?: true;
}

/** 대화와 화면에서 알아야 하는 것. */
export interface Heard {
  /** 대화의 마지막 줄이 화면의 물음이면 그 물음. */
  asked: Ask | null;
  /** 화면이 가장 최근에 말한 제품. 그 뒤에 다른 이야기가 오갔을 수도 있습니다. */
  recent: string[];
  /** 상담 직원의 마지막 말. */
  last: string;
  /** 이 부품에서 마지막으로 보여 준 후보. 다시 찾는 동안에도 고객은 본 목록을 두고 말합니다. */
  shown: CandidateResult | null;
  next: Next | null;
  /** 지금 부품에 쓸 수 있는 금액. */
  budget: number;
}

const tell = (reply: string): Answer => ({ events: [], reply });
const ASK_START = "이대로 시작할까요?";
const askStart: Pick<Answer, "ask" | "choices"> = {
  ask: { kind: "start" },
  choices: ["이대로 시작해 주세요"],
};

const manwon = (amount: number) => `${(amount / 10_000).toLocaleString("ko-KR")}만 원`;
const exact = (amount: number) =>
  amount % 10_000 ? `${amount.toLocaleString("ko-KR")}원` : manwon(amount);
/** 정확한 값은 카드에 있어 말로는 만 원 단위로 알립니다. */
const about = (amount: number) =>
  amount < 10_000 || amount % 10_000 === 0
    ? exact(amount)
    : `약 ${manwon(Math.round(amount / 10_000) * 10_000)}`;

function budgetNote(state: ConsultState): string {
  const left = remainingBudget(state);
  if (left < 0) return `예산을 ${about(-left)} 넘었어요.`;
  if (left < 10_000) return "예산을 거의 다 썼어요.";
  // 남은 돈은 실제보다 많게 말하지 않습니다.
  return `남은 예산은 ${left % 10_000 ? "약 " : ""}${manwon(Math.floor(left / 10_000) * 10_000)}이에요.`;
}

const keyOf = (candidate: Candidate) => candidate.part.source_key;
const priceOf = (candidate: Candidate) => candidate.part.current_price ?? 0;
// 시연 데이터의 이름 끝에는 [9ba0629c5ab7] 같은 구분 번호가 붙어 있습니다.
const nameOf = (candidate: Candidate) => candidate.part.name.replace(/\s*\[[0-9a-f]{12}\]$/, "");

function options(state: ConsultState) {
  const category = currentCategory(state)!;
  const list = pickList(state.candidates!);
  const before = state.selected[category]?.source_key;
  /** 전에 고른 제품이 지금 조건에서도 통과했으면 그 후보. */
  const kept = list.find((candidate) => keyOf(candidate) === before);
  const recommended = list.find((candidate) => candidate.recommended) ?? list.at(0);
  return {
    list,
    kept,
    recommended,
    // 앞 부품이 바뀌어 다시 확인하는 부품은 전에 고른 제품을 먼저 봅니다.
    first: (state.needsReview.includes(category) && kept) || recommended,
  };
}

/** 여럿 가운데 고르게 합니다. 번호는 화면 카드에 적힌 번호이고, 말로는 둘까지만 읽습니다. */
function askWhich(list: Candidate[], found: Candidate[], lead: string): Answer {
  const read = found.slice(0, 2);
  const number = (candidate: Candidate) => `${list.indexOf(candidate) + 1}번`;
  const named = read.map((item) => `${number(item)} ${nameOf(item)} ${about(priceOf(item))}`);
  const only = read.length === 1;
  return {
    events: [],
    reply: `${lead} ${named.join(", ")}이에요. ${only ? "이걸로 담을까요?" : "몇 번으로 할까요?"}`,
    ask: { kind: "pick", keys: read.map(keyOf) },
    choices: only ? ["이걸로 담아 주세요"] : read.map((item) => `${number(item)}으로 할게요`),
  };
}

/** 이미 말한 후보와 담아 둔 제품을 빼고 다음 후보를 말합니다. */
function others(state: ConsultState, told: readonly string[]): Answer {
  const label = CATEGORY_LABELS[currentCategory(state)!];
  const { list, kept } = options(state);
  const last = Math.max(-1, ...told.map((key) => list.findIndex((item) => keyOf(item) === key)));
  const fresh = list.filter(
    (candidate, index) =>
      candidate !== kept && !told.includes(keyOf(candidate)) && (told.length < 2 || index > last),
  );
  if (fresh.length) return askWhich(list, fresh, `다른 ${label} 후보는`);
  return tell(
    list.length > 1
      ? `${label} 후보는 모두 말씀드렸어요. 화면에서 번호를 보고 골라 주세요.`
      : `지금 조건에 맞는 ${label} 후보는 하나뿐이에요.`,
  );
}

function recommend(state: ConsultState): Answer {
  const label = CATEGORY_LABELS[currentCategory(state)!];
  const { handoff, needsReview } = state.candidates!;
  if (handoff?.required)
    return tell(`${label} 후보는 담당자가 확인해야 해요. 화면에 적힌 이유를 봐 주세요.`);
  const { list, kept, first } = options(state);
  if (!first)
    return tell(
      needsReview.length
        ? `${label} 후보는 호환을 확인하지 못한 것만 ${needsReview.length}개 나왔어요. 화면에서 확인할 내용을 보고 골라 주세요.`
        : `지금 조건에 맞는 ${label} 후보가 없어요. 예산을 다시 나누거나 조건을 바꿔 주세요.`,
    );
  const chosen = Object.keys(state.selected).length;
  const left = state.plan!.steps.filter((step) => !state.selected[step]).length;
  const hint =
    chosen === 2 && left > 1
      ? "남은 부품을 한 번에 담으려면 ‘남은 건 추천대로’라고 말씀하셔도 돼요. "
      : "";
  return {
    events: [],
    reply:
      first === kept
        ? `전에 고르신 ${label} ${nameOf(first)}도 그대로 쓸 수 있어요. 그대로 둘까요?`
        : `${hint}${label} ${first.recommended ? "추천은" : "첫 후보는"} ${nameOf(first)}, ${about(priceOf(first))}이에요. 이걸로 담을까요?`,
    ask: { kind: "pick", keys: [keyOf(first)] },
    choices: [
      first === kept ? "그대로 둘게요" : "이걸로 담아 주세요",
      ...(list.length > 1 ? ["다른 후보 보여 주세요"] : []),
      ...(left > 1 ? ["남은 건 추천대로 담아 주세요"] : []),
    ],
  };
}

/** 쿨러 화면에서 케이스 팬을 더 고르지 않고 넘긴 것과 같습니다. 전에 담은 팬이 목록에 있으면 그대로 둡니다. */
function keptFans(state: ConsultState, candidate: Candidate) {
  const { basis, fans } = state.candidates!;
  if (candidate.part.category !== "cooler" || basis !== "api") return undefined;
  return (state.selected.cooler?.cooling?.fans ?? []).filter(({ part }) =>
    fans?.some((fan) => fan.part_id === part.part_id),
  );
}

function take(state: ConsultState, candidate: Candidate, budget: number, rest = false): Answer {
  const { category } = candidate.part;
  const label = CATEGORY_LABELS[category];
  if (state.candidates!.handoff?.required)
    return tell(`${label} 후보는 담당자 확인이 필요해서 말로는 담지 않아요. 화면을 봐 주세요.`);
  const fans = keptFans(state, candidate);
  const fanCost = (fans ?? []).reduce(
    (sum, { part, quantity }) => sum + (part.current_price ?? 0) * quantity,
    0,
  );
  if (fans && priceOf(candidate) + fanCost > budget)
    return tell(
      `${nameOf(candidate)} 제품은 쿨러에 쓸 수 있는 금액을 넘어요. 다른 번호를 말씀하시거나 예산을 다시 나눠 주세요.`,
    );
  const event: ConsultEvent = { type: "SELECT", candidate, spoken: true, ...(fans && { fans }) };
  const after = consultReducer(state, event);
  // 확인이 필요한 후보, 가격이 없는 후보는 화면에서 내용을 보고 골라야 합니다.
  if (after === state)
    return tell(`${nameOf(candidate)} 제품은 말로 담지 못했어요. 화면에서 확인하고 골라 주세요.`);

  const same = state.selected[category]?.source_key === keyOf(candidate);
  const lines = [
    `${rest ? `${withParticle(category, "은", "는")} ` : ""}${nameOf(candidate)} ${same ? "그대로 두었어요." : "담았어요."}`,
  ];
  if (candidate.validation.status === "CONDITIONAL")
    lines.push("조건부 호환이라 견적에서 확인할 내용이 있어요.");
  // 화면에 적어 둔 팬 수량은 말로 고를 때 넘어오지 않습니다.
  if (fans && !fans.length && state.candidates!.fans?.length)
    lines.push("케이스 팬은 넣지 않았어요. 필요하시면 쿨러 탭에서 수량을 정해 주세요.");
  if (isSelectionComplete(after)) {
    lines.push(
      state.quotes.length ? "견적을 새로 만들고 있어요." : "다 골라서 견적을 만들고 있어요.",
    );
  } else {
    const upcoming = currentCategory(after)!;
    if (!rest) lines.push(budgetNote(after));
    lines.push(
      after.selected[upcoming]
        ? `${withParticle(upcoming, "이", "가")} 맞는지 다시 확인하고 있어요.`
        : `${CATEGORY_LABELS[upcoming]} 후보를 찾고 있어요.`,
    );
  }
  return { events: [event], reply: lines.join(" "), next: rest ? "rest" : "tell" };
}

function failed(state: ConsultState): Answer {
  const category = currentCategory(state);
  if (!category) return tell(state.error!.split("\n")[0]);
  return {
    events: [],
    reply: isSelectionComplete(state)
      ? "견적을 만들지 못했어요. 다시 만들어 볼까요?"
      : `${CATEGORY_LABELS[category]} 후보를 불러오지 못했어요. 다시 찾아 볼까요?`,
    ask: { kind: "retry" },
    choices: ["다시 찾아 주세요"],
  };
}

/** 조건을 바꿔 다시 설계하면 화면이 추천 제품을 차례로 담습니다. */
const autoPicking = (state: ConsultState) =>
  Boolean(state.revision) && !state.quotes.length && !state.selected[currentCategory(state)!];

/** 말한 제품을 후보에서 찾습니다. 비면 어느 제품인지 알 수 없는 말입니다. */
function find(state: ConsultState, pick: PartPick, { asked, recent, last }: Heard): Candidate[] {
  const { list, recommended } = options(state);
  const byKeys = (keys: readonly string[]) =>
    keys.flatMap((key) => list.filter((candidate) => keyOf(candidate) === key));
  const told = asked?.kind === "pick" ? byKeys(asked.keys) : [];
  const pool = pick.names.length ? namedParts(list, pick.names) : list;
  const matching = (found: Candidate[]) => found.filter((candidate) => pool.includes(candidate));
  // "3번"처럼 가리키기만 한 말은 화면이 방금 물었을 때만 그 대답입니다.
  if (!pick.taking && !told.length) return [];
  switch (pick.kind) {
    case "yes":
      return told;
    case "recommended":
      return matching(recommended ? [recommended] : []);
    case "cheapest":
      return pool.toSorted((a, b) => priceOf(a) - priceOf(b)).slice(0, 1);
    case "named":
      return pool;
    case "number":
    case "nth": {
      const order = pick.order!;
      // 상담 답이 따로 매긴 번호로 말했을 수 있습니다.
      const line = told.length ? undefined : numberedLine(last, order);
      if (line !== undefined) return matching(partsNamedIn(line, list));
      const spoken = told.length > 1 ? told : partsNamedIn(last, list);
      const from = pick.kind === "nth" && spoken.length > 1 ? spoken : list;
      const one = from.at(order > 0 ? order - 1 : order);
      return matching(one ? [one] : []);
    }
    case "that": {
      if (told.length) return matching(told);
      const named = partsNamedIn(last, list);
      if (named.length) return matching(named);
      // 마지막 답이 다른 제품 이야기였으면 무엇을 가리키는지 알 수 없습니다.
      return /[a-z]+[\s-]?\d{3,}/i.test(last) ? [] : matching(byKeys(recent));
    }
    default:
      return [];
  }
}

const PROMISE = "남은 부품은 추천 제품으로 차례로 담을게요. 멈추려면 ‘그만’이라고 말씀해 주세요.";

function answerPick(state: ConsultState, said: PartPick, heard: Heard): Answer | null {
  const { asked, recent, next, shown, budget } = heard;
  const category = currentCategory(state)!;
  const label = CATEGORY_LABELS[category];
  if (said.kind === "stop")
    return next === "rest"
      ? {
          events: [],
          reply: isSelectionComplete(state)
            ? "부품은 다 담았고 견적을 만들고 있어요. 견적이 나오면 바꿀 수 있어요."
            : `네, 여기까지만 담을게요. 지금은 ${withParticle(category, "을", "를")} 고르는 차례예요.`,
          next: isSelectionComplete(state) ? "tell" : null,
        }
      : null;
  if (state.screen === "budget")
    return said.kind === "back"
      ? {
          events: [{ type: "REJECT_BUDGET", spoken: true }],
          reply: "예산은 그대로 두었어요.",
          next: "tell",
        }
      : null;
  if (said.category && (said.category !== category || state.screen === "quote")) {
    if (said.kind === "keep" && state.selected[said.category])
      return tell(`네, ${withParticle(said.category, "은", "는")} 그대로 둘게요.`);
    const move = revisitMove(state, { category: said.category, others: [] });
    return move && { ...move, ...(move.events.length && { next: "tell" }) };
  }
  if (state.screen === "quote")
    return ["approve", "that", "keep"].includes(said.kind) ||
      (said.kind === "yes" && asked?.kind === "confirm")
      ? tell(
          "확정은 말로 하지 않아요. 금액과 구성을 보시고 화면에서 ‘이 견적으로 확정’을 눌러 주세요.",
        )
      : null;

  if (said.kind === "back" && state.awaitingSelection) {
    if (state.editingCategory)
      return {
        events: [{ type: "CANCEL_EDIT", spoken: true }],
        reply: "바꾸지 않고 견적으로 돌아왔어요.",
        next: null,
      };
    if (state.stepIndex === 0)
      return {
        events: [{ type: "EDIT_SURVEY", spoken: true }],
        draft: state.survey,
        reply: "조건 입력으로 돌아왔어요. 바꿀 값을 말씀해 주세요.",
        next: null,
      };
    const index = state.stepIndex - 1;
    return {
      events: [{ type: "VISIT_STEP", index, spoken: true }],
      reply: `${CATEGORY_LABELS[state.plan!.steps[index]]} 후보를 다시 보여 드릴게요.`,
      next: "tell",
    };
  }
  if (state.error) {
    if (said.kind === "again" || (asked?.kind === "retry" && /^(?:yes|that)$/.test(said.kind)))
      return { ...tell("다시 확인하고 있어요."), again: true, next: "tell" };
    return /^(?:yes|no)$/.test(said.kind) ? null : failed(state);
  }

  const answering = asked?.kind === "pick";
  const ready = state.awaitingSelection && state.candidates && state.requestId === null;
  if (said.kind === "again" || (said.kind === "approve" && !answering)) return null;
  if (/^(?:yes|no)$/.test(said.kind) && !(ready && answering)) return null;
  if (!state.awaitingSelection)
    return { ...tell("고르신 부품으로 견적을 만들고 있어요. 나오면 알려 드릴게요."), next: "tell" };
  if (autoPicking(state))
    return {
      ...tell("바꾸신 조건에 맞춰 추천 제품을 차례로 담고 있어요. 다 담기면 알려 드릴게요."),
      next: "tell",
    };

  // "그대로 할게"와 "구매할게"는 방금 물은 제품을 담으라는 말입니다.
  const pick: PartPick =
    said.kind === "keep" || said.kind === "approve" ? { ...said, kind: "yes", taking: true } : said;
  const before = said.kind === "keep" ? state.selected[category] : undefined;
  if (!ready) {
    if (said.kind === "rest") return { ...tell(PROMISE), next: "rest" };
    const waiting = `${label} 후보를 ${shown ? "다시 확인하" : "찾"}고 있어요.`;
    if (said.kind === "recommended")
      return { ...tell(`${waiting} 나오면 추천 제품으로 담을게요.`), next: "recommended" };
    const [found, ...more] = shown ? find({ ...state, candidates: shown }, pick, heard) : [];
    const product = before ?? (more.length ? undefined : found?.part);
    return product
      ? {
          ...tell(`${waiting} 끝나면 ${product.name} 담을게요.`),
          next: { key: product.source_key },
        }
      : { ...tell(`${waiting} 나오면 알려 드릴게요.`), next: "tell" };
  }

  const { list, kept, first } = options(state);
  switch (said.kind) {
    case "suggest":
      return recommend(state);
    case "others":
    case "no":
      return others(state, recent);
    case "rest": {
      const answer = first ? take(state, first, budget, true) : recommend(state);
      return answer.next ? { ...answer, reply: `${PROMISE} ${answer.reply}` } : answer;
    }
    default: {
      const found = before && kept ? [kept] : find(state, pick, heard);
      if (found.length === 1) return take(state, found[0], budget);
      if (found.length)
        return askWhich(
          list,
          found,
          found.length > 2 ? `맞는 후보가 ${found.length}개 있어요. 앞에서부터` : "맞는 후보는",
        );
      // 앞 부품에서 나온 단추를 뒤늦게 누르면 물었던 제품이 지금 목록에 없습니다.
      const stale = answering && !list.some((candidate) => asked.keys.includes(keyOf(candidate)));
      return stale && /^(?:yes|that)$/.test(pick.kind) ? recommend(state) : null;
    }
  }
}

/** 부품을 고르거나 견적을 보는 중에 한 말. null 이면 상담 서버로 보냅니다. */
export function selectionAnswer(state: ConsultState, text: string, heard: Heard): Answer | null {
  const pick = partPick(text);
  const answer = pick && answerPick(state, pick, heard);
  if (answer) return answer;
  const part = partRevisit(text);
  const move = part && revisitMove(state, part);
  if (!move) return null;
  const { events, reply } = move;
  // "더 싼 CPU로 바꿔 줘"처럼 조건이 붙으면 화면만 옮기고 답은 상담 서버가 합니다.
  if (!part!.plain) return { events, ...(events.length && { next: null }) };
  return { events, reply, ...(events.length && { next: "tell" }) };
}

/**
 * 기다리던 후보나 견적이 나왔을 때 이어서 할 일과 할 말. since 는 기다리기 시작한 때의 화면이고,
 * 그 뒤로 새로 나온 것이 없으면 null 입니다.
 */
export function settledAnswer(
  state: ConsultState,
  since: ConsultState,
  next: Next,
  budget: number,
): Answer | null {
  const quote = currentQuote(state);
  if (state.screen === "quote" && quote && quote !== currentQuote(since)) {
    const note = quote.handoff?.required
      ? " 담당자 확인이 필요한 견적이에요."
      : quote.validation.status !== "PASS" || quote.reviewItems?.length
        ? " 조건부이거나 확인이 필요한 부품이 있으니 같이 봐 주세요."
        : "";
    return {
      ...tell(
        `견적이 나왔어요. 부품 ${itemCount(quote)}개에 ${exact(quote.total_amount)}이에요.${note} 구성을 보시고 화면에서 확정해 주세요.`,
      ),
      ask: { kind: "confirm" },
    };
  }
  if (state.screen !== "selection") return null;
  if (state.error) return state.error === since.error ? null : failed(state);
  const fresh = state.candidates && state.candidates !== since.candidates;
  if (!fresh || !state.awaitingSelection || state.requestId !== null) return null;
  const { list, kept, recommended, first } = options(state);
  if (autoPicking(state) && recommended && !state.candidates!.handoff?.required) return null;
  if (typeof next === "object") {
    const wanted = list.find((candidate) => keyOf(candidate) === next.key);
    if (wanted) return take(state, wanted, budget);
    const answer = recommend(state);
    return { ...answer, reply: `다시 확인한 후보에는 말씀하신 제품이 없어요. ${answer.reply}` };
  }
  if (first && next !== "tell") return take(state, first, budget, next === "rest");
  // 고른 부품으로 돌아왔으면 바꾸려는 것이라 다른 후보를 말합니다.
  const category = currentCategory(state)!;
  return kept && !state.needsReview.includes(category) ? others(state, []) : recommend(state);
}

const MISSING: Record<keyof ReturnType<typeof surveyErrors>, string> = {
  budget: "전체 예산은 얼마까지 생각하세요?",
  purposes: "주로 어떤 용도로 쓰세요? 게임, 영상 편집, 사진 편집, 사무 중에 말씀해 주세요.",
  owned: "지금 쓰시는 부품은 화면에서 골라 주세요.",
  problems: "겪고 계신 문제를 화면에서 골라 주세요.",
};
const missing = (survey: Survey) =>
  (Object.keys(MISSING) as (keyof typeof MISSING)[]).find((field) => surveyErrors(survey)[field]);

/** 설문에 적은 값을 되읽습니다. */
const VALUES = {
  budget: (survey: Survey) => `예산 ${exact(survey.budget)}`,
  purposes: (survey: Survey) =>
    survey.purposes
      .map((purpose) => (purpose === "other" ? "사무용" : PURPOSE_LABELS[purpose]))
      .join(", "),
  resolution: (survey: Survey) => survey.resolution.toUpperCase(),
  frameRate: (survey: Survey) => `${survey.frameRate}프레임`,
  workScale: (survey: Survey) => (survey.workScale === "large" ? "큰 작업" : "기본 작업"),
};
type Field = keyof typeof VALUES;
const FIELDS = Object.keys(VALUES) as Field[];
const USUAL: Field[] = ["budget", "purposes", "resolution", "frameRate"];

function readBack(survey: Survey, fields: readonly Field[]): string {
  const read = fields.map((field) => VALUES[field](survey)).filter(Boolean);
  if (!read.length) return "";
  const text = read.join(", ");
  // 받침이 없거나 ㄹ 받침이면 "로", 나머지는 "으로"입니다. 영문과 숫자로 끝나면 "로"로 읽습니다.
  const code = text.charCodeAt(text.length - 1) - 0xac00;
  const closing = code >= 0 && code < 11_172 ? code % 28 : 0;
  return `${text}${closing && closing !== 8 ? "으로" : "로"} 적었어요.`;
}
const sentences = (...lines: string[]) => lines.filter(Boolean).join(" ");

/**
 * 설문을 적거나 확인하는 중에 한 말. null 이면 상담 서버로 보냅니다.
 * survey 는 지금 칸에 보이는 값이고, starting 은 이미 설계를 시작했다는 뜻입니다.
 */
export function surveyAnswer(
  state: ConsultState,
  survey: Survey,
  text: string,
  asked: Ask | null,
  starting: boolean,
): Answer | null {
  const request = surveySpeech(text);
  if (!request || (request.answer && asked?.kind !== "start")) return null;
  if (starting) return tell("지금 조건으로 부품 순서를 정하고 있어요. 정해지면 바꿀 수 있어요.");
  const { found, go, answer, plain } = request;
  // 알아들은 말 밖에 다른 말이 남으면("300만 원은 아니야", "QHD는 필요 없어") 값을 적지 않고
  // 상담 서버에 맡깁니다. 부정이나 평가가 붙은 값을 그대로 적으면 고객이 한 말과 반대가 됩니다.
  if (!plain) return null;
  const onReview = state.screen === "review";
  if (go === "edit" || answer === "no")
    return {
      events: onReview ? [{ type: "EDIT_SURVEY", spoken: true }] : [],
      draft: survey,
      reply: "어떤 값을 바꿀까요? 예산, 용도, 해상도, 프레임을 말씀하시면 바로 고칠게요.",
    };
  const next = applyConditions(survey, found);
  const gap = missing(next);
  const start = plain && !gap && (go === "start" || answer === "yes");
  const review = !gap && (onReview || start || go === "review");
  const place: Pick<Answer, "events" | "draft"> = review
    ? { events: [{ type: "SURVEY_REVIEW", survey: next, spoken: true }] }
    : { events: onReview ? [{ type: "EDIT_SURVEY", spoken: true }] : [], draft: next };
  const { heardFrames, ...fields } = found;
  const read = sentences(
    heardFrames ? `${heardFrames}프레임은 설문에 없어서 가장 가까운 값을 골랐어요.` : "",
    readBack(next, go === "review" ? USUAL : FIELDS.filter((field) => field in fields)),
  );
  if (gap) return { ...place, reply: sentences(read, MISSING[gap]) };
  if (start)
    return {
      ...place,
      reply: sentences(read, "부품 순서를 정하고 있어요. 조금 걸려요."),
      start: true,
    };
  return { ...place, reply: sentences(read, ASK_START), ...askStart };
}

/** 견적을 시작하는 말을 들어 조건 입력을 엽니다. 시연 화면에서만 씁니다. */
export function intakeAnswer(state: ConsultState, intake: QuoteIntake): Answer {
  const event: ConsultEvent = { type: "CHOOSE_MODE", mode: "new", intake, spoken: true };
  const survey = consultReducer(state, event).survey!;
  const gap = missing(survey);
  const read = readBack(survey, gap ? (survey.budget ? ["budget"] : []) : USUAL);
  const open: Answer = { events: [event], draft: null };
  return gap
    ? { ...open, reply: sentences(read, MISSING[gap]) }
    : { ...open, reply: sentences(read, ASK_START), ...askStart };
}

/** 설계를 시작하지 못했을 때. 설계팀이 되물은 것이면 그 물음을 그대로 전합니다. */
export function startFailed(message: string): Answer {
  const [question, guide] = message.split("\n");
  return guide
    ? { ...tell(question), ask: { kind: "clarify" } }
    : { ...tell("상담을 준비하지 못했어요. 다시 시작할까요?"), ...askStart };
}
