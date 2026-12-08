/**
 * 문에서 가구까지 걸어가는 길 가운데 가장 넓은 길을 찾는다.
 * 몸을 한 변이 w 인 네모로 보고, 벽과 가구에 닿지 않고 갈 수 있는 가장 큰 w 를 구한다.
 * 격자에 가구 사이 한가운데 선을 넣어 좁은 틈의 폭이 반올림으로 줄지 않게 한다.
 */
import {
  band,
  boundsOf,
  polysOverlap,
  rectPoly,
  squareClearance,
  type Point,
  type Poly,
} from "./geometry";
import { overlaps, type Rect } from "./layout";

export type { Point } from "./geometry";

/** 걸어가는 길을 막는 것. 비스듬한 가구는 꼭짓점이 있다 */
export interface Block {
  rect: Rect;
  shape?: Poly;
}

export interface Front {
  /** 가구 변. 두께 0 인 네모로 적는다. 비스듬한 변이면 변을 감싸는 네모 */
  edge: Rect;
  /** 사람이 서는 쪽 */
  side: "north" | "east" | "south" | "west";
  /** 비스듬한 변의 양 끝과 바깥쪽 단위 방향. 있으면 edge·side 대신 이것으로 잰다 */
  line?: { a: Point; b: Point; out: Point };
}

export interface Destination {
  id: string;
  /** 이 가운데 하나 앞에 서면 도착 */
  fronts: Front[];
}

export interface Route {
  id: string;
  /** 이 길에서 가장 좁은 곳. 원하는 폭보다 넓으면 원하는 폭까지만 잰다 */
  width: number;
  points: Point[];
  /** 원하는 폭보다 좁을 때, 가장 좁은 곳의 가운데 */
  narrowest: Point | null;
}

const STEP = 100;
const REACH = 60;

interface Floor {
  width: number;
  depth: number;
}

const toBlock = (block: Rect | Block): Block => ("rect" in block ? block : { rect: block });

/** 막힘이 이 네모나 띠와 겹치는가. 감싸는 네모가 떨어져 있으면 꼭짓점까지 보지 않는다 */
function hits(block: Block, area: Rect | Poly) {
  const box = Array.isArray(area) ? boundsOf(area) : area;
  if (!overlaps(block.rect, box)) return false;
  if (!block.shape && !Array.isArray(area)) return true;
  return polysOverlap(
    block.shape ?? rectPoly(block.rect),
    Array.isArray(area) ? area : rectPoly(area),
  );
}

function clearance(point: Point, room: Floor, blocks: Block[]) {
  let best = Math.min(point.x, point.y, room.width - point.x, room.depth - point.y);
  for (const { rect: block, shape } of blocks) {
    const dx = Math.max(block.x - point.x, point.x - (block.x + block.width));
    const dy = Math.max(block.y - point.y, point.y - (block.y + block.depth));
    const boxGap = Math.max(dx, dy);
    // 꼭짓점까지 거리는 감싸는 네모까지보다 짧을 수 없다. 이미 더 가까운 것이 있으면 넘어간다.
    if (boxGap >= best) continue;
    best = shape ? Math.min(best, squareClearance(point, shape)) : boxGap;
    if (best <= 0) return 0;
  }
  return best;
}

/** 비스듬한 변 앞, 몸이 막 닿지 않는 거리의 점들 */
function standingSpots(line: NonNullable<Front["line"]>, half: number): Point[] {
  const length = Math.hypot(line.b.x - line.a.x, line.b.y - line.a.y);
  const away = half * (Math.abs(line.out.x) + Math.abs(line.out.y)) + REACH / 2;
  const count = Math.max(1, Math.ceil(length / (STEP * 2)));
  return Array.from({ length: count + 1 }, (_, index) => {
    const t = index / count;
    return {
      x: line.a.x + (line.b.x - line.a.x) * t + line.out.x * away,
      y: line.a.y + (line.b.y - line.a.y) * t + line.out.y * away,
    };
  });
}

function gridLines(size: number, edges: number[], extra: number[]) {
  const found = new Set<number>();
  for (let at = STEP / 2; at < size; at += STEP) found.add(at);
  for (const at of extra) found.add(Math.round(at));
  const sorted = [...new Set([0, size, ...edges])].sort((a, b) => a - b);
  sorted.forEach((from, index) => {
    for (const to of sorted.slice(index + 1)) {
      if (to - from > 1400) break;
      found.add(Math.round((from + to) / 2));
    }
  });
  return [...found].filter((at) => at > 0 && at < size).sort((a, b) => a - b);
}

