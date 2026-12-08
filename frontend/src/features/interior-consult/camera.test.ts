import { describe, expect, it } from "vitest";
import {
  axisOf,
  clearestCorner,
  farWalls,
  fit,
  floorDelta,
  PLAN,
  project,
  solidCamera,
} from "./camera";
import type { Placement } from "./types";

const room = { width: 3300, depth: 4200, height: 2300 };

describe("방 모형 시점", () => {
  it("끌어 옮긴 화면 거리가 바닥 거리로 그대로 돌아온다", () => {
    for (const camera of [PLAN, solidCamera(0), solidCamera(1), solidCamera(2), solidCamera(7)]) {
      const scale = 1.37;
      const a = project(camera, room, 400, 900);
      const b = project(camera, room, 1650, 2200);
      const moved = floorDelta(camera, scale, (b.x - a.x) * scale, (b.y - a.y) * scale);
      expect(moved.x).toBeCloseTo(1250, 5);
      expect(moved.y).toBeCloseTo(1300, 5);
    }
  });

  it("화살표는 어느 시점에서도 화면에서 누른 쪽으로 움직인다", () => {
    expect(axisOf(PLAN, 1, 0)).toEqual({ x: 1, y: 0 });
    for (const corner of [0, 1, 2, 3, 5]) {
      const camera = solidCamera(corner);
      const from = project(camera, room, 1000, 1000);
      for (const [right, down] of [
        [1, 0],
        [-1, 0],
        [0, 1],
        [0, -1],
      ]) {
        const axis = axisOf(camera, right, down);
        const to = project(camera, room, 1000 + axis.x * 100, 1000 + axis.y * 100);
        expect((to.x - from.x) * right + (to.y - from.y) * down).toBeGreaterThan(0);
      }
    }
  });

  it("어느 모서리에서 봐도 바닥과 벽이 상자 안에 들어온다", () => {
    const box = { width: 670, height: 520 };
    for (const size of [
      room,
      { width: 1500, depth: 8000, height: 2300 },
      { width: 8000, depth: 1500, height: 4000 },
    ]) {
      for (const camera of [PLAN, ...[0, 1, 2, 3].map(solidCamera)]) {
        const { scale, shift } = fit(camera, size, box);
        const tall = farWalls(camera);
        for (const x of [0, size.width]) {
          for (const y of [0, size.depth]) {
            const wall =
              tall.includes(y === 0 ? "north" : "south") ||
              tall.includes(x === 0 ? "west" : "east");
            for (const z of wall ? [0, size.height] : [0]) {
              const at = project(camera, size, x, y, z);
              expect(Math.abs(at.x * scale)).toBeLessThanOrEqual(box.width / 2);
              expect(Math.abs(at.y * scale + shift)).toBeLessThanOrEqual(box.height / 2);
            }
          }
        }
      }
    }
  });

  it("가까운 모서리에 선 옷장이 뒤로 가는 쪽을 고르고, 차이가 없으면 그대로 둔다", () => {
    const wardrobe = {
      id: "wardrobe",
      role: "wardrobe",
      width: 1000,
      depth: 600,
      height: 2000,
      x: 2300,
      y: 3600,
      angle: 180,
    } as Placement;
    const corner = clearestCorner(room, [wardrobe], 0);
    expect(corner).not.toBe(0);
    expect(clearestCorner(room, [wardrobe], corner)).toBe(corner);
    expect(clearestCorner(room, [{ ...wardrobe, height: 700 }], 0)).toBe(0);
    expect(clearestCorner(room, [], 3)).toBe(3);
  });
});
