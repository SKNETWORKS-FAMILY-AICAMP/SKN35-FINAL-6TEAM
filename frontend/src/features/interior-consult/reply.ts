/** 상담 서버 없이 화면이 스스로 할 수 있는 답. 화면에 있는 값만 말하고 지어내지 않는다. */
import { withTopic } from "./arrange";
import type { Transcript } from "./data/source";
import { parseNeeds, ROOM_MAX, ROOM_MIN, type Needs, type PreviousTurn } from "./parseNeeds";
import { initialState, quoteOf, reducer, type ConsultState } from "./state";
import { cm, ROLE_LABELS, won, type Product, type Role } from "./types";

export const GREETING = {
  example:
    "예시 상품으로 둘러보는 가구 상담입니다. 방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 예: 방 300×400, 침대랑 책상 80만 원 안에서",
  live: "방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 가구 고르는 기준이나 배송이 궁금하시면 그대로 물어보세요.",
} as const;

const names = (roles: readonly Role[]) => roles.map((role) => ROLE_LABELS[role]).join(", ");

/** 읽은 조건에서 화면이 실제로 바꿀 것만 남기고, 바꾸지 않는 것은 이유를 적는다 */
export function settle(read: Needs, state: ConsultState): { needs: Needs; notes: string[] } {
  const { budgetDelta, ...needs } = read;
  if (budgetDelta !== undefined && state.budget !== null) {
    const total = state.budget + budgetDelta;
    if (total > 0 && total <= 10 ** 15) needs.budget = total;
  }
  const buying = (role: Role) => state.buy.includes(role);
  const having = (role: Role) => Boolean(state.own[role]);
  const kept = read.add.filter(having);
  const listed = read.add.filter(buying);
  const absent = read.remove.filter((role) => !buying(role) && !having(role));
  const newOwned = read.owned.filter((role) => !having(role));
  const unsized = newOwned.filter((role) => !read.ownedSizes?.[role]);
  return {
    needs: {
      ...needs,
      add: read.add.filter((role) => !buying(role) && !having(role)),
      remove: read.remove.filter((role) => buying(role) || having(role)),
      owned: newOwned,
    },
    notes: [
      budgetDelta !== undefined &&
        needs.budget === null &&
        "변경할 전체 예산을 원 단위로 알려 주세요.",
      kept.length > 0 &&
        `${withTopic(names(kept))} 이미 있는 가구로 적혀 있어요. 새로 사시려면 방 단계에서 바꿔 주세요.`,
      listed.length > 0 &&
        `${withTopic(names(listed))} 이미 살 가구에 있어요. 가구 단계에서 크기와 가격을 보고 골라 주세요.`,
      absent.length > 0 && `${withTopic(names(absent))} 지금 목록에 없어요.`,
      unsized.length > 0 &&
        `집에 있는 ${names(unsized)}의 너비×깊이×높이도 알려 주시면 같이 놓아 볼게요.`,
    ].filter((note) => note !== false),
  };
}

export function heard(needs: Needs): string | null {
  const parts = [
    needs.room && `방 ${cm(needs.room.width)} × ${cm(needs.room.depth)}cm`,
    needs.budget && `예산 ${won(needs.budget)}`,
    needs.passage && `지나다닐 폭 ${cm(needs.passage)}cm`,
    needs.add.length > 0 && `살 가구 ${names(needs.add)}`,
    needs.remove.length > 0 && `빼는 가구 ${names(needs.remove)}`,
    needs.owned.length > 0 && `집에 있는 가구 ${names(needs.owned)}`,
    ...Object.entries(needs.ownedSizes ?? {}).map(
      ([role, s]) => `${ROLE_LABELS[role as Role]} ${cm(s.width)}×${cm(s.depth)}×${cm(s.height)}cm`,
    ),
  ].filter(Boolean);
  return parts.length ? `적어 주신 조건을 칸에 옮겼어요. ${parts.join(" · ")}.` : null;
}

/** Older drafts kept the transcript and the survey separately. Fill missing fields once. */
export function restoreSurvey(state: ConsultState, transcript: Transcript): ConsultState {
  if (state.recommendedSources !== null) return state;
  if (state.confirmedAt || !transcript.messages.length) return { ...state, recommendedSources: [] };
  let recovered = initialState();
  let previous: PreviousTurn | undefined;
  let sources: NonNullable<ConsultState["recommendedSources"]> = [];
  for (let i = 0; i < transcript.messages.length; i++) {
    const user = transcript.messages[i];
    if (user.role !== "user") continue;
    const read = parseNeeds(user.content, recovered.measured, previous, recovered.own);
    const { needs } = settle(read, recovered);
    recovered = reducer(recovered, { type: "NEEDS", needs });
    const answer = transcript.messages[i + 1];
    if (answer?.role === "assistant") {
      previous = { question: user.content, reply: answer.content };
      if (needs.add.length || needs.remove.length || needs.budget || /추천|견적/.test(user.content))
        sources = answer.sources ?? [];
    }
  }
  const memory = transcript.memory;
  const mm = memory?.requirements?.room_mm;
  const room =
    mm?.length === 2 && mm.every((n) => n >= ROOM_MIN && n <= ROOM_MAX)
      ? { width: mm[0], depth: mm[1] }
      : recovered.measured
        ? { width: recovered.room.width, depth: recovered.room.depth }
        : null;
  const needs: Needs = {
    room: state.measured ? null : room,
    budget: state.budget === null ? (memory?.basket?.budget ?? recovered.budget) : null,
    passage: null,
    add: state.buy.length
      ? []
      : memory?.basket?.categories?.length
        ? memory.basket.categories
        : recovered.buy,
    remove: [],
    owned: (Object.keys(recovered.own) as Role[]).filter((r) => !state.buy.includes(r)),
  };
  for (const role of needs.owned) {
    const size = recovered.own[role];
    if (!state.own[role] && size?.width && size.depth && size.height) {
      (needs.ownedSizes ??= {})[role] = {
        width: size.width,
        depth: size.depth,
        height: size.height,
      };
    }
  }
  return { ...reducer(state, { type: "NEEDS", needs }), recommendedSources: sources };
}

/** 상담 화면에서 고객이 확정한 값만 전달한다. 치수는 mm, 금액은 원 단위다. */
export function screenContext(state: ConsultState, suggested: Product[] = []) {
  const quote = quoteOf(state);
  return {
    step: state.step,
    preview_roles:
      state.measured && (state.step === "room" || state.step === "pick")
        ? suggested
            .filter(
              (p) =>
                state.buy.includes(p.role) &&
                !state.picks[p.role] &&
                p.width_mm &&
                p.depth_mm &&
                p.height_mm,
            )
            .map((p) => p.role)
        : [],
    room_mm: state.measured ? [state.room.width, state.room.depth] : null,
    drawing_openings_mm: state.measured
      ? state.room.openings.map(({ kind, wall, offset, width, clear }) => ({
          kind,
          wall,
          offset,
          width,
          clear,
        }))
      : [],
    budget_krw: state.budget,
    owned_mm: state.own,
    wanted: state.buy,
    selected: quote.lines.map(({ role, product, quantity }) => ({
      role,
      name: product.name.slice(0, 48),
      price_krw: product.price,
      ...(quantity > 1 ? { quantity } : {}),
      size_mm: [product.width_mm, product.depth_mm, product.height_mm],
    })),
    subtotal_krw: quote.total,
    missing: quote.missing,
  };
}
