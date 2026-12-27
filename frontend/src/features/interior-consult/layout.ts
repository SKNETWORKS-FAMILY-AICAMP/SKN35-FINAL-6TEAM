/**
 * 방 안 배치 검사. 서버의 `app.domains.interior.consultation.layout.check_layout` 과 같은 규칙이다.
 * 끌어 옮기는 동안 바로 답해야 해서 화면에서도 계산한다. 두 쪽이 같은 답을 내는지는
 * `data/fixtures/interior_layout_cases.json` 을 함께 읽는 시험으로 확인한다.
 * 비스듬히 돌린 가구는 꼭짓점(shape)으로 판정한다. 서버 규칙은 네모만 받으므로 그 경우는 화면에만 있다.
 */
import { polyInside, polysOverlap, rectPoly, type Poly } from "./geometry";

export interface Rect {
  x: number;
  y: number;
  width: number;
  depth: number;
}

export interface Area {
  id: string;
  name: string;
  /** 비스듬한 도형이면 감싸는 네모 */
  rect: Rect;
  /** 비스듬히 돌린 도형의 꼭짓점. 없으면 rect 그대로다 */
  shape?: Poly;
}

const right = (rect: Rect) => rect.x + rect.width;
const bottom = (rect: Rect) => rect.y + rect.depth;

export function overlaps(a: Rect, b: Rect) {
  return (
    Math.max(a.x, b.x) < Math.min(right(a), right(b)) &&
    Math.max(a.y, b.y) < Math.min(bottom(a), bottom(b))
  );
}

export function sharesEdge(a: Rect, b: Rect) {
  return (
    ((right(a) === b.x || right(b) === a.x) &&
      Math.max(a.y, b.y) < Math.min(bottom(a), bottom(b))) ||
    ((bottom(a) === b.y || bottom(b) === a.y) && Math.max(a.x, b.x) < Math.min(right(a), right(b)))
  );
}

export function inside(rect: Rect, room: { width: number; depth: number }) {
  return rect.x >= 0 && rect.y >= 0 && right(rect) <= room.width && bottom(rect) <= room.depth;
}

const shapeOf = (area: Pick<Area, "rect" | "shape">) => area.shape ?? rectPoly(area.rect);

/** 두 자리가 겹치는가. 둘 다 네모면 서버와 같은 네모 계산이다 */
export function areasOverlap(a: Pick<Area, "rect" | "shape">, b: Pick<Area, "rect" | "shape">) {
  return a.shape || b.shape ? polysOverlap(shapeOf(a), shapeOf(b)) : overlaps(a.rect, b.rect);
}

export function areaInside(
  area: Pick<Area, "rect" | "shape">,
  room: { width: number; depth: number },
) {
  return area.shape ? polyInside(area.shape, room) : inside(area.rect, room);
}

export type Issue =
  | { kind: "outside"; ids: [string] }
  | { kind: "overlap"; ids: [string, string] }
  | { kind: "chair"; ids: [string, string] }
  | { kind: "route"; ids: [string] }
  | { kind: "clear"; ids: [string, string] }
  | { kind: "narrow"; ids: []; width: number; wanted: number };

export interface LayoutInput {
  room: { width: number; depth: number };
  furniture: Area[];
  /** 문·창·서랍이 열리는 자리 */
  clear: Area[];
  /** 책상과 의자 자리의 짝 (furniture 안의 id) */
  chairs: [string, string][];
  passage: Area | null;
  wanted: number | null;
}

