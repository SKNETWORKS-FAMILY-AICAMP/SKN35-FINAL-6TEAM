import { describe, expect, it } from "vitest";
import {
  angleToward,
  centerOf,
  DEFAULT_RULES,
  evaluate,
  footprint,
  inspect,
  outline,
  serverPlan,
  spun,
  turnedTo,
} from "./arrange";
import {
  boundsOf,
  normalAngle,
  polyInside,
  polysOverlap,
  rectPoly,
  squareClearance,
  turnedRect,
  turnedSize,
} from "./geometry";
import { initialState, migrate, reducer } from "./state";
import { ROLE_LABELS, windowSpan, type Placement, type Role, type Room } from "./types";

const room = (width = 3000, depth = 4000): Room => ({
  width,
  depth,
  height: 2300,
  openings: [
    { id: "door", kind: "door", wall: "south", offset: 100, width: 800, clear: 800 },
    { id: "window", kind: "window", wall: "north", offset: 900, width: 1200, clear: 0 },
  ],
});

const item = (
  role: Role,
  width: number,
  depth: number,
  at: Partial<Placement> = {},
): Placement => ({
  id: role,
  role,
  label: ROLE_LABELS[role],
  width,
  depth,
  height: 750,
  x: 0,
  y: 0,
  angle: 0,
  sku: null,
  color: "white",
  productType: null,
  ...at,
});

/** 가운데를 정해 놓는다 */
function centered(base: Placement, cx: number, cy: number, angle: number): Placement {
  const size = footprint({ ...base, angle });
  return { ...base, angle, x: cx - size.width / 2, y: cy - size.depth / 2 };
}

describe("도형 계산", () => {
  const diamond = turnedRect({ x: 0, y: 0 }, { x: -500, y: -500, width: 1000, depth: 1000 }, 45);

  it("변이 맞닿기만 한 네모는 겹치지 않는다", () => {
    const a = rectPoly({ x: 0, y: 0, width: 100, depth: 100 });
    expect(polysOverlap(a, rectPoly({ x: 100, y: 0, width: 100, depth: 100 }))).toBe(false);
    expect(polysOverlap(a, rectPoly({ x: 90, y: 10, width: 100, depth: 100 }))).toBe(true);
  });

  it("감싸는 네모 모서리에 놓인 것은 돌린 도형과 겹치지 않는다", () => {
    const box = boundsOf(diamond);
    expect(box.width).toBeCloseTo(1414.2, 0);
    const corner = rectPoly({ x: 450, y: 450, width: 200, depth: 200 });
    expect(polysOverlap(diamond, corner)).toBe(false);
    expect(polysOverlap(diamond, rectPoly({ x: 200, y: 200, width: 200, depth: 200 }))).toBe(true);
  });

  it("방 밖으로 나간 꼭짓점을 찾는다", () => {
    const shifted = diamond.map((at) => ({ x: at.x + 707, y: at.y + 800 }));
    expect(polyInside(shifted, { width: 2000, depth: 2000 })).toBe(true);
    const out = diamond.map((at) => ({ x: at.x + 600, y: at.y + 800 }));
    expect(polyInside(out, { width: 2000, depth: 2000 })).toBe(false);
  });

  it("정사각형 몸 기준 거리를 잰다", () => {
    expect(squareClearance({ x: 1000, y: 0 }, diamond)).toBeCloseTo(1000 - 707.1, 0);
    expect(squareClearance({ x: 0, y: 0 }, diamond)).toBe(0);
  });

  it("돌린 크기와 각도", () => {
    const size = turnedSize(1000, 500, 90);
    expect(size.width).toBeCloseTo(500);
    expect(size.depth).toBeCloseTo(1000);
    expect(normalAngle(-15)).toBe(345);
    expect(normalAngle(720)).toBe(0);
  });

  it("손잡이를 끈 쪽으로 앞이 보게 돌리고 15도에 붙인다", () => {
    expect(angleToward({ x: 0, y: 1 })).toBe(0);
    expect(angleToward({ x: -1, y: 0 })).toBe(90);
    expect(angleToward({ x: 0, y: -1 })).toBe(180);
    expect(angleToward({ x: 1, y: 0 })).toBe(270);
    expect(angleToward({ x: -1, y: 1.6 })).toBe(30);
    expect(angleToward({ x: -1, y: 1.6 }, true)).toBe(32);
  });
});

