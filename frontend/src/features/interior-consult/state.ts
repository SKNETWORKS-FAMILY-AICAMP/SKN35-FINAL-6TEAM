/** 가구 상담 한 건의 화면 상태. 서버에 저장하지 않고 이 탭에만 둔다. */
import {
  autoArrange,
  clampTo,
  DEFAULT_RULES,
  evaluate,
  findSpot,
  wallLength,
  type ArrangeRules,
  type Verdict,
} from "./arrange";
import { ROOM_MAX, ROOM_MIN, type Needs } from "./parseNeeds";
import type { Answer, SourceNote } from "./data/source";
import {
  ROLE_LABELS,
  ROLES,
  type Opening,
  type Placement,
  type Product,
  type Role,
  type Room,
  type Size,
} from "./types";

export const STEPS = ["room", "pick", "place", "quote"] as const;
export type Step = (typeof STEPS)[number];
export const STEP_LABELS: Record<Step, string> = {
  room: "방",
  pick: "가구",
  place: "배치",
  quote: "견적",
};

export interface ConsultState {
  sessionId: string;
  quoteId: string | null;
  step: Step;
  room: Room;
  /** 고객이 방 크기를 직접 넣었는가. 넣기 전에는 예시 크기로 그린다 */
  measured: boolean;
  /** 새로 살 가구 */
  buy: Role[];
  /** 이미 있는 가구의 크기 */
  own: Partial<Record<Role, Partial<Size>>>;
  recommendedSources: SourceNote[] | null;
  budget: number | null;
  rules: ArrangeRules;
  picks: Partial<Record<Role, Product>>;
  items: Placement[];
  /** 자동 배치를 누르기 전 자리. 되돌릴 때 쓴다 */
  beforeAuto: Placement[] | null;
  confirmedAt: string | null;
}

export const EXAMPLE_ROOM: Room = {
  width: 3000,
  depth: 4000,
  height: 2300,
  openings: [
    { id: "door", kind: "door", wall: "south", offset: 150, width: 800, clear: 800 },
    { id: "window", kind: "window", wall: "north", offset: 850, width: 1300, clear: 0 },
  ],
};

// randomUUID is unavailable when a demo server is opened over LAN HTTP.
export function newId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

export const initialState = (): ConsultState => ({
  sessionId: newId(),
  quoteId: null,
  step: "room",
  room: EXAMPLE_ROOM,
  measured: false,
  buy: [],
  own: {},
  recommendedSources: null,
  budget: null,
  rules: DEFAULT_RULES,
  picks: {},
  items: [],
  beforeAuto: null,
  confirmedAt: null,
});

export type ConsultAction =
  | { type: "GO"; step: Step }
  | { type: "ROOM"; size: Partial<Size>; measured?: boolean }
  | { type: "OPENING"; id: string; change: Partial<Opening> | null }
  | { type: "BUY"; role: Role; on: boolean }
  | { type: "OWN"; role: Role; size: Partial<Size> | null }
  | { type: "ANSWER"; answer: Answer; previous: Answer["memory"] | null; sent: ConsultState }
  | { type: "BUDGET"; budget: number | null }
  | { type: "RULES"; change: Partial<ArrangeRules> }
  | { type: "PICK"; product: Product }
  | { type: "DROP"; role: Role }
  | { type: "MOVE"; item: Placement }
  | { type: "AUTO"; items: Placement[] }
  | { type: "UNDO_AUTO" }
  | { type: "NEEDS"; needs: Needs }
  | { type: "CONFIRM"; at: string; quoteId: string }
  | { type: "RESTORE"; state: ConsultState }
  | { type: "RESET" };

const usable = (value: number | null) => value !== null && value > 0;

export function productPlacement(product: Product): Placement | null {
  const { width_mm: width, depth_mm: depth, height_mm: height } = product;
  if (!usable(width) || !usable(depth) || !usable(height)) return null;
  return {
    id: product.role,
    role: product.role,
    label: ROLE_LABELS[product.role],
    width: width!,
    depth: depth!,
    height: height!,
    x: 0,
    y: 0,
    turn: 0,
    sku: product.sku,
    color: product.color,
    productType: product.product_type,
  };
}

