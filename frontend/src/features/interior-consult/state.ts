/** 가구 상담 한 건의 화면 상태. 서버에 저장하지 않고 이 탭에만 둔다. */
import {
  autoArrange,
  clampTo,
  copyNumber,
  DEFAULT_RULES,
  evaluate,
  inspect,
  findSpot,
  wallLength,
  type ArrangeRules,
  type Verdict,
} from "./arrange";
import { placeOpening, separateOpenings, settleOpening } from "./openings";
import { ROOM_MAX, ROOM_MIN, type Needs } from "./parseNeeds";
import type { Answer, SourceNote } from "./data/source";
import {
  ROLE_LABELS,
  ROLES,
  type FloorFinish,
  type Opening,
  type Placement,
  type Product,
  type Role,
  type Room,
  type Size,
  WINDOW_HEIGHT,
  WINDOW_SILL,
  windowSpan,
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
  /** 같은 상품을 몇 개 놓는가. 없으면 1 */
  count: Partial<Record<Role, number>>;
  recommendedSources: SourceNote[] | null;
  budget: number | null;
  rules: ArrangeRules;
  picks: Partial<Record<Role, Product>>;
  items: Placement[];
  /** 자동 배치를 누르기 전 자리. 되돌릴 때 쓴다 */
  beforeAuto: Placement[] | null;
  confirmedAt: string | null;
  /** 확인했던 견적이 그 뒤 바뀌어 풀렸다. 다시 확인하면 꺼진다 */
  reconfirm: boolean;
}

export const EXAMPLE_ROOM: Room = {
  width: 3000,
  depth: 4000,
  height: 2300,
  openings: [
    { id: "door", kind: "door", wall: "south", offset: 150, width: 800, clear: 800 },
    {
      id: "window",
      kind: "window",
      wall: "north",
      offset: 850,
      width: 1300,
      clear: 0,
      height: WINDOW_HEIGHT,
      sill: WINDOW_SILL,
    },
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
  count: {},
  recommendedSources: null,
  budget: null,
  rules: DEFAULT_RULES,
  picks: {},
  items: [],
  beforeAuto: null,
  confirmedAt: null,
  reconfirm: false,
});

export type ConsultAction =
  | { type: "GO"; step: Step }
  | { type: "ROOM"; size: Partial<Size>; measured?: boolean }
  | { type: "OPENING"; id: string; change: Partial<Opening> | null }
  | { type: "FLOOR"; floor: FloorFinish }
  | { type: "BUY"; role: Role; on: boolean }
  | { type: "OWN"; role: Role; size: Partial<Size> | null }
  | { type: "COUNT"; role: Role; count: number }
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
    angle: 0,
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
    angle: 0,
    sku: null,
    color: "oak",
    productType: null,
  };
}

/** 한 종류에 놓을 수 있는 개수 */
export const MAX_COUNT = 4;

export const countOf = (state: Pick<ConsultState, "count">, role: Role) => state.count[role] ?? 1;

/** k번째 사본. 첫 개는 id 가 종류 이름 그대로이고, 그다음은 "chair-2" · "의자 2" */
function copyOf(base: Placement, k: number): Placement {
  return k === 1 ? base : { ...base, id: `${base.role}-${k}`, label: `${base.label} ${k}` };
}

/**
 * 한 종류를 n개 놓는다. 넘치는 번호는 뺀다.
 * keep 이면 이미 있는 사본은 그대로 두고 새 번호만 빈 자리에 놓는다(개수만 바꿀 때).
 */
function placeCopies(
  state: ConsultState,
  base: Placement,
  n: number,
  { keep = false } = {},
): Placement[] {
  let items = state.items.filter((other) => other.role !== base.role || copyNumber(other.id) <= n);
  for (let k = 1; k <= n; k++) {
    const copy = copyOf(base, k);
    if (keep && items.some((other) => other.id === copy.id)) continue;
    items = place({ ...state, items }, copy);
  }
  return items;
}

