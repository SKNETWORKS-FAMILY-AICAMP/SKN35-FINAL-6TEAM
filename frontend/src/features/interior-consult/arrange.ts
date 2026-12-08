/**
 * 놓인 가구에서 바닥 자리·의자 자리·문 여는 자리를 만들고, 걸리는 곳과 걸어갈 길을 판정한다.
 * 자동 배치는 벽을 따라 자리를 찾는 규칙이다. AI 를 부르지 않는다.
 * 가구는 아무 각도로 돌릴 수 있다. 90도 단위면 네모로, 그 밖의 각도는 꼭짓점으로 잰다.
 */
import {
  boundsOf,
  isQuarter,
  normalAngle,
  turnedRect,
  turnedSize,
  turnPoint,
  type Poly,
} from "./geometry";
import {
  areaInside,
  areasOverlap,
  checkBedroomPlan,
  findIssues,
  overlaps,
  toPlan,
  type Area,
  type Issue,
  type Rect,
} from "./layout";
import { openingClashes } from "./openings";
import { findRoutes, type Destination, type Front, type Point, type Route } from "./route";
import {
  cm,
  WALL_LABELS,
  type Opening,
  type Placement,
  type Room,
  type Size,
  type Turn,
} from "./types";

/** 끌거나 화살표로 옮길 때의 한 칸 */
export const GRID = 50;
const CHAIR_WIDTH = 600;

export interface ArrangeRules {
  /** 지나다닐 폭 */
  passage: number;
  /** 의자를 빼고 앉을 깊이 */
  chairDepth: number;
  /** 여닫이 옷장 문을 열 깊이 */
  wardrobeDepth: number;
}

export const DEFAULT_RULES: ArrangeRules = { passage: 600, chairDepth: 700, wardrobeDepth: 500 };

type Placed = Pick<Placement, "x" | "y" | "angle" | "width" | "depth">;

/** 90도 단위 각도의 돌린 횟수. 0 이면 앞이 아래를 본다 */
export const turnOf = (angle: number) => (Math.round(normalAngle(angle) / 90) % 4) as Turn;

/**
 * 가구를 감싸는 네모. x, y 는 이 네모의 왼쪽 위다.
 * 90도 단위면 가구 바닥 자리 그대로이고, 비스듬하면 꼭짓점을 감싼다.
 */
export function footprint(item: Placed): Rect {
  if (isQuarter(item.angle)) {
    const sideways = turnOf(item.angle) % 2 === 1;
    return {
      x: item.x,
      y: item.y,
      width: sideways ? item.depth : item.width,
      depth: sideways ? item.width : item.depth,
    };
  }
  return { x: item.x, y: item.y, ...turnedSize(item.width, item.depth, item.angle) };
}

export function centerOf(item: Placed): Point {
  const rect = footprint(item);
  return { x: rect.x + rect.width / 2, y: rect.y + rect.depth / 2 };
}

/** 가구 기준 네모(가운데 0, 0, 앞이 +y)를 방 좌표 꼭짓점으로 */
function localToRoom(item: Placed, local: Rect): Poly {
  return turnedRect(centerOf(item), local, normalAngle(item.angle));
}

/** 비스듬한 가구의 꼭짓점. 90도 단위면 null */
export function outline(item: Placed): Poly | null {
  if (isQuarter(item.angle)) return null;
  return localToRoom(item, {
    x: -item.width / 2,
    y: -item.depth / 2,
    width: item.width,
    depth: item.depth,
  });
}

/** 바닥 자리: 감싸는 네모와, 비스듬하면 꼭짓점 */
const spaceOf = (item: Placed): Pick<Area, "rect" | "shape"> => {
  const shape = outline(item);
  return shape ? { rect: footprint(item), shape } : { rect: footprint(item) };
};