function ownPlacement(role: Role, size: Size): Placement {
  return {
    ...size,
    id: role,
    role,
    label: `${ROLE_LABELS[role]}(있는 것)`,
    x: 0,
    y: 0,
    turn: 0,
    sku: null,
    color: "oak",
    productType: null,
  };
}

/** 같은 종류가 있으면 그 자리에, 없으면 빈 자리를 찾아 놓는다. 빈 자리가 없으면 방 가운데. */
export function place(state: ConsultState, item: Placement): Placement[] {
  const before = state.items.find((other) => other.role === item.role);
  const others = state.items.filter((other) => other.role !== item.role);
  if (before) {
    const kept = clampTo(state.room, { ...item, x: before.x, y: before.y, turn: before.turn });
    if (!evaluate(state.room, [...others, kept], state.rules).blocked)
      return state.items.map((other) => (other === before ? kept : other));
  }
  const found =
    findSpot(state.room, others, item, state.rules) ??
    clampTo(state.room, {
      ...item,
      x: (state.room.width - item.width) / 2,
      y: (state.room.depth - item.depth) / 2,
    });
  const next = [...others, found];
  // 다른 가구를 옮기면 걸리지 않게 놓을 수 있으면 그렇게 한다. 고객이 자리를 잡은 뒤에는 하지 않는다.
  if (!before && evaluate(state.room, next, state.rules).blocked)
    return autoArrange(state.room, next, state.rules, { nodes: 3000, checks: 30 }) ?? next;
  return next;
}

function withRoom(state: ConsultState, room: Room): ConsultState {
  const openings = room.openings.map((opening) => {
    const long = wallLength(opening.wall, room);
    const width = Math.min(opening.width, long);
    return { ...opening, width, offset: Math.min(Math.max(0, opening.offset), long - width) };
  });
  const next = { ...room, openings };
  return {
    ...state,
    room: next,
    items: state.items.map((item) => clampTo(next, item)),
    beforeAuto: null,
  };
}

/** 조건이 바뀌면 확정한 견적은 더 이상 이 배치의 견적이 아니다 */
const reopened = (state: ConsultState): ConsultState =>
  state.confirmedAt ? { ...state, confirmedAt: null, quoteId: null } : state;

