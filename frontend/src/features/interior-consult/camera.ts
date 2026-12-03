/**
 * 방 모형을 보는 각도. 원근 없이 그려서 화면의 길이가 바닥 길이와 늘 같은 비율이고,
 * 끌어 옮긴 만큼이 바닥 위 거리로 정확히 돌아온다.
 */
import type { Placement, Size, Wall } from "./types";

/** 모형 1mm 를 그리는 px. 화면에서는 줄여 보이므로 넉넉히 크게 그린다 */
export const PX = 0.2;

export interface Camera {
  /** 0 이면 바로 위에서 본 평면 */
  tilt: number;
  spin: number;
}

/** 네 모서리에서 내려다보는 각도 */
export const CORNERS = [34, 124, 214, 304] as const;
export const PLAN: Camera = { tilt: 0, spin: 0 };
export const solidCamera = (corner: number): Camera => ({
  tilt: 56,
  spin: CORNERS[((corner % 4) + 4) % 4] + Math.floor(corner / 4) * 360,
});

const rad = (degree: number) => (degree * Math.PI) / 180;

export interface Screen {
  x: number;
  y: number;
}

/** 방 가운데 바닥을 (0, 0) 으로 본 화면 위치(배율 1, px) */
export function project(camera: Camera, room: Size, x: number, y: number, z = 0): Screen {
  const spin = rad(camera.spin);
  const tilt = rad(camera.tilt);
  const dx = (x - room.width / 2) * PX;
  const dy = (y - room.depth / 2) * PX;
  return {
    x: dx * Math.cos(spin) - dy * Math.sin(spin),
    y: (dx * Math.sin(spin) + dy * Math.cos(spin)) * Math.cos(tilt) - z * PX * Math.sin(tilt),
  };
}

/** 화면에서 움직인 px 를 바닥 위 mm 로 되돌린다 */
export function floorDelta(camera: Camera, scale: number, dx: number, dy: number) {
  const spin = rad(camera.spin);
  const across = dx / scale / PX;
  const along = dy / scale / PX / Math.cos(rad(camera.tilt));
  return {
    x: across * Math.cos(spin) + along * Math.sin(spin),
    y: -across * Math.sin(spin) + along * Math.cos(spin),
  };
}

/** 화면에서 본 방향(오른쪽 1, 0 · 아래 0, 1)에 가장 가까운 벽 방향 */
export function axisOf(camera: Camera, right: number, down: number) {
  // 기울기로 세로가 눌린 만큼은 빼고 각도만 본다.
  const { x, y } = floorDelta({ ...camera, tilt: 0 }, 1, right, down);
  return Math.abs(x) >= Math.abs(y) ? { x: Math.sign(x), y: 0 } : { x: 0, y: Math.sign(y) };
}

export interface Fit {
  scale: number;
  /** 벽 높이 때문에 아래로 내리는 px */
  shift: number;
}

/** 방 전체가 상자 안에 들어오는 배율 */
export function fit(
  camera: Camera,
  room: Size,
  box: { width: number; height: number },
  margin = 0.88,
): Fit {
  const sin = Math.abs(Math.sin(rad(camera.spin)));
  const cos = Math.abs(Math.cos(rad(camera.spin)));
  const wall = room.height * PX * Math.sin(rad(camera.tilt));
  const width = (room.width * cos + room.depth * sin) * PX;
  const height = (room.width * sin + room.depth * cos) * PX * Math.cos(rad(camera.tilt)) + wall;
  const scale = Math.max(
    0.05,
    Math.min((box.width * margin) / width, (box.height * margin) / height),
  );
  return { scale, shift: (wall / 2) * scale };
}

/** 카메라에서 먼 두 벽. 이 벽만 세우고 가까운 벽은 낮춰 안이 보이게 한다 */
export function farWalls({ spin, tilt }: Camera): Wall[] {
  if (tilt === 0) return [];
  return [Math.cos(rad(spin)) > 0 ? "north" : "south", Math.sin(rad(spin)) > 0 ? "west" : "east"];
}

/**
 * 키 큰 가구가 뒤로 가는 모서리. 가장 가까운 자리에 선 옷장은 방을 거의 다 가린다.
 * 차이가 작으면 지금 보던 쪽을 지킨다.
 */
export function clearestCorner(room: Size, items: Placement[], current: number): number {
  const hiding = (corner: number) =>
    items.reduce((sum, item) => {
      if (item.height < 1200) return sum;
      const odd = item.turn % 2 === 1;
      const x = item.x + (odd ? item.depth : item.width) / 2;
      const y = item.y + (odd ? item.width : item.depth) / 2;
      const near = project(solidCamera(corner), room, x, y).y;
      return sum + (near / PX) * (item.width / 1000);
    }, 0);
  const now = hiding(current);
  let best = current;
  for (const step of [1, -1, 2]) {
    if (hiding(current + step) < hiding(best) - 1) best = current + step;
  }
  return now - hiding(best) > 600 ? best : current;
}