/** 가구 앞쪽(서랍·문·앉는 쪽)에 붙은 네모. 폭은 가구 앞면 가운데에 맞춘다 */
function frontZone(item: Placement, width: number, reach: number): Pick<Area, "rect" | "shape"> {
  if (!isQuarter(item.angle)) {
    const shape = localToRoom(item, { x: -width / 2, y: item.depth / 2, width, depth: reach });
    return { rect: boundsOf(shape), shape };
  }
  const turn = turnOf(item.angle);
  const rect = footprint(item);
  const along = turn % 2 === 1 ? rect.depth : rect.width;
  const start = Math.round((along - width) / 2);
  switch (turn) {
    case 0:
      return { rect: { x: rect.x + start, y: rect.y + rect.depth, width, depth: reach } };
    case 1:
      return { rect: { x: rect.x - reach, y: rect.y + start, width: reach, depth: width } };
    case 2:
      return { rect: { x: rect.x + start, y: rect.y - reach, width, depth: reach } };
    case 3:
      return { rect: { x: rect.x + rect.width, y: rect.y + start, width: reach, depth: width } };
  }
}

export function openingRect(opening: Opening, room: Size): Rect | null {
  if (!opening.clear) return null;
  const { wall, offset, width, clear } = opening;
  switch (wall) {
    case "north":
      return { x: offset, y: 0, width, depth: clear };
    case "south":
      return { x: offset, y: room.depth - clear, width, depth: clear };
    case "west":
      return { x: 0, y: offset, width: clear, depth: width };
    case "east":
      return { x: room.width - clear, y: offset, width: clear, depth: width };
  }
}

export const wallLength = (wall: Opening["wall"], room: Size) =>
  wall === "north" || wall === "south" ? room.width : room.depth;

const sliding = (item: Placement) => /sliding|미닫이/i.test(item.productType ?? "");
const openShelf = (item: Placement) =>
  /without|open|reach-in|no door/i.test(item.productType ?? "");

/** 앞으로 문을 열어야 하는 옷장인가 */
export const swingsOpen = (item: Placement) =>
  item.role === "wardrobe" && !sliding(item) && !openShelf(item);

/** 같은 종류의 몇 번째 사본인가. 첫 개는 id 가 종류 이름 그대로라 1, 그다음은 "chair-2" 처럼 붙는다 */
export const copyNumber = (id: string) => Number(/-(\d+)$/.exec(id)?.[1] ?? 1);

/**
 * 책상과 같이 쓰는 의자는 따로 놓지 않고 책상 앞 의자 자리에 그린다.
 * 같은 번호끼리 짝짓는다(책상 2 와 의자 2). 책상보다 많은 의자는 따로 놓는 가구다.
 * 돌려주는 것은 책상 id 에서 의자로 가는 표.
 */
export function seatedChairs(items: Placement[]): Map<string, Placement> {
  const desks = new Map(
    items.filter((item) => item.role === "desk").map((desk) => [copyNumber(desk.id), desk]),
  );
  const seated = new Map<string, Placement>();
  for (const chair of items) {
    const desk = chair.role === "chair" ? desks.get(copyNumber(chair.id)) : undefined;
    if (desk) seated.set(desk.id, chair);
  }
  return seated;
}

/** 책상 앞에 앉는 의자들. 따로 놓는 가구에서 뺄 때 쓴다 */
export const seatedSet = (items: Placement[]) => new Set(seatedChairs(items).values());

/** 이 의자가 앉을 책상. 짝이 없으면 null */
export function deskOf(items: Placement[], chair: Placement): Placement | null {
  if (chair.role !== "chair") return null;
  return (
    items.find((item) => item.role === "desk" && copyNumber(item.id) === copyNumber(chair.id)) ??
    null
  );
}

export const chairZoneId = (deskId: string) => `${deskId}:seat`;

export interface Floor {
  furniture: Area[];
  clear: Area[];
  chairs: [string, string][];
}

