/**
 * 문에서 가구까지 걸어가는 길 가운데 가장 넓은 길을 찾는다.
 * 몸을 한 변이 w 인 네모로 보고, 벽과 가구에 닿지 않고 갈 수 있는 가장 큰 w 를 구한다.
 * 격자에 가구 사이 한가운데 선을 넣어 좁은 틈의 폭이 반올림으로 줄지 않게 한다.
 */
import { overlaps, type Rect } from "./layout";

export interface Point {
  x: number;
  y: number;
}

export interface Front {
  /** 가구 변. 두께 0 인 네모로 적는다 */
  edge: Rect;
  /** 사람이 서는 쪽 */
  side: "north" | "east" | "south" | "west";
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

function clearance(point: Point, room: Floor, blocks: Rect[]) {
  let best = Math.min(point.x, point.y, room.width - point.x, room.depth - point.y);
  for (const block of blocks) {
    const dx = Math.max(block.x - point.x, point.x - (block.x + block.width));
    const dy = Math.max(block.y - point.y, point.y - (block.y + block.depth));
    best = Math.min(best, Math.max(dx, dy));
    if (best <= 0) return 0;
  }
  return best;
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
function standsAt(point: Point, { edge, side }: Front, within: number, blocks: Rect[]) {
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
  return !blocks.some((block) => overlaps(block, between));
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
function straighten(points: Point[], width: number, blocks: Rect[], room: Floor) {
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
      !blocks.some((block) => overlaps(block, area))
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
  blocks,
  start,
  destinations,
  wanted,
}: {
  room: Floor;
  blocks: Rect[];
  start: Point;
  destinations: Destination[];
  wanted: number;
}): Route[] {
  if (!destinations.length) return [];
  const half = wanted / 2;
  const goals = destinations.flatMap((item) => item.fronts.map((front) => front.edge));
  const startAt = { x: Math.round(start.x), y: Math.round(start.y) };
  const xs = gridLines(
    room.width,
    blocks.flatMap((block) => [block.x, block.x + block.width]),
    [startAt.x, ...goals.flatMap((goal) => [goal.x - half, goal.x + goal.width + half])],
  );
  const ys = gridLines(
    room.depth,
    blocks.flatMap((block) => [block.y, block.y + block.depth]),
    [startAt.y, ...goals.flatMap((goal) => [goal.y - half, goal.y + goal.depth + half])],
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