describe("비스듬히 놓은 가구", () => {
  const bed = item("bed", 900, 2000);
  const slanted = centered(bed, 1500, 2000, 45);

  it("90도 단위는 예전과 같은 네모를 쓰고, 그 밖의 각도만 꼭짓점을 쓴다", () => {
    expect(outline({ ...bed, angle: 90 })).toBeNull();
    expect(outline(slanted)).toHaveLength(4);
    const center = centerOf(slanted);
    expect(center.x).toBeCloseTo(1500);
    expect(center.y).toBeCloseTo(2000);
  });

  it("감싸는 네모 귀퉁이의 빈 자리에는 다른 가구를 놓을 수 있다", () => {
    const table = item("table", 400, 400, { x: 500, y: 1000 });
    const pair = (other: Placement) =>
      evaluate(room(), [slanted, other], DEFAULT_RULES).issues.filter(
        (issue) => issue.ids.includes("bed") && issue.ids.includes("table"),
      );
    expect(pair(table)).toEqual([]);
    expect(pair({ ...table, x: 1200, y: 1200 })).not.toEqual([]);
  });

  it("꼭짓점이 방 밖으로 나가면 걸린다", () => {
    const verdict = evaluate(room(), [{ ...slanted, x: -100 }], DEFAULT_RULES);
    expect(verdict.issues.some((issue) => issue.key === "outside:bed")).toBe(true);
  });

  it("가운데를 지키며 돌린다", () => {
    const start = item("bed", 900, 2000, { x: 1000, y: 1000 });
    const next = turnedTo(room(), start, 30);
    expect(next.angle).toBe(30);
    expect(centerOf(next).x).toBeCloseTo(centerOf(start).x, -1);
    expect(centerOf(next).y).toBeCloseTo(centerOf(start).y, -1);
    const back = turnedTo(room(), next, 0);
    expect(back).toMatchObject({ x: 1000, y: 1000, angle: 0 });
  });

  it("비스듬한 옷장도 문 여는 자리를 앞에 두고, 문에서 앞까지 길을 잰다", () => {
    const wardrobe = centered(item("wardrobe", 1000, 600), 1500, 1500, 45);
    const verdict = inspect(room(), [wardrobe], DEFAULT_RULES);
    const doors = verdict.floor.clear.find((area) => area.id === "wardrobe:doors");
    expect(doors?.shape).toHaveLength(4);
    const route = verdict.routes.find((found) => found.id === "wardrobe");
    expect(route?.width).toBeGreaterThan(0);
    expect(verdict.blocked).toBe(false);
  });

  it("비스듬한 책상의 의자 자리는 책상 앞면에 붙고 걸리지 않는다", () => {
    const desk = centered(item("desk", 1200, 600), 1500, 1500, 30);
    const chair = item("chair", 480, 500);
    const verdict = inspect(room(), [desk, chair], DEFAULT_RULES);
    const seat = verdict.floor.furniture.find((area) => area.id === "desk:seat");
    expect(seat?.shape).toHaveLength(4);
    expect(verdict.issues.filter((issue) => issue.key.startsWith("chair"))).toEqual([]);
  });

  it("비스듬한 가구 사이로 빠듯한 틈이면 길이 좁아진다", () => {
    const wide = inspect(room(), [slanted], DEFAULT_RULES);
    const desk = centered(item("desk", 1200, 600), 2500, 3200, 45);
    const narrow = inspect(room(), [slanted, desk], DEFAULT_RULES);
    const width = (verdict: typeof wide) =>
      Math.min(...verdict.routes.filter((route) => route.id === "bed").map((route) => route.width));
    expect(width(narrow)).toBeLessThanOrEqual(width(wide));
  });

  it("비스듬한 침대는 서버 규칙으로 넘기지 않는다", () => {
    const desk = item("desk", 1200, 600, { x: 1800, y: 0 });
    const straight = item("bed", 900, 2000, { x: 0, y: 1000 });
    const verdict = (items: Placement[]) => inspect(room(), items, DEFAULT_RULES);
    expect(serverPlan(room(), [straight, desk], verdict([straight, desk]))).not.toBeNull();
    expect(serverPlan(room(), [slanted, desk], verdict([slanted, desk]))).toBeNull();
  });
});

describe("창 높이와 예전 초안", () => {
  it("창은 천장을 넘지 않는다", () => {
    const window = room().openings[1];
    expect(windowSpan(window, 2300)).toEqual({ sill: 900, height: 1200 });
    expect(windowSpan({ ...window, sill: 1500, height: 1200 }, 2300)).toEqual({
      sill: 1500,
      height: 800,
    });
  });

  it("창 높이를 키우면 바닥에서 창까지를 줄이고, 그 반대도 천장 안에 맞춘다", () => {
    const windowOf = (state: ReturnType<typeof initialState>) =>
      state.room.openings.find((opening) => opening.id === "window");
    let state = reducer(initialState(), {
      type: "OPENING",
      id: "window",
      change: { height: 2000 },
    });
    expect(windowOf(state)).toMatchObject({ height: 2000, sill: 300 });
    state = reducer(state, { type: "OPENING", id: "window", change: { sill: 1000 } });
    expect(windowOf(state)).toMatchObject({ height: 1300, sill: 1000 });
  });

  it("바닥색은 그림만 바꾸고 확정한 견적을 풀지 않는다", () => {
    const confirmed = { ...initialState(), confirmedAt: "2026-12-08T10:00:00Z", quoteId: "q" };
    const next = reducer(confirmed, { type: "FLOOR", floor: "walnut" });
    expect(next.room.floor).toBe("walnut");
    expect(next.confirmedAt).toBe(confirmed.confirmedAt);
  });

  it("예전 초안의 turn 은 각도로, 높이 없는 창은 기본 높이로 읽는다", () => {
    const old = initialState();
    const legacy = {
      ...old,
      room: room(),
      items: [{ ...item("bed", 900, 2000), angle: undefined, turn: 3 }],
    } as unknown as typeof old;
    const next = migrate(legacy);
    expect(next.items[0].angle).toBe(270);
    expect("turn" in next.items[0]).toBe(false);
    expect(next.room.openings[1]).toMatchObject({ height: 1200, sill: 900 });
    expect(next.room.openings[0].height).toBeUndefined();
  });
});

describe("돌림 손잡이", () => {
  it("잡은 자리와 상관없이 끈 만큼 돌고 15도에 붙는다", () => {
    const down = { x: 0, y: 500 };
    const left = { x: -500, y: 0 };
    expect(spun(0, down, left)).toBe(90);
    expect(spun(30, down, left)).toBe(120);
    expect(spun(32, down, left)).toBe(120);
    expect(spun(32, down, left, true)).toBe(122);
    expect(spun(350, left, down)).toBe(255);
    expect(spun(0, down, { x: -100, y: 500 })).toBe(15);
  });
});