export function floorOf(room: Room, items: Placement[], rules: ArrangeRules): Floor {
  const furniture: Area[] = [];
  const clear: Area[] = [];
  const chairs: [string, string][] = [];
  const seated = seatedChairs(items);
  const sitting = new Set(seated.values());
  for (const item of items) {
    if (sitting.has(item)) continue;
    furniture.push({ id: item.id, name: item.label, ...spaceOf(item) });
    if (item.role === "desk") {
      const chair = seated.get(item.id);
      const width = Math.max(chair?.width ?? 0, CHAIR_WIDTH);
      const id = chairZoneId(item.id);
      furniture.push({
        id,
        name: "의자 자리",
        ...frontZone(item, width, Math.max(rules.chairDepth, chair?.depth ?? 0)),
      });
      chairs.push([item.id, id]);
    }
    if (rules.wardrobeDepth && swingsOpen(item)) {
      clear.push({
        id: `${item.id}:doors`,
        name: `${item.label} 문 여는 자리`,
        ...frontZone(item, item.width, rules.wardrobeDepth),
      });
    }
  }
  for (const opening of room.openings) {
    const rect = openingRect(opening, room);
    if (rect)
      clear.push({
        id: opening.id,
        name: opening.kind === "door" ? "방문 여는 자리" : "창 여는 자리",
        rect,
      });
  }
  return { furniture, clear, chairs };
}

/** 문 바로 안쪽에 사람이 서는 자리 */
export function doorPoint(room: Room): (Point & { width: number }) | null {
  const door = room.openings.find((opening) => opening.kind === "door");
  if (!door) return null;
  const middle = door.offset + door.width / 2;
  const half = door.width / 2;
  const at = {
    north: { x: middle, y: half },
    south: { x: middle, y: room.depth - half },
    west: { x: half, y: middle },
    east: { x: room.width - half, y: middle },
  }[door.wall];
  return { ...at, width: door.width };
}

function sideEdges(rect: Rect): Record<Front["side"], Rect> {
  return {
    north: { x: rect.x, y: rect.y, width: rect.width, depth: 0 },
    south: { x: rect.x, y: rect.y + rect.depth, width: rect.width, depth: 0 },
    west: { x: rect.x, y: rect.y, width: 0, depth: rect.depth },
    east: { x: rect.x + rect.width, y: rect.y, width: 0, depth: rect.depth },
  };
}

/** 가구 기준 변 이름(앞이 south)에 맞춰 이 가구에서 사람이 설 수 있는 변인가 */
function usableSide(item: Placement, side: Front["side"]) {
  if (item.role === "wardrobe" || item.role === "sofa") return side === "south";
  return !((item.role === "desk" || item.role === "bed") && side === "north");
}

const LOCAL_SIDES = ["north", "east", "south", "west"] as const;
const LOCAL_OUT: Record<Front["side"], Point> = {
  north: { x: 0, y: -1 },
  east: { x: 1, y: 0 },
  south: { x: 0, y: 1 },
  west: { x: -1, y: 0 },
};

/** 비스듬한 도형(가구 기준 순서의 꼭짓점)의 변. 변 이름은 가구 기준이다 */
function slantedFronts(item: Placement, shape: Poly): Front[] {
  const angle = normalAngle(item.angle);
  const zero = { x: 0, y: 0 };
  return LOCAL_SIDES.flatMap((side, index) => {
    if (!usableSide(item, side)) return [];
    const a = shape[index];
    const b = shape[(index + 1) % 4];
    const out = turnPoint(zero, LOCAL_OUT[side], angle);
    const roomSide =
      Math.abs(out.x) >= Math.abs(out.y)
        ? out.x > 0
          ? "east"
          : "west"
        : out.y > 0
          ? "south"
          : "north";
    return [{ edge: boundsOf([a, b]), side: roomSide, line: { a, b, out } }];
  });
}

