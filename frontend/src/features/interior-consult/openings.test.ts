import { describe, expect, it } from "vitest";
import { inspect, DEFAULT_RULES } from "./arrange";
import {
  freeStarts,
  nearestFree,
  openingClashes,
  placeOpening,
  separateOpenings,
  settleOpening,
} from "./openings";
import { initialState, reducer } from "./state";
import type { Opening, Room } from "./types";

const door: Opening = {
  id: "door",
  kind: "door",
  wall: "north",
  offset: 150,
  width: 800,
  clear: 800,
};
const window: Opening = {
  id: "window",
  kind: "window",
  wall: "north",
  offset: 1200,
  width: 1300,
  clear: 0,
};
const room = (...openings: Opening[]): Room => ({
  width: 3000,
  depth: 4000,
  height: 2300,
  openings,
});

describe("문과 창 겹침", () => {
  it("같은 벽에서 구간이 겹칠 때만 겹친다고 본다", () => {
    expect(openingClashes(room(door, window))).toEqual([]);
    expect(openingClashes(room(door, { ...window, offset: 900 }))).toHaveLength(1);
    // 끝이 붙기만 한 것과 다른 벽에 있는 것은 겹치지 않는다.
    expect(openingClashes(room(door, { ...window, offset: 950 }))).toEqual([]);
    expect(openingClashes(room(door, { ...window, wall: "east", offset: 0 }))).toEqual([]);
  });

  it("겹치지 않는 시작점 구간을 벽 길이 안에서 낸다", () => {
    expect(freeStarts(room(door, window), window)).toEqual([[950, 1700]]);
    expect(freeStarts(room(door, window), door)).toEqual([[0, 400]]);
    expect(freeStarts(room(door, { ...window, width: 2500 }), { ...window, width: 2500 })).toEqual(
      [],
    );
  });

  it("가장 가까운 빈 자리로 옮기고, 자리가 없으면 그대로 둔다", () => {
    const stuck = room(door, { ...window, offset: 900 });
    expect(nearestFree(stuck, stuck.openings[1])).toBe(950);
    expect(settleOpening(stuck, "window").openings[1].offset).toBe(1050);
    const full = room(door, { ...window, width: 2500, offset: 400 });
    expect(settleOpening(full, "window")).toBe(full);
  });

  it("새로 단 창이 들어갈 자리가 그 벽에 없으면 다른 벽에서 찾는다", () => {
    const narrow: Room = { ...room(door, { ...window, offset: 0, width: 2500 }), width: 3000 };
    const placed = placeOpening(narrow, "window");
    expect(openingClashes(placed)).toEqual([]);
    expect(placed.openings[1].wall).not.toBe("north");
  });

  it("방을 줄여 겹치면 문은 두고 창을 옮긴다", () => {
    const small = { ...room(door, { ...window, offset: 900 }) };
    const next = separateOpenings(small);
    expect(next.openings[0]).toEqual(door);
    expect(openingClashes(next)).toEqual([]);
  });

  it("겹친 채면 걸리는 곳으로 보이고, 자리 찾기 판정은 막지 않는다", () => {
    const verdict = inspect(room(door, { ...window, offset: 900 }), [], DEFAULT_RULES);
    expect(verdict.blocked).toBe(true);
    expect(verdict.issues[0].text).toBe(
      "문과 창이 위쪽 벽에서 겹쳐요. 방 단계에서 자리를 바꿔 주세요.",
    );
  });
});

describe("방 단계에서 문과 창 고치기", () => {
  it("문을 창이 있는 벽으로 옮기면 겹치지 않는 자리에 둔다", () => {
    const state = reducer(initialState(), {
      type: "OPENING",
      id: "door",
      change: { wall: "north" },
    });
    expect(state.room.openings.find((opening) => opening.id === "door")?.wall).toBe("north");
    expect(openingClashes(state.room)).toEqual([]);
  });

  it("위치를 적는 동안에는 옮기지 않고 겹친 채로 둔다", () => {
    const moved = reducer(initialState(), {
      type: "OPENING",
      id: "door",
      change: { wall: "north" },
    });
    const typed = reducer(moved, { type: "OPENING", id: "door", change: { offset: 900 } });
    expect(typed.room.openings.find((opening) => opening.id === "door")?.offset).toBe(900);
    expect(openingClashes(typed.room)).toHaveLength(1);
  });

  it("방 가로를 줄여 창이 문 자리로 밀리면 창을 비켜 놓는다", () => {
    const moved = reducer(initialState(), {
      type: "OPENING",
      id: "door",
      change: { wall: "north", offset: 0 },
    });
    const narrowed = reducer(moved, { type: "ROOM", size: { width: 2300 } });
    expect(openingClashes(narrowed.room)).toEqual([]);
  });
});