/** 변의 바깥쪽, 변 너비 안에 서 있고 변까지 사이에 다른 것이 없는가 */
function standsAt(point: Point, { edge, side, line }: Front, within: number, blocks: Block[]) {
  if (line) {
    const length = Math.hypot(line.b.x - line.a.x, line.b.y - line.a.y);
    if (!length) return false;
    const dir = { x: (line.b.x - line.a.x) / length, y: (line.b.y - line.a.y) / length };
    const rel = { x: point.x - line.a.x, y: point.y - line.a.y };
    const along = rel.x * dir.x + rel.y * dir.y;
    const away = rel.x * line.out.x + rel.y * line.out.y;
    // 네모 몸은 비스듬한 변에 모서리가 먼저 닿는다. 몸 반폭 대신 그 방향으로 튀어나온 만큼을 쓴다.
    const reach = (within - REACH) * (Math.abs(line.out.x) + Math.abs(line.out.y)) + REACH;
    if (along < 0 || along > length || away <= 0 || away > reach) return false;
    const foot = { x: line.a.x + dir.x * along, y: line.a.y + dir.y * along };
    const between = band(foot, point, 1);
    return !blocks.some((block) => hits(block, between));
  }
  const upright = side === "east" || side === "west";
  const [at, from, to] = upright
    ? [point.y, edge.y, edge.y + edge.depth]
    : [point.x, edge.x, edge.x + edge.width];
  const away = {
    north: edge.y - point.y,
    south: point.y - edge.y,
    west: edge.x - point.x,
    east: point.x - edge.x,
  }[side];
  if (at < from || at > to || away <= 0 || away > within) return false;
  const between = upright
    ? { x: Math.min(point.x, edge.x), y: at - 1, width: away, depth: 2 }
    : { x: at - 1, y: Math.min(point.y, edge.y), width: 2, depth: away };
  return !blocks.some((block) => hits(block, between));
}

/** 길이가 짧은 것부터 꺼내는 힙 */
class Queue {
  private items: [number, number][] = [];
  get size() {
    return this.items.length;
  }
  push(length: number, index: number) {
    const items = this.items;
    let at = items.push([length, index]) - 1;
    while (at > 0) {
      const parent = (at - 1) >> 1;
      if (items[parent][0] <= items[at][0]) break;
      [items[parent], items[at]] = [items[at], items[parent]];
      at = parent;
    }
  }
  pop() {
    const items = this.items;
    const top = items[0];
    const last = items.pop()!;
    if (items.length) {
      items[0] = last;
      let at = 0;
      for (;;) {
        const left = at * 2 + 1;
        const right = left + 1;
        let next = at;
        if (left < items.length && items[left][0] < items[next][0]) next = left;
        if (right < items.length && items[right][0] < items[next][0]) next = right;
        if (next === at) break;
        [items[next], items[at]] = [items[at], items[next]];
        at = next;
      }
    }
    return top;
  }
}

/** 꺾임이 잦은 격자 길을 폭을 지키는 선에서 곧게 편다. */
function straighten(points: Point[], width: number, blocks: Block[], room: Floor) {
  const free = (a: Point, b: Point) => {
    const half = (width - 1) / 2;
    const area = {
      x: Math.min(a.x, b.x) - half,
      y: Math.min(a.y, b.y) - half,
      width: Math.abs(a.x - b.x) + half * 2,
      depth: Math.abs(a.y - b.y) + half * 2,
    };
    return (
      area.x >= -1 &&
      area.y >= -1 &&
      area.x + area.width <= room.width + 1 &&
      area.y + area.depth <= room.depth + 1 &&
      !blocks.some((block) => hits(block, area))
    );
  };
  const result = [points[0]];
  let index = 0;
  while (index < points.length - 1) {
    let next = index + 1;
    let corner: Point | null = null;
    for (let to = points.length - 1; to > index + 1; to -= 1) {
      const from = points[index];
      const target = points[to];
      if ((from.x === target.x || from.y === target.y) && free(from, target)) {
        next = to;
        break;
      }
      corner =
        [
          { x: target.x, y: from.y },
          { x: from.x, y: target.y },
        ].find((turn) => free(from, turn) && free(turn, target)) ?? null;
      if (corner) {
        next = to;
        break;
      }
    }
    if (corner) result.push(corner);
    result.push(points[next]);
    index = next;
  }
  return result.filter(
    (point, at) => at === 0 || point.x !== result[at - 1].x || point.y !== result[at - 1].y,
  );
}