/** 가구를 쓰려면 사람이 앞에 서야 하는 변 */
function destinations(floor: Floor, items: Placement[]): Destination[] {
  const sitting = seatedSet(items);
  return items
    .filter((item) => !sitting.has(item))
    .map((item) => {
      const zone =
        item.role === "desk"
          ? floor.furniture.find((area) => area.id === chairZoneId(item.id))
          : undefined;
      const shape = zone ? zone.shape : outline(item);
      if (shape) return { id: item.id, fronts: slantedFronts(item, shape) };
      const turn = turnOf(item.angle);
      const edges = sideEdges(zone?.rect ?? footprint(item));
      const front = (["south", "west", "north", "east"] as const)[turn];
      const back = (["north", "east", "south", "west"] as const)[turn];
      const usable = (["north", "east", "south", "west"] as const).filter((side) =>
        item.role === "wardrobe" || item.role === "sofa"
          ? side === front
          : !((item.role === "desk" || item.role === "bed") && side === back),
      );
      return { id: item.id, fronts: usable.map((side) => ({ edge: edges[side], side })) };
    });
}

export interface Verdict {
  floor: Floor;
  issues: LayoutIssue[];
  routes: Route[];
  /** 문에서 가구까지 가는 길 가운데 가장 좁은 곳. 문이 없거나 놓인 가구가 없으면 null */
  narrowest: Route | null;
  /** 길을 이 폭까지 쟀다. 방문이 원하는 폭보다 좁으면 방문 폭이다. 방문이 없으면 null */
  wanted: number | null;
  blocked: boolean;
}

export interface LayoutIssue {
  key: string;
  /** 빨갛게 표시할 가구·자리 */
  ids: string[];
  text: string;
}

export function evaluate(room: Room, items: Placement[], rules: ArrangeRules): Verdict {
  const floor = floorOf(room, items, rules);
  const names = new Map([...floor.furniture, ...floor.clear].map((area) => [area.id, area.name]));
  const issues: LayoutIssue[] = findIssues({
    room,
    ...floor,
    passage: null,
    wanted: null,
  }).map((issue) => ({
    key: `${issue.kind}:${issue.ids.join("+")}`,
    ids: [...issue.ids],
    text: issueText(issue, names),
  }));
  for (const item of items) {
    if (item.height > room.height)
      issues.push({
        key: `tall:${item.id}`,
        ids: [item.id],
        text: `${item.label} 높이 ${cm(item.height)}cm가 천장 ${cm(room.height)}cm보다 높아요.`,
      });
  }
  const door = doorPoint(room);
  const wanted = door ? Math.min(rules.passage, door.width) : rules.passage;
  const routes =
    door && items.length
      ? findRoutes({
          room,
          blocks: floor.furniture,
          start: door,
          destinations: destinations(floor, items),
          wanted,
        })
      : [];
  const narrowest = routes.reduce<Route | null>(
    (worst, route) => (!worst || route.width < worst.width ? route : worst),
    null,
  );
  for (const route of routes) {
    if (route.width >= wanted) continue;
    const name = items.find((item) => item.id === route.id)?.label ?? "가구";
    issues.push({
      key: `narrow:${route.id}`,
      ids: [route.id],
      text: route.width
        ? `문에서 ${name} 앞까지 가장 좁은 곳이 ${cm(route.width)}cm예요. 원하신 폭은 ${cm(wanted)}cm입니다.`
        : `문에서 ${name} 앞까지 갈 길이 막혔어요.`,
    });
  }
  return {
    floor,
    issues,
    routes,
    narrowest,
    wanted: door ? wanted : null,
    blocked: issues.length > 0,
  };
}

const OPENING_NAMES = { door: "문", window: "창" } as const;

/**
 * 화면에 보이는 판정. 가구 판정에 문과 창이 겹친 것까지 더한다.
 * 자리 찾기는 evaluate 를 그대로 쓴다. 방 자체의 문제로 모든 자리가 막히면 안 된다.
 */
