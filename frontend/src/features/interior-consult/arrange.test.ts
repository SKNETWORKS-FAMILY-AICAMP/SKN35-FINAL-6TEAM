import { describe, expect, it } from "vitest";
import {
  autoArrange,
  DEFAULT_RULES,
  evaluate,
  findSpot,
  footprint,
  gapsAround,
  serverPlan,
  snap,
  turned,
} from "./arrange";
import { checkBedroomPlan } from "./layout";
import { ROLE_LABELS, type Placement, type Role, type Room } from "./types";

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
  turn: 0,
  sku: null,
  color: "white",
  productType: null,
  ...at,
});

const bed = item("bed", 900, 2000);
const desk = item("desk", 1200, 600, { x: 1800, y: 0 });

describe("배치 판정", () => {
  it("빈 길이 원하는 폭보다 넓으면 걸리는 곳이 없다", () => {
    const verdict = evaluate(room(), [bed, desk], DEFAULT_RULES);
    expect(verdict.issues).toEqual([]);
    expect(verdict.narrowest?.width).toBe(DEFAULT_RULES.passage);
    expect(verdict.routes.map((route) => route.id).sort()).toEqual(["bed", "desk"]);
  });

  it("두 가구 사이 틈의 폭을 1cm 안에서 잰다", () => {
    // 왼쪽 옷장과 오른쪽 소파 사이 430mm 가 책상으로 가는 유일한 길이다.
    const left = item("wardrobe", 1300, 600, { y: 2000, productType: "Wardrobe sliding" });
    const right = item("sofa", 1270, 600, { x: 1730, y: 2000, turn: 2 });
    const verdict = evaluate(room(), [desk, left, right], DEFAULT_RULES);
    const route = verdict.routes.find((found) => found.id === "desk")!;
    expect(route.width).toBeGreaterThanOrEqual(420);
    expect(route.width).toBeLessThanOrEqual(430);
    expect(verdict.issues.some((issue) => issue.key === "narrow:desk")).toBe(true);
  });

  it("길이 막히면 폭이 0 이고 이유를 말한다", () => {
    const wall = item("sofa", 3000, 600, { y: 2000, turn: 2 });
    const verdict = evaluate(room(), [desk, wall], DEFAULT_RULES);
    expect(verdict.issues.find((issue) => issue.key === "narrow:desk")?.text).toContain("막혔어요");
  });

  it("문 여는 자리와 천장 높이를 본다", () => {
    const blocking = { ...bed, x: 0, y: 2000, height: 2400 };
    const texts = evaluate(room(), [blocking], DEFAULT_RULES).issues.map((issue) => issue.text);
    expect(texts).toContain("침대가 방문 여는 자리를 막아요.");
    expect(texts.some((text) => text.includes("천장"))).toBe(true);
  });

  it("의자는 책상 앞 자리에 들어가 따로 자리를 차지하지 않는다", () => {
    const chair = item("chair", 450, 500, { x: 1000, y: 1000 });
    const verdict = evaluate(room(), [bed, desk, chair], DEFAULT_RULES);
    expect(verdict.floor.furniture.map((area) => area.id)).toEqual(["bed", "desk", "desk:seat"]);
  });
});

describe("자리 찾기", () => {
  it("작은 방에 침대·책상·옷장을 걸리지 않게 놓는다", () => {
    const items = [bed, item("desk", 1000, 500), item("wardrobe", 1000, 600)];
    const found = autoArrange(room(2700, 3300), items, DEFAULT_RULES);
    expect(found).not.toBeNull();
    expect(evaluate(room(2700, 3300), found!, DEFAULT_RULES).blocked).toBe(false);
    expect(found!.map((placed) => placed.id)).toEqual(items.map((placed) => placed.id));
  });

  it("들어갈 수 없으면 없다고 한다", () => {
    expect(autoArrange(room(1800, 2000), [item("sofa", 3280, 2570)], DEFAULT_RULES)).toBeNull();
  });

  it("다른 가구를 그대로 두고 빈 자리를 고른다", () => {
    const placed = findSpot(room(), [bed], item("desk", 1200, 600), DEFAULT_RULES)!;
    expect(evaluate(room(), [bed, placed], DEFAULT_RULES).blocked).toBe(false);
  });

  it("한 번 찾는 데 오래 걸리지 않는다", () => {
    const items = [bed, desk, item("wardrobe", 1500, 600), item("table", 800, 800)];
    const from = performance.now();
    autoArrange(room(), items, DEFAULT_RULES);
    expect(performance.now() - from).toBeLessThan(3000);
  });
});

describe("옮기기", () => {
  it("벽과 옆 가구에 붙고 방 밖으로 나가지 않는다", () => {
    expect(snap(room(), [bed], { ...bed, x: 37, y: -400 })).toMatchObject({ x: 0, y: 0 });
    expect(snap(room(), [bed, desk], { ...desk, x: 940, y: 400 }).x).toBe(900);
  });

  it("돌리면 가로세로가 바뀌고 방 안에 남는다", () => {
    const next = turned(room(), { ...bed, x: 2100, y: 0 });
    expect(footprint(next)).toMatchObject({ width: 2000, depth: 900, x: 1000 });
  });

  it("벽과 가구까지 거리를 잰다", () => {
    const gaps = gapsAround(room(), [bed, desk], desk);
    expect(gaps.find((gap) => gap.side === "west")).toEqual({
      side: "west",
      distance: 900,
      to: "침대",
    });
    expect(gaps.find((gap) => gap.side === "east")?.distance).toBe(0);
  });
});

it("서버에 넘기는 배치는 서버 규칙으로도 같은 판정을 받는다", () => {
  const items = [bed, desk];
  const verdict = evaluate(room(), items, DEFAULT_RULES);
  const plan = serverPlan(room(), items, verdict)!;
  expect(checkBedroomPlan(plan, DEFAULT_RULES.passage)).toEqual({
    status: "passed",
    passage_mm: DEFAULT_RULES.passage,
    reasons: [],
  });
  expect(serverPlan(room(), [bed], evaluate(room(), [bed], DEFAULT_RULES))).toBeNull();
});
