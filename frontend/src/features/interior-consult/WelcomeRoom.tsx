/** 로그인 화면에서 가구 판매점을 골랐을 때 서는 예시 방. 상담 화면과 같은 모형을 쓴다. */
import { useMemo } from "react";
import { RoomModel } from "./RoomModel";
import { EXAMPLE_ROOM } from "./state";
import type { Placement, Role, Turn } from "./types";

const item = (
  role: Role,
  [width, depth, height]: [number, number, number],
  [x, y, turn]: [number, number, Turn],
  color: string,
  productType: string | null = null,
): Placement => ({
  id: role,
  role,
  label: role,
  width,
  depth,
  height,
  x,
  y,
  turn,
  sku: null,
  color,
  productType,
});

const ROOM = { ...EXAMPLE_ROOM, width: 3300, depth: 3900 };
const ITEMS = [
  item("bed", [1400, 2070, 900], [0, 150, 0], "white", "Bed frame with storage"),
  item("desk", [1200, 600, 740], [2100, 0, 0], "oak"),
  item("chair", [480, 500, 820], [0, 0, 0], "oak"),
  item("wardrobe", [1200, 600, 2010], [2400, 2250, 1], "white", "Wardrobe with 3 doors"),
];

export default function WelcomeRoom({ paused }: { paused: boolean }) {
  const items = useMemo(() => ITEMS, []);
  return (
    <div className="rm-welcome" data-paused={paused ? "" : undefined}>
      <RoomModel
        room={ROOM}
        items={items}
        verdict={null}
        view="solid"
        corner={3}
        still
        sway
        label="예시 방 그림"
      />
    </div>
  );
}