export function inspect(room: Room, items: Placement[], rules: ArrangeRules): Verdict {
  const verdict = evaluate(room, items, rules);
  const clashes = openingClashes(room).map(([a, b]) => ({
    key: `opening:${a.id}+${b.id}`,
    ids: [a.id, b.id],
    text: `${withAnd(OPENING_NAMES[a.kind])} ${withSubject(OPENING_NAMES[b.kind])} ${WALL_LABELS[a.wall]}에서 겹쳐요. 방 단계에서 자리를 바꿔 주세요.`,
  }));
  return clashes.length
    ? { ...verdict, issues: [...clashes, ...verdict.issues], blocked: true }
    : verdict;
}

/** 걸리는 곳이 없을 때, 무엇까지 쟀는지 */
export function passText({ wanted }: Verdict, rules: ArrangeRules) {
  if (wanted === null)
    return "가구끼리 겹치지 않습니다. 방문을 적지 않아서 걸어가는 길은 재지 않았습니다.";
  const text = `문이 열리고, 모든 가구 앞까지 ${cm(wanted)}cm 폭으로 걸어갈 수 있습니다.`;
  return wanted < rules.passage
    ? `${text} 방문 폭이 ${cm(wanted)}cm라 길도 그 폭까지만 쟀습니다.`
    : text;
}

function issueText(issue: Issue, names: Map<string, string>) {
  const [a, b] = issue.ids.map((id) => names.get(id) ?? "가구");
  switch (issue.kind) {
    case "outside":
      return `${withSubject(a)} 방 밖으로 나가요.`;
    case "overlap":
      return `${withAnd(a)} ${withSubject(b)} 겹쳐요.`;
    case "chair":
      return `의자 자리가 ${a}에서 떨어져 있어요.`;
    case "route":
      return `${withSubject(a)} 길을 막아요.`;
    case "clear":
      return `${withSubject(a)} ${withObject(b)} 막아요.`;
    case "narrow":
      return `지나갈 폭이 ${cm(issue.width)}cm예요.`;
  }
}

const closed = (word: string) => {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return code >= 0 && code <= 11171 && code % 28 !== 0;
};
export const withSubject = (word: string) => `${word}${closed(word) ? "이" : "가"}`;
export const withTopic = (word: string) => `${word}${closed(word) ? "은" : "는"}`;
export const withObject = (word: string) => `${word}${closed(word) ? "을" : "를"}`;
export const withAnd = (word: string) => `${word}${closed(word) ? "과" : "와"}`;

/* ── 자리 찾기 ─────────────────────────────────────────────────────── */

/** 크고 벽을 많이 쓰는 것부터 놓는다 */
const ORDER = ["bed", "wardrobe", "sofa", "desk", "table", "chair"];

/** 등을 벽에 붙인 자리. 모서리부터, 그다음 벽을 따라 10cm 씩 */
function wallSpots(room: Room, item: Placement): Pick<Placement, "x" | "y" | "angle">[] {
  const spots: (Pick<Placement, "x" | "y" | "angle"> & { order: number })[] = [];
  for (const turn of [0, 3, 1, 2] as Turn[]) {
    const { width, depth } = footprint({ ...item, x: 0, y: 0, angle: turn * 90 });
    const spanX = room.width - width;
    const spanY = room.depth - depth;
    if (spanX < 0 || spanY < 0) continue;
    const along = turn % 2 === 1 ? spanY : spanX;
    const steps = new Set([0, along]);
    for (let at = 100; at < along; at += 100) steps.add(at);
    for (const at of steps) {
      const edge = at === 0 || at === along ? 0 : 1;
      spots.push({
        angle: turn * 90,
        x: turn === 0 || turn === 2 ? at : turn === 1 ? spanX : 0,
        y: turn === 1 || turn === 3 ? at : turn === 2 ? spanY : 0,
        order: edge * 1000 + Math.min(at, along - at),
      });
    }
  }
  return spots.sort((a, b) => a.order - b.order);
}