export function reducer(state: ConsultState, action: ConsultAction): ConsultState {
  switch (action.type) {
    case "GO":
      return canOpen(state, action.step) ? { ...state, step: action.step } : state;
    case "ROOM":
      return reopened({
        ...withRoom(state, { ...state.room, ...action.size }),
        recommendedSources:
          (action.size.width !== undefined && action.size.width !== state.room.width) ||
          (action.size.depth !== undefined && action.size.depth !== state.room.depth) ||
          (action.size.height !== undefined && action.size.height !== state.room.height)
            ? []
            : state.recommendedSources,
        measured: action.measured ?? true,
      });
    case "OPENING": {
      const { openings } = state.room;
      const exists = openings.some((opening) => opening.id === action.id);
      const next =
        action.change === null
          ? openings.filter((opening) => opening.id !== action.id)
          : exists
            ? openings.map((opening) =>
                opening.id === action.id ? { ...opening, ...action.change } : opening,
              )
            : [
                ...openings,
                {
                  ...EXAMPLE_ROOM.openings.find((opening) => opening.id === action.id)!,
                  ...action.change,
                },
              ];
      return reopened(withRoom(state, { ...state.room, openings: next }));
    }
    case "BUY": {
      const { role, on } = action;
      if (on === state.buy.includes(role)) return state;
      const own = { ...state.own };
      const picks = { ...state.picks };
      delete own[role];
      delete picks[role];
      return reopened({
        ...state,
        own,
        picks,
        recommendedSources: [],
        buy: on
          ? ROLES.filter((item) => item === role || state.buy.includes(item))
          : state.buy.filter((item) => item !== role),
        items: state.items.filter((item) => item.role !== role),
        beforeAuto: null,
      });
    }
    case "OWN": {
      const { role, size } = action;
      const own = { ...state.own };
      const picks = { ...state.picks };
      delete own[role];
      delete picks[role];
      const base = {
        ...state,
        own: size ? { ...own, [role]: size } : own,
        picks,
        buy: state.buy.filter((item) => item !== role),
        beforeAuto: null,
      };
      if (!size?.width || !size.depth || !size.height)
        return reopened({ ...base, items: state.items.filter((item) => item.role !== role) });
      return reopened({
        ...base,
        items: place(
          state,
          ownPlacement(role, {
            width: size.width,
            depth: size.depth,
            height: size.height,
          }),
        ),
      });
    }
    case "ANSWER": {
      const { answer, previous, sent } = action;
      if (state.sessionId !== sent.sessionId) return state;
      const { requirements, basket } = answer.memory;
      let next = state;
      const room = requirements?.room_mm;
      if (
        room?.length === 2 &&
        room.every((n) => n >= ROOM_MIN && n <= ROOM_MAX) &&
        room.some((n, i) => n !== previous?.requirements?.room_mm?.[i]) &&
        state.room === sent.room &&
        (!state.measured || room[0] !== state.room.width || room[1] !== state.room.depth)
      )
        next = reducer(next, { type: "ROOM", size: { width: room[0], depth: room[1] } });
      if (
        basket?.budget &&
        basket.budget !== previous?.basket?.budget &&
        state.budget === sent.budget &&
        basket.budget !== state.budget
      )
        next = reducer(next, { type: "BUDGET", budget: basket.budget });
      const before = previous?.basket?.categories ?? [];
      if (basket?.categories && state.buy === sent.buy && state.own === sent.own) {
        for (const role of basket.categories)
          if (!before.includes(role) && !next.own[role] && !next.buy.includes(role))
            next = reducer(next, { type: "BUY", role, on: true });
        for (const role of before)
          if (!basket.categories.includes(role) && next.buy.includes(role))
            next = reducer(next, { type: "BUY", role, on: false });
      }
      if (
        answer.kind === "quote" &&
        state.room === sent.room &&
        state.budget === sent.budget &&
        state.buy === sent.buy
      )
        next = {
          ...next,
          recommendedSources: answer.sources.map(({ title, url, text }) => ({
            title,
            url,
            ...(text ? { text } : {}),
          })),
        };
      if (
        sent.step === "room" &&
        state.step === "room" &&
        !canOpen(sent, "pick") &&
        canOpen(next, "pick")
      )
        return reducer(next, { type: "GO", step: "pick" });
      return next;
    }
    case "BUDGET":
      return action.budget === state.budget
        ? state
        : reopened({ ...state, budget: action.budget, recommendedSources: [] });
    case "RULES":
      return reopened({ ...state, rules: { ...state.rules, ...action.change }, beforeAuto: null });
    case "PICK": {
      const item = productPlacement(action.product);
      const { role } = action.product;
      return reopened({
        ...state,
        buy: ROLES.filter((other) => other === role || state.buy.includes(other)),
        picks: { ...state.picks, [role]: action.product },
        items: item ? place(state, item) : state.items.filter((other) => other.role !== role),
        beforeAuto: null,
      });
    }
    case "DROP": {
      const picks = { ...state.picks };
      delete picks[action.role];
      return reopened({
        ...state,
        picks,
        items: state.items.filter((item) => item.role !== action.role),
        beforeAuto: null,
      });
    }
    case "MOVE":
      return reopened({
        ...state,
        items: state.items.map((item) => (item.id === action.item.id ? action.item : item)),
      });
    case "AUTO":
      return reopened({ ...state, items: action.items, beforeAuto: state.items });
    case "UNDO_AUTO":
      return state.beforeAuto
        ? reopened({ ...state, items: state.beforeAuto, beforeAuto: null })
        : state;
    case "NEEDS": {
      const { needs } = action;
      let next = state;
      if (needs.room) next = reducer(next, { type: "ROOM", size: needs.room });
      if (needs.budget) next = reducer(next, { type: "BUDGET", budget: needs.budget });
      if (needs.passage)
        next = reducer(next, { type: "RULES", change: { passage: needs.passage } });
      for (const role of needs.add)
        if (!next.own[role] && !next.buy.includes(role))
          next = reducer(next, { type: "BUY", role, on: true });
      for (const role of needs.owned)
        if (!next.own[role] && !needs.ownedSizes?.[role])
          next = reducer(next, { type: "OWN", role, size: {} });
      for (const role of ROLES) {
        const size = needs.ownedSizes?.[role];
        if (size && (next.own[role] || needs.owned.includes(role)))
          next = reducer(next, { type: "OWN", role, size });
      }
      for (const role of needs.remove) next = reducer(next, { type: "BUY", role, on: false });
      for (const role of needs.remove)
        if (next.own[role]) next = reducer(next, { type: "OWN", role, size: null });
      return next;
    }
    case "CONFIRM":
      return { ...state, confirmedAt: action.at, quoteId: action.quoteId };
    case "RESTORE":
      return action.state;
    case "RESET":
      return initialState();
  }
}

