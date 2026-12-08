import { describe, expect, it } from "vitest";
import {
  autoArrange,
  DEFAULT_RULES,
  evaluate,
  findSpot,
  footprint,
  gapsAround,
  passText,
  serverPlan,
  snap,
  turned,
  turnedTo,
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
  angle: 0,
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
    const right = item("sofa", 1270, 600, { x: 1730, y: 2000, angle: 180 });
    const verdict = evaluate(room(), [desk, left, right], DEFAULT_RULES);
    const route = verdict.routes.find((found) => found.id === "desk")!;
    expect(route.width).toBeGreaterThanOrEqual(420);
    expect(route.width).toBeLessThanOrEqual(430);
    expect(verdict.issues.some((issue) => issue.key === "narrow:desk")).toBe(true);
  });

  it("길이 막히면 폭이 0 이고 이유를 말한다", () => {
    const wall = item("sofa", 3000, 600, { y: 2000, angle: 180 });
    const verdict = evaluate(room(), [desk, wall], DEFAULT_RULES);
    expect(verdict.issues.find((issue) => issue.key === "narrow:desk")?.text).toContain("막혔어요");
  });

  describe("가구 앞이 막히면 옆에 설 수 있어도 닿은 것으로 치지 않는다", () => {
    const wide = room(4000, 4000);
    const sofa = item("sofa", 2000, 900, { x: 1000, y: 0 });
    const widths = (items: Placement[], id: string) =>
      evaluate(wide, items, DEFAULT_RULES).routes.find((route) => route.id === id)!.width;

    it.each([
      [0, 0],
      [100, 100],
      [400, 400],
      [600, 600],
    ])("소파 앞 %dmm 에 같은 너비 테이블", (gap, expected) => {
      const table = item("table", 2000, 600, { x: 1000, y: 900 + gap });
      expect(widths([sofa, table], "sofa")).toBe(expected);
    });

    it("앞면을 벽에 붙이면 길이 없다", () => {
      expect(widths([{ ...sofa, angle: 180 }], "sofa")).toBe(0);
      const closet = item("wardrobe", 1500, 600, { angle: 180, productType: "Wardrobe sliding" });
      expect(widths([closet], "wardrobe")).toBe(0);
    });

    it("미닫이 옷장 문 앞의 테이블을 잡아낸다", () => {
      const closet = item("wardrobe", 1500, 600, { productType: "Wardrobe sliding" });
      const table = item("table", 1500, 800, { y: 600 });
      expect(widths([closet, table], "wardrobe")).toBe(0);
    });

    it("테이블이 소파보다 좁아 한쪽 앞이 비면 거기로 앉는다", () => {
      const table = item("table", 900, 600, { x: 1000, y: 1000 });
      expect(widths([sofa, table], "sofa")).toBe(600);
    });
  });

  it("잰 폭을 그대로 말한다", () => {
    const narrowDoor = room();
    narrowDoor.openings[0] = { ...narrowDoor.openings[0], width: 600, clear: 600 };
    const rules = { ...DEFAULT_RULES, passage: 900 };
    const said = passText(evaluate(narrowDoor, [bed], rules), rules);
    expect(said).toContain("60cm 폭으로 걸어갈 수 있습니다");
    expect(said).not.toContain("90cm");
    const noDoor = { ...room(), openings: [] };
    expect(passText(evaluate(noDoor, [bed], rules), rules)).toContain("재지 않았습니다");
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
    const next = turned(room(), { ...bed, x: 2100, y: 0 }, 90);
    expect(footprint(next)).toMatchObject({ width: 2000, depth: 900, x: 1000 });
  });

  it("양쪽으로 돌리고, 정한 방향으로 바로 돌린다", () => {
    expect(turned(room(), bed, -90).angle).toBe(270);
    expect(turned(room(), { ...bed, angle: 270 }, 90).angle).toBe(0);
    expect(turned(room(), { ...bed, x: 1000, y: 1000 }).angle).toBe(15);
    expect(turned(room(), { ...bed, x: 1000, y: 1000 }, -15).angle).toBe(345);
    const facing = turnedTo(room(), { ...bed, x: 1000, y: 1000 }, 180);
    expect(facing.angle).toBe(180);
    // 가운데를 지키므로 반 바퀴 돌려도 자리는 그대로다.
    expect(footprint(facing)).toMatchObject({ x: 1000, y: 1000, width: 900, depth: 2000 });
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
  // 문 여는 자리를 지나가는 길로 넘기면 서버가 "개폐 영역이 통로와 겹친다"고 답한다.
  const [x, y, width, depth] = plan.passage;
  expect(
    plan.keep_clear.some(
      ([a, b, w, d]) => x < a + w && a < x + width && y < b + d && b < y + depth,
    ),
  ).toBe(false);
});

it("서버가 모르는 가구 때문에 막힌 배치는 넘기지 않는다", () => {
  const sofa = item("sofa", 1500, 800, { x: 300, y: 1800 });
  const items = [bed, desk, sofa];
  const verdict = evaluate(room(), items, DEFAULT_RULES);
  expect(verdict.blocked).toBe(true);
  expect(serverPlan(room(), items, verdict)).toBeNull();
});