function fits(room: Room, items: Placement[], rules: ArrangeRules) {
  const floor = floorOf(room, items, rules);
  const areas = [...floor.furniture, ...floor.clear];
  if (areas.some((area) => !areaInside(area, room))) return false;
  return !floor.furniture.some(
    (area, index) =>
      floor.furniture.slice(index + 1).some((other) => areasOverlap(area, other)) ||
      floor.clear.some((zone) => areasOverlap(area, zone)),
  );
}

/** 벽을 따라 설 자리가 있는지만 본다. 걸어가는 길은 놓은 뒤에 잰다 */
export function hasSpot(room: Room, items: Placement[], item: Placement, rules: ArrangeRules) {
  const others = items.filter((other) => other.id !== item.id);
  if (deskOf(others, item)) return true;
  return wallSpots(room, item).some((spot) => fits(room, [...others, { ...item, ...spot }], rules));
}

/** 다른 가구는 그대로 두고 이 가구가 설 자리 하나 */
export function findSpot(
  room: Room,
  items: Placement[],
  item: Placement,
  rules: ArrangeRules,
): Placement | null {
  const others = items.filter((other) => other.id !== item.id);
  if (deskOf(others, item)) return item;
  let first: Placement | null = null;
  let tried = 0;
  for (const spot of wallSpots(room, item)) {
    const placed = { ...item, ...spot };
    if (!fits(room, [...others, placed], rules)) continue;
    first ??= placed;
    if (!evaluate(room, [...others, placed], rules).blocked) return placed;
    tried += 1;
    if (tried >= 12) break;
  }
  return first;
}

/** 모든 가구를 다시 놓아 걸리는 곳이 없는 배치를 찾는다. 없으면 null */
export function autoArrange(
  room: Room,
  items: Placement[],
  rules: ArrangeRules,
  { nodes = 6000, checks = 60 } = {},
): Placement[] | null {
  const sitting = seatedSet(items);
  const queue = items
    .filter((item) => !sitting.has(item))
    .sort(
      (a, b) =>
        ORDER.indexOf(a.role) - ORDER.indexOf(b.role) || b.width * b.depth - a.width * a.depth,
    );
  if (queue.some((item) => item.height > room.height)) return null;
  const spots = queue.map((item) => wallSpots(room, item));
  let left = nodes;
  let remaining = checks;
  const place = (index: number, placed: Placement[]): Placement[] | null => {
    if (index === queue.length) {
      remaining -= 1;
      return evaluate(room, placed, rules).blocked ? null : placed;
    }
    for (const spot of spots[index]) {
      if (left <= 0 || remaining <= 0) return null;
      left -= 1;
      const next = [...placed, { ...queue[index], ...spot }];
      if (!fits(room, next, rules)) continue;
      const found = place(index + 1, next);
      if (found) return found;
    }
    return null;
  };
  const found = place(0, []);
  if (!found) return null;
  const byId = new Map(found.map((item) => [item.id, item]));
  return items.map((item) => byId.get(item.id) ?? item);
}

/** 이 가구를 더했을 때 다른 가구까지 옮겨서라도 들어가는가 */
export function canFit(room: Room, items: Placement[], rules: ArrangeRules) {
  return autoArrange(room, items, rules, { nodes: 1500, checks: 14 }) !== null;
}

/* ── 옮기기 ────────────────────────────────────────────────────────── */

export function clampTo(room: Room, item: Placement): Placement {
  const rect = footprint(item);
  // 비스듬한 가구는 감싸는 네모 폭이 소수라 끝을 내려 1mm 단위로 둔다.
  const limit = (value: number, max: number) =>
    max < 0 ? Math.round(max / 2) : Math.min(Math.max(value, 0), Math.floor(max));
  return {
    ...item,
    x: limit(Math.round(item.x), room.width - rect.width),
    y: limit(Math.round(item.y), room.depth - rect.depth),
  };
}