export function findIssues(input: LayoutInput): Issue[] {
  const { room, furniture, clear, chairs, passage, wanted } = input;
  const issues: Issue[] = [];
  for (const area of [...furniture, ...clear, ...(passage ? [passage] : [])]) {
    if (!areaInside(area, room)) issues.push({ kind: "outside", ids: [area.id] });
  }
  furniture.forEach((first, index) => {
    for (const second of furniture.slice(index + 1)) {
      if (areasOverlap(first, second)) issues.push({ kind: "overlap", ids: [first.id, second.id] });
    }
  });
  const byId = new Map(furniture.map((area) => [area.id, area]));
  for (const [desk, chair] of chairs) {
    const deskArea = byId.get(desk);
    const chairArea = byId.get(chair);
    // 비스듬한 책상의 의자 자리는 책상 앞면에 붙여 만들므로 따로 재지 않는다.
    if (
      deskArea &&
      chairArea &&
      !deskArea.shape &&
      !chairArea.shape &&
      !sharesEdge(chairArea.rect, deskArea.rect)
    )
      issues.push({ kind: "chair", ids: [desk, chair] });
  }
  for (const area of furniture) {
    if (passage && areasOverlap(area, passage)) issues.push({ kind: "route", ids: [area.id] });
    for (const zone of clear) {
      if (areasOverlap(area, zone)) issues.push({ kind: "clear", ids: [area.id, zone.id] });
    }
  }
  if (passage && wanted !== null) {
    const width = Math.min(passage.rect.width, passage.rect.depth);
    if (width < wanted) issues.push({ kind: "narrow", ids: [], width, wanted });
  }
  return issues;
}

/* ── 서버 규칙과 같은 입출력 ─────────────────────────────────────────── */

export type PlanRect = [x: number, y: number, width: number, depth: number];

/** 서버 `parse_plan` 이 받는 모양. 침대·책상 배치에만 쓴다. */
export interface BedroomPlan {
  room_mm: [number, number];
  bed: PlanRect;
  desk: PlanRect;
  chair_space: PlanRect;
  divider?: PlanRect | null;
  keep_clear: PlanRect[];
  passage: PlanRect;
}

const fromPlan = ([x, y, width, depth]: PlanRect): Rect => ({ x, y, width, depth });
export const toPlan = (rect: Rect): PlanRect => [rect.x, rect.y, rect.width, rect.depth];

export function checkBedroomPlan(plan: BedroomPlan, wanted: number | null = null) {
  const furniture: Area[] = [
    { id: "bed", name: "침대", rect: fromPlan(plan.bed) },
    { id: "desk", name: "책상", rect: fromPlan(plan.desk) },
    { id: "chair", name: "의자 사용 공간", rect: fromPlan(plan.chair_space) },
  ];
  if (plan.divider) furniture.push({ id: "divider", name: "파티션", rect: fromPlan(plan.divider) });
  const clear = plan.keep_clear.map((zone, index) => ({
    id: `clear-${index + 1}`,
    name: `개폐 구역 ${index + 1}`,
    rect: fromPlan(zone),
  }));
  const passage = { id: "passage", name: "통로", rect: fromPlan(plan.passage) };
  const names = new Map([...furniture, ...clear, passage].map((area) => [area.id, area.name]));
  const issues = findIssues({
    room: { width: plan.room_mm[0], depth: plan.room_mm[1] },
    furniture,
    clear,
    chairs: [["desk", "chair"]],
    passage,
    wanted,
  });
  const reasons = issues.map((issue) => {
    const [a, b] = issue.ids.map((id) => names.get(id));
    switch (issue.kind) {
      case "outside":
        return `${a} 영역이 방 안쪽 경계를 벗어납니다.`;
      case "overlap":
        return `${a} 영역과 ${b} 영역이 겹칩니다.`;
      case "chair":
        return "의자 사용 공간은 책상 가장자리의 일부와 맞닿아야 합니다.";
      case "route":
        return `${a} 영역이 통로를 침범합니다.`;
      case "clear":
        return `${a} 영역이 ${b}과 겹칩니다.`;
      case "narrow":
        return `입력한 통로 폭 ${issue.width}mm가 희망 폭 ${issue.wanted}mm보다 좁습니다.`;
    }
  });
  return {
    status: issues.length ? ("blocked" as const) : ("passed" as const),
    passage_mm: Math.min(plan.passage[2], plan.passage[3]),
    reasons,
  };
}
