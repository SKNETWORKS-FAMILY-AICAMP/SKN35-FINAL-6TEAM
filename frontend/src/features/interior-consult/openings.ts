/** 문과 창이 벽에서 차지하는 자리. 같은 벽에서 서로 겹치지 않게 한다. 길이는 mm. */
import { WALLS, type Opening, type Room, type Size, type Wall } from "./types";

/** 비켜 놓을 때 문과 창 사이에 남기는 벽 */
export const OPENING_SPACING = 100;

const lengthOf = (wall: Wall, room: Size) =>
  wall === "north" || wall === "south" ? room.width : room.depth;

const clash = (a: Opening, b: Opening) =>
  a.wall === b.wall && a.offset < b.offset + b.width && b.offset < a.offset + a.width;

/** 같은 벽에서 겹치는 문·창 쌍. 끝이 붙기만 한 것은 겹친 것으로 보지 않는다 */
export function openingClashes(room: Room): [Opening, Opening][] {
  return room.openings.flatMap((a, index) =>
    room.openings
      .slice(index + 1)
      .flatMap((b) => (clash(a, b) ? [[a, b] as [Opening, Opening]] : [])),
  );
}

/** 이 문·창의 시작점(벽 끝에서 거리)으로 쓸 수 있는 구간. 다른 문·창과 gap 만큼 띄운다 */
export function freeStarts(room: Room, opening: Opening, gap = 0): [number, number][] {
  const last = lengthOf(opening.wall, room) - opening.width;
  if (last < 0) return [];
  const blocked = room.openings
    .filter((other) => other.id !== opening.id && other.wall === opening.wall)
    .map((other) => [other.offset - gap - opening.width, other.offset + other.width + gap])
    .sort((a, b) => a[0] - b[0]);
  const free: [number, number][] = [];
  let from = 0;
  for (const [start, end] of blocked) {
    // 시작점이 start 와 end 사이면 겹친다. start, end 자리는 끝이 붙기만 한다.
    if (start >= from) free.push([from, Math.min(start, last)]);
    from = Math.max(from, end);
    if (from > last) break;
  }
  if (from <= last) free.push([from, last]);
  return free.filter(([a, b]) => a <= b);
}

/** 지금 자리에서 가장 가까운, 겹치지 않는 시작점. 그 벽에 자리가 없으면 null */
export function nearestFree(room: Room, opening: Opening, gap = 0): number | null {
  let best: number | null = null;
  for (const [a, b] of freeStarts(room, opening, gap)) {
    const at = Math.min(Math.max(opening.offset, a), b);
    if (best === null || Math.abs(at - opening.offset) < Math.abs(best - opening.offset)) best = at;
  }
  return best === null ? null : Math.round(best);
}

const clashing = (room: Room, opening: Opening) =>
  room.openings.some((other) => other.id !== opening.id && clash(opening, other));

const moved = (room: Room, id: string, change: Partial<Opening>): Room => ({
  ...room,
  openings: room.openings.map((opening) =>
    opening.id === id ? { ...opening, ...change } : opening,
  ),
});

/** 이 문·창이 다른 것과 겹치면 가까운 빈 자리로 옮긴다. 옮길 자리가 없으면 그대로 둔다 */
export function settleOpening(room: Room, id: string): Room {
  const opening = room.openings.find((found) => found.id === id);
  if (!opening || !clashing(room, opening)) return room;
  const at = nearestFree(room, opening, OPENING_SPACING) ?? nearestFree(room, opening);
  return at === null ? room : moved(room, id, { offset: at });
}

/** 새로 단 문·창이 겹치면 같은 벽에서 비키고, 그 벽에 자리가 없으면 다른 벽에서 찾는다 */
export function placeOpening(room: Room, id: string): Room {
  const settled = settleOpening(room, id);
  const opening = settled.openings.find((found) => found.id === id);
  if (!opening || !clashing(settled, opening)) return settled;
  for (const wall of WALLS) {
    if (wall === opening.wall || opening.width > lengthOf(wall, room)) continue;
    const offset = Math.round((lengthOf(wall, room) - opening.width) / 2);
    const tried = settleOpening(moved(room, id, { wall, offset }), id);
    const now = tried.openings.find((found) => found.id === id)!;
    if (!clashing(tried, now)) return tried;
  }
  return settled;
}

/** 방 크기가 바뀌어 겹치게 된 문·창을 비켜 놓는다. 문은 그대로 두고 창을 옮긴다 */
export function separateOpenings(room: Room): Room {
  let next = room;
  for (const [a, b] of openingClashes(room)) {
    const mover = a.kind === "window" ? a : b;
    next = settleOpening(next, mover.id);
  }
  return next;
}