/** 벽이나 다른 가구 옆면에 8cm 안으로 다가가면 붙인다 */
export function snap(room: Room, items: Placement[], item: Placement): Placement {
  const rect = footprint(item);
  const others = items.filter((other) => other.id !== item.id).map(footprint);
  const pull = (value: number, size: number, lines: number[]) => {
    let best = Math.round(value / 10) * 10;
    let gap = 80;
    for (const line of lines) {
      for (const at of [line, line - size]) {
        if (Math.abs(at - value) < gap) {
          gap = Math.abs(at - value);
          best = at;
        }
      }
    }
    return best;
  };
  return clampTo(room, {
    ...item,
    x: pull(rect.x, rect.width, [
      0,
      room.width,
      ...others.flatMap((other) => [other.x, other.x + other.width]),
    ]),
    y: pull(rect.y, rect.depth, [
      0,
      room.depth,
      ...others.flatMap((other) => [other.y, other.y + other.depth]),
    ]),
  });
}

/** 가운데를 지키며 정한 각도로 돌린다. 각도는 위에서 볼 때 시계 방향 */
export function turnedTo(room: Room, item: Placement, angle: number): Placement {
  const next = normalAngle(angle);
  const before = footprint(item);
  const after = footprint({ ...item, angle: next });
  // 90도 단위끼리는 10cm 칸에 맞춘다. 비스듬하면 1mm 단위로 가운데를 지킨다.
  const unit = isQuarter(next) && isQuarter(item.angle) ? 10 : 1;
  return clampTo(room, {
    ...item,
    angle: next,
    x: Math.round((before.x + (before.width - after.width) / 2) / unit) * unit,
    y: Math.round((before.y + (before.depth - after.depth) / 2) / unit) * unit,
  });
}

/** 한 번 돌리는 각도 */
export const TURN_STEP = 15;

/** by 도만큼 더 돌린다. 양수는 위에서 볼 때 시계 방향 */
export const turned = (room: Room, item: Placement, by = TURN_STEP) =>
  turnedTo(room, item, item.angle + by);

const headingOf = (vector: Point) => (Math.atan2(-vector.x, vector.y) * 180) / Math.PI;

/** 손잡이를 끈 방향을 각도로. 앞이 그쪽을 보게 한다. 15도에 붙이고, fine 이면 1도 */
export function angleToward(vector: Point, fine = false): number {
  const raw = headingOf(vector);
  return normalAngle(fine ? raw : Math.round(raw / TURN_STEP) * TURN_STEP);
}

/**
 * 손잡이를 가운데에서 from 쪽으로 잡아 to 쪽으로 끌었을 때의 각도.
 * 잡은 자리와 상관없이 끈 만큼만 돈다. 15도에 붙이고, fine 이면 1도
 */
export function spun(start: number, from: Point, to: Point, fine = false): number {
  const raw = start + headingOf(to) - headingOf(from);
  return normalAngle(fine ? raw : Math.round(raw / TURN_STEP) * TURN_STEP);
}

/** 앞이 보는 쪽 단위 방향 */
export const frontOf = (angle: number): Point => turnPoint({ x: 0, y: 0 }, { x: 0, y: 1 }, angle);

/** 책상과 짝인 의자를 책상 앞에 놓고 책상을 보게 돌린다. 그림에만 쓴다 */
export function seatBy(desk: Placement, chair: Placement, tuck = 120): Placement {
  const angle = normalAngle(desk.angle + 180);
  const center = turnPoint(
    centerOf(desk),
    { x: 0, y: desk.depth / 2 + chair.depth / 2 - tuck },
    normalAngle(desk.angle),
  );
  const size = footprint({ ...chair, x: 0, y: 0, angle });
  return { ...chair, angle, x: center.x - size.width / 2, y: center.y - size.depth / 2 };
}

export interface Gap {
  side: "north" | "east" | "south" | "west";
  distance: number;
  to: string;
}