/** 같은 가구(id)가 있으면 그 자리에, 없으면 빈 자리를 찾아 놓는다. 빈 자리가 없으면 방 가운데. */
export function place(state: ConsultState, item: Placement): Placement[] {
  const before = state.items.find((other) => other.id === item.id);
  const others = state.items.filter((other) => other.id !== item.id);
  if (before) {
    const kept = clampTo(state.room, { ...item, x: before.x, y: before.y, angle: before.angle });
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
  // 순서는 지킨다. 사본 번호와 목록 순서가 어긋나지 않게.
  const next = before
    ? state.items.map((other) => (other === before ? found : other))
    : [...others, found];
  // 다른 가구를 옮기면 걸리지 않게 놓을 수 있으면 그렇게 한다. 고객이 자리를 잡은 뒤에는 하지 않는다.
  if (!before && evaluate(state.room, next, state.rules).blocked)
    return autoArrange(state.room, next, state.rules, { nodes: 3000, checks: 30 }) ?? next;
  return next;
}

/** 창 높이를 바꾸면 바닥에서 창까지를, 그 반대면 창 높이를 줄여 천장 안에 맞춘다 */
function fitWindow(opening: Opening, change: Partial<Opening>, ceiling: number): Opening {
  if (opening.kind !== "window") return opening;
  let { height = WINDOW_HEIGHT, sill = WINDOW_SILL } = opening;
  if (change.height !== undefined) sill = Math.max(0, Math.min(sill, ceiling - height));
  else if (change.sill !== undefined) height = Math.min(height, ceiling - sill);
  return { ...opening, height, sill };
}

/** tidy 는 문·창을 비켜 놓는 방법. 고객이 위치를 적는 중에는 옮기지 않는다 */
function withRoom(
  state: ConsultState,
  room: Room,
  tidy: (room: Room) => Room = (same) => same,
): ConsultState {
  const openings = room.openings.map((opening) => {
    const long = wallLength(opening.wall, room);
    const width = Math.min(opening.width, long);
    const fitted = {
      ...opening,
      width,
      offset: Math.min(Math.max(0, opening.offset), long - width),
    };
    return opening.kind === "window" ? { ...fitted, ...windowSpan(opening, room.height) } : fitted;
  });
  const next = tidy({ ...room, openings });
  return {
    ...state,
    room: next,
    items: state.items.map((item) => clampTo(next, item)),
    beforeAuto: null,
  };
}

/** 조건이 바뀌면 확정한 견적은 더 이상 이 배치의 견적이 아니다 */
const reopened = (state: ConsultState): ConsultState =>
  state.confirmedAt ? { ...state, confirmedAt: null, quoteId: null, reconfirm: true } : state;

export function reducer(state: ConsultState, action: ConsultAction): ConsultState {
  switch (action.type) {
    case "GO":
      return canOpen(state, action.step) ? { ...state, step: action.step } : state;
    case "ROOM":
      return reopened({
        ...withRoom(state, { ...state.room, ...action.size }, separateOpenings),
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
      const before = openings.find((opening) => opening.id === action.id);
      const exists = Boolean(before);
      const change = action.change;
      const next =
        change === null
          ? openings.filter((opening) => opening.id !== action.id)
          : exists
            ? openings.map((opening) =>
                opening.id === action.id
                  ? fitWindow({ ...opening, ...change }, change, state.room.height)
                  : opening,
              )
            : [
                ...openings,
                {
                  ...EXAMPLE_ROOM.openings.find((opening) => opening.id === action.id)!,
                  ...action.change,
                },
              ];
      // 새로 달거나 벽을 바꾸면 원래 위치 값이 그 벽에서는 뜻이 없으니, 겹치면 빈 자리로 옮긴다.
      const tidy = !before
        ? (room: Room) => placeOpening(room, action.id)
        : action.change?.wall && action.change.wall !== before.wall
          ? (room: Room) => settleOpening(room, action.id)
          : undefined;
      return reopened(withRoom(state, { ...state.room, openings: next }, tidy));
    }
    case "FLOOR":
      // 바닥색은 배치와 견적을 바꾸지 않으니 확정을 풀지 않는다.
      return { ...state, room: { ...state.room, floor: action.floor } };
    case "BUY": {
      const { role, on } = action;
      if (on === state.buy.includes(role)) return state;
      const own = { ...state.own };
      const picks = { ...state.picks };
      const count = { ...state.count };
      delete own[role];
      delete picks[role];
      if (!on) delete count[role];
      return reopened({
        ...state,
        own,
        picks,
        count,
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
      // 크기를 다 적기 전에는 방에 놓지 않는다. 개수는 '집에 있어요'를 풀 때만 지운다.
      if (!size?.width || !size.depth || !size.height) {
        const count = { ...state.count };
        if (!size) delete count[role];
        return reopened({
          ...base,
          count,
          items: state.items.filter((item) => item.role !== role),
        });
      }
      const full = { width: size.width, depth: size.depth, height: size.height };
      return reopened({
        ...base,
        items: placeCopies(state, ownPlacement(role, full), countOf(state, role)),
      });
    }
    case "COUNT": {
      const { role } = action;
      const count = Math.min(MAX_COUNT, Math.max(1, Math.round(action.count)));
      if (count === countOf(state, role)) return state;
      const next = { ...state, count: { ...state.count, [role]: count } };
      const product = state.picks[role];
      const own = state.own[role];
      const base = product
        ? productPlacement(product)
        : own?.width && own.depth && own.height
          ? ownPlacement(role, { width: own.width, depth: own.depth, height: own.height })
          : null;
      return reopened({
        ...next,
        items: base ? placeCopies(next, base, count, { keep: true }) : state.items,
        beforeAuto: null,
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
        items: item
          ? placeCopies(state, item, countOf(state, role))
          : state.items.filter((other) => other.role !== role),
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
      return { ...state, confirmedAt: action.at, quoteId: action.quoteId, reconfirm: false };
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
  quantity: number;
}

export function quoteOf(state: ConsultState) {
  const lines: QuoteLine[] = state.buy.flatMap((role) => {
    const product = state.picks[role];
    return product ? [{ role, product, quantity: countOf(state, role) }] : [];
  });
  const total = lines.reduce((sum, line) => sum + line.product.price * line.quantity, 0);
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
        (p.stock ?? 0) >= countOf(state, role) &&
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
  return inspect(state.room, state.items, state.rules);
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
    return migrate({
      ...initialState(),
      ...saved.state,
      confirmedAt: saved.state.quoteId ? saved.state.confirmedAt : null,
    });
  } catch {
    return null;
  }
}

/** 예전 초안: 가구는 90도 횟수(turn)로, 창은 높이 없이, 개수 없이 저장했다 */
export function migrate(state: ConsultState): ConsultState {
  const upgrade = (item: Placement) => {
    const old = item as Placement & { turn?: number };
    if (typeof old.angle === "number") return item;
    const { turn, ...rest } = old;
    return { ...rest, angle: ((turn ?? 0) % 4) * 90 };
  };
  return {
    ...state,
    count: state.count ?? {},
    room: {
      ...state.room,
      openings: state.room.openings.map((opening) =>
        opening.kind === "window"
          ? {
              ...opening,
              height: opening.height ?? WINDOW_HEIGHT,
              sill: opening.sill ?? WINDOW_SILL,
            }
          : opening,
      ),
    },
    items: state.items.map(upgrade),
    beforeAuto: state.beforeAuto?.map(upgrade) ?? null,
  };
}

export function clearDraft() {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // 지울 것이 없다.
  }
}
