/**
 * 비스듬히 돌린 가구를 꼭짓점으로 다룬다. 길이는 mm.
 * 90도 단위로 놓인 가구는 arrange.ts 가 지금처럼 네모로 계산하고, 그 밖의 각도만 여기를 쓴다.
 */
import type { Rect } from "./layout";

export interface Point {
  x: number;
  y: number;
}

/** 볼록한 도형의 꼭짓점. 돌린 네모는 왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래(가구 기준) 순서다 */
export type Poly = Point[];

/** 끝이 붙기만 한 것과 반올림 차이는 겹친 것으로 보지 않는다 */
const EPS = 0.5;

export const rad = (degree: number) => (degree * Math.PI) / 180;

/** 0~359 사이 정수 각도 */
export const normalAngle = (angle: number) => ((Math.round(angle) % 360) + 360) % 360;

export const isQuarter = (angle: number) => normalAngle(angle) % 90 === 0;

export function rectPoly(rect: Rect): Poly {
  return [
    { x: rect.x, y: rect.y },
    { x: rect.x + rect.width, y: rect.y },
    { x: rect.x + rect.width, y: rect.y + rect.depth },
    { x: rect.x, y: rect.y + rect.depth },
  ];
}

export function boundsOf(poly: Poly): Rect {
  const xs = poly.map((point) => point.x);
  const ys = poly.map((point) => point.y);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  return { x, y, width: Math.max(...xs) - x, depth: Math.max(...ys) - y };
}

/** 가구 기준 좌표의 점을 방 좌표로. 화면처럼 y 가 아래로 늘어서, 양의 각도는 위에서 볼 때 시계 방향이다 */
export function turnPoint(center: Point, local: Point, angle: number): Point {
  const cos = Math.cos(rad(angle));
  const sin = Math.sin(rad(angle));
  return {
    x: center.x + local.x * cos - local.y * sin,
    y: center.y + local.x * sin + local.y * cos,
  };
}

/** 가구 기준 네모(가운데가 0, 0)를 돌려 방 좌표 꼭짓점으로 */
export function turnedRect(center: Point, local: Rect, angle: number): Poly {
  return rectPoly(local).map((corner) => turnPoint(center, corner, angle));
}

/** 너비 width, 깊이 depth 인 가구를 돌렸을 때 감싸는 네모의 크기 */
export function turnedSize(width: number, depth: number, angle: number) {
  const cos = Math.abs(Math.cos(rad(angle)));
  const sin = Math.abs(Math.sin(rad(angle)));
  return { width: width * cos + depth * sin, depth: width * sin + depth * cos };
}

function axesOf(poly: Poly): Point[] {
  const axes: Point[] = [];
  poly.forEach((point, index) => {
    const next = poly[(index + 1) % poly.length];
    const dx = next.x - point.x;
    const dy = next.y - point.y;
    const length = Math.hypot(dx, dy);
    if (length > 1e-9) axes.push({ x: -dy / length, y: dx / length });
  });
  return axes;
}

function spread(poly: Poly, axis: Point): [number, number] {
  let min = Infinity;
  let max = -Infinity;
  for (const point of poly) {
    const at = point.x * axis.x + point.y * axis.y;
    min = Math.min(min, at);
    max = Math.max(max, at);
  }
  return [min, max];
}

/** 두 볼록 도형이 넓이를 가지고 겹치는가(분리축 판정). 변이 맞닿기만 하면 겹치지 않는다 */
export function polysOverlap(a: Poly, b: Poly): boolean {
  for (const axis of [...axesOf(a), ...axesOf(b)]) {
    const [minA, maxA] = spread(a, axis);
    const [minB, maxB] = spread(b, axis);
    if (maxA <= minB + EPS || maxB <= minA + EPS) return false;
  }
  return true;
}

/** 모든 꼭짓점이 방 안에 있는가 */
export function polyInside(poly: Poly, room: { width: number; depth: number }): boolean {
  return poly.every(
    (point) =>
      point.x >= -EPS &&
      point.y >= -EPS &&
      point.x <= room.width + EPS &&
      point.y <= room.depth + EPS,
  );
}

function containsPoint(poly: Poly, point: Point): boolean {
  let sign = 0;
  for (let index = 0; index < poly.length; index += 1) {
    const a = poly[index];
    const b = poly[(index + 1) % poly.length];
    const cross = (b.x - a.x) * (point.y - a.y) - (b.y - a.y) * (point.x - a.x);
    if (Math.abs(cross) < 1e-9) continue;
    const side = Math.sign(cross);
    if (sign && side !== sign) return false;
    sign = side;
  }
  return true;
}

/** 점에서 선분까지 가로·세로 중 큰 쪽 거리(정사각형 몸이 닿는 거리) */
function squareDistanceToSegment(point: Point, a: Point, b: Point): number {
  const ux = a.x - point.x;
  const uy = a.y - point.y;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const at = (t: number) =>
    t < 0 || t > 1 ? Infinity : Math.max(Math.abs(ux + t * dx), Math.abs(uy + t * dy));
  // 가장 가까운 곳은 양 끝이거나, 가로·세로 거리 가운데 하나가 0 이거나 둘이 같은 곳이다.
  let best = Math.min(at(0), at(1));
  if (dx) best = Math.min(best, at(-ux / dx));
  if (dy) best = Math.min(best, at(-uy / dy));
  if (dx !== dy) best = Math.min(best, at((uy - ux) / (dx - dy)));
  if (dx !== -dy) best = Math.min(best, at(-(ux + uy) / (dx + dy)));
  return best;
}

/**
 * 한 변이 2s 인 정사각형 몸을 point 에 세웠을 때 도형에 닿지 않는 가장 큰 s.
 * 도형 안이면 0. 네모 막힘의 max(dx, dy) 계산과 같은 뜻이다.
 */
export function squareClearance(point: Point, poly: Poly): number {
  if (containsPoint(poly, point)) return 0;
  let best = Infinity;
  for (let index = 0; index < poly.length; index += 1)
    best = Math.min(
      best,
      squareDistanceToSegment(point, poly[index], poly[(index + 1) % poly.length]),
    );
  return best;
}

/** 선분 a→b 를 양옆으로 half 만큼 넓힌 띠 */
export function band(a: Point, b: Point, half: number): Poly {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const nx = (-(b.y - a.y) / length) * half;
  const ny = ((b.x - a.x) / length) * half;
  return [
    { x: a.x + nx, y: a.y + ny },
    { x: b.x + nx, y: b.y + ny },
    { x: b.x - nx, y: b.y - ny },
    { x: a.x - nx, y: a.y - ny },
  ];
}