/** 네 방향으로 가장 가까운 벽이나 가구까지의 거리 */
export function gapsAround(room: Room, items: Placement[], item: Placement): Gap[] {
  const rect = footprint(item);
  const gaps: Record<Gap["side"], Gap> = {
    north: { side: "north", distance: rect.y, to: "벽" },
    south: { side: "south", distance: room.depth - rect.y - rect.depth, to: "벽" },
    west: { side: "west", distance: rect.x, to: "벽" },
    east: { side: "east", distance: room.width - rect.x - rect.width, to: "벽" },
  };
  const sitting = seatedSet(items);
  for (const other of items) {
    if (other.id === item.id || sitting.has(other)) continue;
    const area = footprint(other);
    const sameColumn =
      Math.max(rect.x, area.x) < Math.min(rect.x + rect.width, area.x + area.width);
    const sameRow = Math.max(rect.y, area.y) < Math.min(rect.y + rect.depth, area.y + area.depth);
    const near = (side: Gap["side"], distance: number) => {
      if (distance >= 0 && distance < gaps[side].distance)
        gaps[side] = { side, distance, to: other.label };
    };
    if (sameColumn) {
      near("north", rect.y - area.y - area.depth);
      near("south", area.y - rect.y - rect.depth);
    }
    if (sameRow) {
      near("west", rect.x - area.x - area.width);
      near("east", area.x - rect.x - rect.width);
    }
  }
  return [gaps.north, gaps.east, gaps.south, gaps.west];
}

/* ── 서버 상담에 넘길 배치 ─────────────────────────────────────────── */

/**
 * 서버 배치 검사는 침대와 책상이 하나씩 있을 때만 받는다. 통로는 화면이 찾은 길에서
 * 가장 좁은 곳의 네모를 넘긴다. 모자라면 null.
 * 서버는 옷장·소파·테이블과 원하는 폭을 모른다. 그래서 화면과 판정이 갈리는 배치는 넘기지 않는다.
 */
export function serverPlan(room: Room, items: Placement[], verdict: Verdict) {
  const bed = items.find((item) => item.role === "bed");
  const desk = items.find((item) => item.role === "desk");
  const seat = desk && verdict.floor.furniture.find((area) => area.id === chairZoneId(desk.id));
  const route = verdict.narrowest;
  if (!bed || !desk || !seat || !route?.width) return null;
  // 서버 규칙은 침대·책상 하나씩만 받는다. 여러 개면 화면에서만 잰다.
  const one = (role: Placement["role"]) => items.filter((item) => item.role === role).length === 1;
  if (!one("bed") || !one("desk")) return null;
  // 서버 규칙은 네모만 받는다. 비스듬한 침대·책상은 화면에서만 잰다.
  if (!isQuarter(bed.angle) || !isQuarter(desk.angle) || seat.shape) return null;
  if (verdict.floor.clear.some((area) => area.shape)) return null;
  const half = Math.floor(route.width / 2);
  const square = (at: Point): Rect => ({
    x: Math.round(at.x) - half,
    y: Math.round(at.y) - half,
    width: half * 2,
    depth: half * 2,
  });
  // 좁은 곳이 없으면 길 위에서 문 여는 자리와 겹치지 않는 곳을 고른다.
  const along = route.points.flatMap((point, index) => {
    const before = route.points[index - 1];
    return before ? [{ x: (before.x + point.x) / 2, y: (before.y + point.y) / 2 }, point] : [point];
  });
  const at =
    route.narrowest ??
    along.find(
      (point) => !verdict.floor.clear.some((area) => overlaps(area.rect, square(point))),
    ) ??
    along[0];
  const plan = {
    room_mm: [room.width, room.depth] as [number, number],
    bed: toPlan(footprint(bed)),
    desk: toPlan(footprint(desk)),
    chair_space: toPlan(seat.rect),
    divider: null,
    keep_clear: verdict.floor.clear.map((area) => toPlan(area.rect)),
    passage: toPlan(square(at)),
  };
  return (checkBedroomPlan(plan).status === "blocked") === verdict.blocked ? plan : null;
}