export function findRoutes({
  room,
  blocks: given,
  start,
  destinations,
  wanted,
}: {
  room: Floor;
  /** 네모만 넘겨도 된다 */
  blocks: (Rect | Block)[];
  start: Point;
  destinations: Destination[];
  wanted: number;
}): Route[] {
  if (!destinations.length) return [];
  const blocks = given.map(toBlock);
  const half = wanted / 2;
  const fronts = destinations.flatMap((item) => item.fronts);
  const goals = fronts.filter((front) => !front.line).map((front) => front.edge);
  // 비스듬한 변 앞에 설 자리를 격자에 넣는다. 격자 칸만으로는 비스듬한 띠를 비켜 갈 수 있다.
  const spots = fronts.flatMap(({ line }) => (line ? standingSpots(line, half) : []));
  const startAt = { x: Math.round(start.x), y: Math.round(start.y) };
  const xs = gridLines(
    room.width,
    blocks.flatMap(({ rect, shape }) =>
      shape ? shape.map((corner) => corner.x) : [rect.x, rect.x + rect.width],
    ),
    [
      startAt.x,
      ...goals.flatMap((goal) => [goal.x - half, goal.x + goal.width + half]),
      ...spots.map((spot) => spot.x),
    ],
  );
  const ys = gridLines(
    room.depth,
    blocks.flatMap(({ rect, shape }) =>
      shape ? shape.map((corner) => corner.y) : [rect.y, rect.y + rect.depth],
    ),
    [
      startAt.y,
      ...goals.flatMap((goal) => [goal.y - half, goal.y + goal.depth + half]),
      ...spots.map((spot) => spot.y),
    ],
  );
  const columns = xs.length;
  const total = columns * ys.length;
  const point = (index: number): Point => ({
    x: xs[index % columns],
    y: ys[Math.floor(index / columns)],
  });
  const value = new Int32Array(total);
  for (let index = 0; index < total; index += 1) {
    value[index] = Math.min(wanted, Math.floor(2 * clearance(point(index), room, blocks)));
  }
  const startIndex = ys.indexOf(startAt.y) * columns + xs.indexOf(startAt.x);
  const neighbours = (index: number) => {
    const column = index % columns;
    const found: number[] = [];
    if (column > 0) found.push(index - 1);
    if (column < columns - 1) found.push(index + 1);
    if (index >= columns) found.push(index - columns);
    if (index + columns < total) found.push(index + columns);
    return found;
  };

  // 넓은 곳부터 채워 나가며 칸마다 갈 수 있는 가장 넓은 폭을 정한다.
  const reach = new Int32Array(total);
  const buckets: number[][] = Array.from({ length: wanted + 1 }, () => []);
  if (startIndex >= 0 && value[startIndex] > 0) {
    reach[startIndex] = value[startIndex];
    buckets[value[startIndex]].push(startIndex);
  }
  for (let width = wanted; width > 0; width -= 1) {
    const bucket = buckets[width];
    while (bucket.length) {
      const index = bucket.pop()!;
      if (reach[index] !== width) continue;
      for (const next of neighbours(index)) {
        const through = Math.min(width, value[next]);
        if (through > reach[next]) {
          reach[next] = through;
          buckets[through].push(next);
        }
      }
    }
  }

  return destinations.map(({ id, fronts }) => {
    const near = (index: number) => {
      const at = point(index);
      return fronts.some((front) => standsAt(at, front, half + REACH, blocks));
    };
    let width = 0;
    for (let index = 0; index < total; index += 1) {
      if (reach[index] > width && near(index)) width = reach[index];
    }
    if (!width) return { id, width: 0, points: [], narrowest: null };

    // 그 폭을 지키는 길 가운데 가장 짧은 길을 그린다.
    const from = new Int32Array(total).fill(-1);
    const length = new Float64Array(total).fill(Infinity);
    const queue = new Queue();
    length[startIndex] = 0;
    queue.push(0, startIndex);
    let end = startIndex;
    while (queue.size) {
      const [travelled, current] = queue.pop();
      if (travelled > length[current]) continue;
      if (near(current)) {
        end = current;
        break;
      }
      const at = point(current);
      for (const next of neighbours(current)) {
        if (value[next] < width) continue;
        const to = point(next);
        const through = travelled + Math.abs(to.x - at.x) + Math.abs(to.y - at.y);
        if (through < length[next]) {
          length[next] = through;
          from[next] = current;
          queue.push(through, next);
        }
      }
    }
    const points: Point[] = [];
    let narrowest: Point | null = null;
    for (let index = end; index >= 0; index = from[index]) {
      points.unshift(point(index));
      if (value[index] === width) narrowest = point(index);
    }
    return {
      id,
      width,
      points: straighten(points, width, blocks, room),
      narrowest: width < wanted ? narrowest : null,
    };
  });
}