/** 다음 단계를 열 수 있는가. 뒤로는 언제나 갈 수 있다 */
export function canOpen(state: ConsultState, step: Step): boolean {
  switch (step) {
    case "room":
      return true;
    case "pick":
      return state.measured && state.buy.length > 0;
    case "place":
      return state.measured && state.items.length > 0;
    case "quote":
      return state.measured && Object.keys(state.picks).length > 0;
  }
}

export interface QuoteLine {
  role: Role;
  product: Product;
}

export function quoteOf(state: ConsultState) {
  const lines: QuoteLine[] = state.buy.flatMap((role) => {
    const product = state.picks[role];
    return product ? [{ role, product }] : [];
  });
  const total = lines.reduce((sum, line) => sum + line.product.price, 0);
  return {
    lines,
    total,
    left: state.budget === null ? null : state.budget - total,
    missing: state.buy.filter((role) => !state.picks[role]),
  };
}

export type Quote = ReturnType<typeof quoteOf>;

/** 추천을 하나라도 검증하지 못하면 원래 선택 전체를 유지한다. */
export function recommendedQuote(
  state: ConsultState,
  shelves: Product[][],
  sources: SourceNote[],
  shown: Product[],
): ConsultState | string {
  let draft = state;
  for (const [index, role] of state.buy.entries()) {
    const products = shelves[index].filter(
      (p) =>
        p.role === role &&
        (p.stock ?? 0) > 0 &&
        p.price > 0 &&
        productPlacement(p) &&
        p.source_url &&
        sources.some((s) => s.url === p.source_url && s.title === p.name),
    );
    const displayed = state.picks[role] ?? shown.find((p) => p.role === role);
    if (
      products.length !== 1 ||
      (displayed &&
        (displayed.sku !== products[0].sku ||
          displayed.price !== products[0].price ||
          displayed.width_mm !== products[0].width_mm ||
          displayed.depth_mm !== products[0].depth_mm ||
          displayed.height_mm !== products[0].height_mm))
    )
      return "선택한 상품의 재고·가격 또는 추천 근거가 바뀌었습니다. 상품 목록을 다시 확인해 주세요.";
    if (!state.picks[role]) draft = reducer(draft, { type: "PICK", product: products[0] });
  }
  if (
    Object.keys(draft.own).some(
      (role) => !draft.items.some((item) => item.role === role && !item.sku),
    )
  )
    return "보유한 가구의 치수가 필요해요. 가구 이름과 너비×깊이×높이를 cm로 알려 주시면 함께 놓고 견적을 확인할게요.";
  const quote = quoteOf(draft);
  if (quote.missing.length || quote.left === null || quote.left < 0 || judge(draft).blocked)
    return "현재 방의 배치나 예산 조건을 만족하지 못했습니다. 가구 선택과 통로를 확인해 주세요.";
  return reducer(draft, { type: "GO", step: "quote" });
}

export function judge(state: ConsultState): Verdict {
  return evaluate(state.room, state.items, state.rules);
}

/* ── 새로고침해도 남게 ─────────────────────────────────────────────── */

const KEY = "buildwise.interior.v1";

export function saveDraft(owner: string, state: ConsultState) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ owner, state }));
  } catch {
    // 저장 공간을 못 쓰는 창에서도 상담은 된다.
  }
}

export function loadDraft(owner: string): ConsultState | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as {
      owner: string;
      state: ConsultState;
    } | null;
    if (saved?.owner !== owner || !STEPS.includes(saved.state.step)) return null;
    return {
      ...initialState(),
      ...saved.state,
      confirmedAt: saved.state.quoteId ? saved.state.confirmedAt : null,
    };
  } catch {
    return null;
  }
}

export function clearDraft() {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // 지울 것이 없다.
  }
}
