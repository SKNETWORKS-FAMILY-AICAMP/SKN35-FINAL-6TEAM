/**
 * 실측한 방을 입체로 세운 모형. 가구를 끌어 옮기고 손잡이로 아무 각도로나 돌린다.
 * 화살표와 R 로도 옮기고 돌린다. 문과 창은 이름표를 끌어 벽을 따라 옮긴다.
 * 바닥에 그린 길은 실제로 계산한 값이다. 장식용 선을 그리지 않는다.
 */
import {
  memo,
  useCallback,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import {
  centerOf,
  chairZoneId,
  clampTo,
  footprint,
  frontOf,
  gapsAround,
  GRID,
  pairedChair,
  seatBy,
  snap,
  spun,
  turned,
  turnedTo,
  TURN_STEP,
  wallLength,
  type Verdict,
} from "./arrange";
import { axisOf, farWalls, fit, floorDelta, PLAN, project, PX, solidCamera } from "./camera";
import { Box, FurnitureShape } from "./FurnitureShape";
import { isQuarter } from "./geometry";
import type { Area, Rect } from "./layout";
import { openingClashes } from "./openings";
import type { Point, Route } from "./route";
import {
  cm,
  sizeText,
  WALL_LABELS,
  WALLS,
  windowSpan,
  type Opening,
  type Placement,
  type Room,
  type Wall,
} from "./types";
import "./roomModel.css";

const WALL_THICK = 90;
const WALL_LOW = 70;
const DOOR_HEIGHT = 2050;
const px = (mm: number) => mm * PX;

export type RoomView = "solid" | "plan";

export interface RoomModelProps {
  room: Room;
  items: Placement[];
  verdict: Verdict | null;
  view: RoomView;
  /** 네 모서리 가운데 어디서 볼지. 계속 늘려도 된다 */
  corner?: number;
  selectedId?: string | null;
  /** 후보를 올렸을 때 실제 크기로 비춰 볼 가구 */
  ghost?: Placement | null;
  /** 바닥에 그릴 길. 없으면 가장 좁은 길 */
  routeId?: string | null;
  onSelect?: (id: string | null) => void;
  onMove?: (item: Placement) => void;
  /** 문·창을 벽을 따라 옮길 때. 없으면 옮기지 못한다 */
  onOpening?: (id: string, change: Partial<Opening>) => void;
  /** 소개 화면처럼 보기만 할 때 */
  still?: boolean;
  sway?: boolean;
  label: string;
}

const boxOf = (rect: Rect): CSSProperties => ({
  left: px(rect.x),
  top: px(rect.y),
  width: px(rect.width),
  height: px(rect.depth),
});

/** 가운데·크기·각도로 바닥에 눕힌 네모 */
const turnedBox = (center: Point, width: number, depth: number, angle: number): CSSProperties => ({
  left: px(center.x - width / 2),
  top: px(center.y - depth / 2),
  width: px(width),
  height: px(depth),
  transform: `rotate(${angle}deg)`,
});

/** 가구 바닥 자리. 비스듬하면 돌려 그린다 */
const floorBox = (item: Placement): CSSProperties =>
  isQuarter(item.angle)
    ? boxOf(footprint(item))
    : turnedBox(centerOf(item), item.width, item.depth, item.angle);

/** 판정 자리. 비스듬한 자리는 꼭짓점에서 크기와 각도를 되찾는다 */
function areaBox(area: Area): CSSProperties {
  if (!area.shape) return boxOf(area.rect);
  const [a, b, c] = area.shape;
  const center = { x: (a.x + c.x) / 2, y: (a.y + c.y) / 2 };
  const angle = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI;
  return turnedBox(
    center,
    Math.hypot(b.x - a.x, b.y - a.y),
    Math.hypot(c.x - b.x, c.y - b.y),
    angle,
  );
}

/** 그 벽 안쪽 면에서 문·창 가운데의 바닥 위치 */
function openingCenter(opening: Opening, room: Room): Point {
  const along = opening.offset + opening.width / 2;
  switch (opening.wall) {
    case "north":
      return { x: along, y: 0 };
    case "south":
      return { x: along, y: room.depth };
    case "west":
      return { x: 0, y: along };
    case "east":
      return { x: room.width, y: along };
  }
}

/** 문·창의 바닥에서 위아래 */
function openingSpan(opening: Opening, room: Room) {
  if (opening.kind === "window") return windowSpan(opening, room.height);
  return { sill: 0, height: Math.min(DOOR_HEIGHT, room.height) };
}

type Grab = (event: PointerEvent, opening: Opening) => void;

/** clashed: 다른 문·창과 겹친 문·창 id 를 빈칸으로 이은 것 */
function WallFace({
  wall,
  room,
  clashed,
  onGrab,
}: {
  wall: Wall;
  room: Room;
  clashed: string;
  onGrab?: Grab;
}) {
  const long = wall === "north" || wall === "south" ? room.width : room.depth;
  const flipped = wall === "west" || wall === "south";
  return (
    <span className="rm-wall-face">
      {room.openings
        .filter((opening) => opening.wall === wall)
        .map((opening) => {
          const left = flipped ? long - opening.offset - opening.width : opening.offset;
          const { sill, height } = openingSpan(opening, room);
          return (
            <span
              key={opening.id}
              className={`rm-opening rm-${opening.kind}`}
              data-bad={clashed.split(" ").includes(opening.id) || undefined}
              data-movable={onGrab ? "" : undefined}
              style={{
                left: px(left),
                top: px(Math.max(0, room.height - sill - height)),
                width: px(opening.width),
                height: px(height),
              }}
              onPointerDown={onGrab && ((event) => onGrab(event, opening))}
            />
          );
        })}
    </span>
  );
}

const PAINT: [number, number, number] = [236, 238, 230];

const Walls = memo(function Walls({
  room,
  tall,
  clashed,
  onGrab,
}: {
  room: Room;
  tall: Wall[];
  clashed: string;
  onGrab?: Grab;
}) {
  const { width: w, depth: d, height: h } = room;
  const t = WALL_THICK;
  const shape: Record<Wall, { x: number; y: number; w: number; d: number }> = {
    north: { x: -t, y: -t, w: w + t * 2, d: t },
    south: { x: -t, y: d, w: w + t * 2, d: t },
    west: { x: -t, y: 0, w: t, d },
    east: { x: w, y: 0, w: t, d },
  };
  const inner: Record<Wall, string> = {
    north: `translate3d(0, 0, ${px(h)}px) rotateX(-90deg)`,
    south: `translate3d(${px(w)}px, ${px(d)}px, ${px(h)}px) rotateZ(180deg) rotateX(-90deg)`,
    west: `translate3d(0, ${px(d)}px, ${px(h)}px) rotateZ(-90deg) rotateX(-90deg)`,
    east: `translate3d(${px(w)}px, 0, ${px(h)}px) rotateZ(90deg) rotateX(-90deg)`,
  };
  return WALLS.map((wall) => {
    const long = wall === "north" || wall === "south" ? w : d;
    return (
      <div
        key={wall}
        className="rm-wall"
        data-wall={wall}
        style={{ transform: `scaleZ(${tall.includes(wall) ? 1 : WALL_LOW / h})` }}
      >
        <Box {...shape[wall]} h={h} color={PAINT} />
        <i
          className="rm-face rm-inner"
          data-light={wall}
          style={{ width: px(long), height: px(h), transform: inner[wall] }}
        >
          <WallFace wall={wall} room={room} clashed={clashed} onGrab={onGrab} />
        </i>
      </div>
    );
  });
});

/** 여닫이문이 쓸고 지나가는 자리. 경첩은 벽의 앞쪽 끝에 있다고 본다 */
function swing(opening: Opening, room: Room) {
  const { wall, offset, width } = opening;
  const r = Math.min(opening.clear, width);
  const along = (from: number, to: number) =>
    wall === "north"
      ? `M${from} 0A${r} ${r} 0 0 1 ${to} ${r}L${to} 0Z`
      : wall === "south"
        ? `M${from} ${room.depth}A${r} ${r} 0 0 0 ${to} ${room.depth - r}L${to} ${room.depth}Z`
        : wall === "west"
          ? `M0 ${from}A${r} ${r} 0 0 0 ${r} ${to}L0 ${to}Z`
          : `M${room.width} ${from}A${r} ${r} 0 0 1 ${room.width - r} ${to}L${room.width} ${to}Z`;
  return along(offset + width, offset + width - r);
}

/** 창으로 들어온 빛이 바닥에 떨어진 자리 */
function sunlight(opening: Opening, room: Room) {
  const { wall, offset, width } = opening;
  const reach = Math.min(wallDepth(wall, room) * 0.62, 2300);
  const lean = reach * 0.42;
  const from = offset + 40;
  const to = offset + width - 40;
  switch (wall) {
    case "north":
      return `${from},0 ${to},0 ${to + lean},${reach} ${from + lean},${reach}`;
    case "south":
      return `${from},${room.depth} ${to},${room.depth} ${to + lean},${room.depth - reach} ${from + lean},${room.depth - reach}`;
    case "west":
      return `0,${from} 0,${to} ${reach},${to + lean} ${reach},${from + lean}`;
    case "east":
      return `${room.width},${from} ${room.width},${to} ${room.width - reach},${to + lean} ${room.width - reach},${from + lean}`;
  }
}
const wallDepth = (wall: Wall, room: Room) =>
  wall === "north" || wall === "south" ? room.depth : room.width;

const along = (from: Point, to: Point, parts: number[]): Point[] =>
  parts.map((part) => ({
    x: from.x + (to.x - from.x) * part,
    y: from.y + (to.y - from.y) * part,
  }));

const SIDE_NAMES = { north: "위", east: "오른쪽", south: "아래", west: "왼쪽" } as const;
const OPENING_NAMES = { door: "문", window: "창" } as const;
/** 돌림 손잡이를 가구 가운데에서 화면으로 이만큼(px) 이상 띄운다 */
const SPIN_APART = 78;
const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

type Drag =
  | { kind: "item"; id: string; pointer: number; x: number; y: number; from: Placement }
  | { kind: "spin"; id: string; pointer: number; from: Placement; grab: Point }
  | { kind: "opening"; id: string; pointer: number; x: number; y: number; from: Opening };

/** 앞서 그린 각도에서 가까운 쪽으로 돌게 한다. 350도에서 0도로 갈 때 거꾸로 한 바퀴 돌지 않는다 */
const unwrap = (before: number | undefined, angle: number) =>
  before === undefined ? angle : before + ((((angle - before) % 360) + 540) % 360) - 180;

/** 고른 가구에서 벽이나 옆 가구까지 긋는 치수선. 왼쪽 칸의 위·왼쪽이 그림에서 어디인지도 알려 준다 */
function gapLines(room: Room, items: Placement[], item: Placement) {
  const rect = footprint(item);
  const x = rect.x + rect.width / 2;
  const y = rect.y + rect.depth / 2;
  const start = {
    north: { x, y: rect.y },
    south: { x, y: rect.y + rect.depth },
    west: { x: rect.x, y },
    east: { x: rect.x + rect.width, y },
  };
  const way = { north: [0, -1], south: [0, 1], west: [-1, 0], east: [1, 0] };
  return gapsAround(room, items, item)
    .filter((gap) => gap.distance >= 100)
    .map(({ side, distance }) => ({
      side,
      label: `${SIDE_NAMES[side]} ${cm(distance)}`,
      from: start[side],
      to: {
        x: start[side].x + way[side][0] * distance,
        y: start[side].y + way[side][1] * distance,
      },
    }));
}

export function RoomModel({
  room,
  items,
  verdict,
  view,
  corner = 0,
  selectedId = null,
  ghost = null,
  routeId = null,
  onSelect,
  onMove,
  onOpening,
  still = false,
  sway = false,
  label,
}: RoomModelProps) {
  const stage = useRef<HTMLDivElement>(null);
  const [measured, setBox] = useState<{ width: number; height: number } | null>(null);
  const box = measured ?? { width: 640, height: 480 };
  const drag = useRef<Drag | null>(null);
  const [dragging, setDragging] = useState<{ id: string; kind: Drag["kind"] } | null>(null);
  const [drawn, setDrawn] = useState<Record<string, number>>({});
  const grabRef = useRef<Grab | null>(null);
  const grab = useCallback<Grab>((event, opening) => grabRef.current?.(event, opening), []);

  useLayoutEffect(() => {
    const element = stage.current;
    if (!element) return;
    const measure = () => {
      const { clientWidth, clientHeight } = element;
      if (clientWidth && clientHeight) setBox({ width: clientWidth, height: clientHeight });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const camera = useMemo(() => (view === "plan" ? PLAN : solidCamera(corner)), [view, corner]);
  const { scale, shift } = fit(camera, room, box, view === "plan" ? 0.8 : 0.9);
  const screen = (x: number, y: number, z = 0) => {
    const at = project(camera, room, x, y, z);
    return { left: box.width / 2 + at.x * scale, top: box.height / 2 + shift + at.y * scale };
  };
  const tall = useMemo(() => farWalls(camera), [camera]);
  const clashed = useMemo(
    () =>
      openingClashes(room)
        .flat()
        .map((opening) => opening.id)
        .join(" "),
    [room],
  );
  const badIds = useMemo(
    () => new Set(verdict?.issues.flatMap((issue) => issue.ids) ?? []),
    [verdict],
  );
  const chair = pairedChair(items);
  const shown = ghost ? [...items.filter((item) => item.role !== ghost.role), ghost] : items;
  const routes = ghost ? [] : (verdict?.routes ?? []).filter((found) => found.points.length > 1);
  const route = verdict?.routes.find((found) => found.id === routeId) ?? verdict?.narrowest ?? null;
  const narrow = Boolean(route?.narrowest);
  const editable = !still && Boolean(onMove);
  const movable = !still && Boolean(onOpening);
  const routeAt = route && labelPoint(route);
  const chosen = items.find((item) => item.id === selectedId && item !== chair) ?? null;
  const gaps = chosen && !ghost ? gapLines(room, items, chosen) : [];
  const spin =
    editable && chosen && !ghost ? { center: centerOf(chosen), at: spinSpot(chosen) } : null;

  // 화면에 그리는 각도는 바로 앞 각도에서 가까운 쪽으로 이어 붙인다.
  const angles = Object.fromEntries(
    shown.map((raw) => [raw.id, unwrap(drawn[raw.id], seatOf(raw).angle)]),
  );
  if (Object.keys(angles).some((id) => angles[id] !== drawn[id])) setDrawn(angles);

  useLayoutEffect(() => {
    grabRef.current = movable ? startOpening : null;
  });

  /** 가구 이름표에 가리지 않게 가장 먼 자리를 고른다 */
  /** 문·창 이름표 자리. 벽이 낮게 접힌 쪽이면 낮은 벽 위에 둔다 */
  function openingTagSpot(opening: Opening) {
    const at = openingCenter(opening, room);
    const { sill, height } = openingSpan(opening, room);
    const lift = !camera.tilt ? 0 : tall.includes(opening.wall) ? sill + height / 2 : WALL_LOW;
    return screen(at.x, at.y, lift);
  }

  function clearestSpot(spots: Point[]): Point | null {
    const tags = [
      ...items
        .filter((item) => item !== chair)
        .map((item) => {
          const rect = footprint(item);
          return screen(
            rect.x + rect.width / 2,
            rect.y + rect.depth / 2,
            camera.tilt ? item.height + 120 : 0,
          );
        }),
      ...(movable && !ghost ? room.openings.map(openingTagSpot) : []),
    ];
    const space = (spot: Point) => {
      const at = screen(spot.x, spot.y);
      return Math.min(
        ...tags.map((tag) =>
          Math.max(Math.abs(tag.left - at.left) / 2.4, Math.abs(tag.top - at.top)),
        ),
      );
    };
    return spots.reduce<Point | null>(
      (best, spot) => (!best || space(spot) > space(best) ? spot : best),
      null,
    );
  }

  /** 좁은 길은 좁은 곳에 폭을 적는다 */
  function labelPoint({ narrowest, points }: Route): Point | null {
    return (
      narrowest ??
      clearestSpot(
        points.flatMap((point, index) =>
          points[index + 1] ? along(point, points[index + 1], [0, 0.25, 0.5, 0.75]) : [point],
        ),
      )
    );
  }

  function seatOf(item: Placement): Placement {
    // 책상과 짝인 의자는 책상 앞에 놓고 책상을 보게 돌린다.
    if (item !== chair) return item;
    return seatBy(
      items.find((other) => other.role === "desk")!,
      item,
    );
  }

  /** 돌림 손잡이를 둘 바닥 자리. 앞쪽이 방 밖이면 뒤쪽에 둔다 */
  function spinSpot(item: Placement): Point {
    const center = centerOf(item);
    const front = frontOf(item.angle);
    const reach = item.depth / 2 + 380;
    const at = (sign: number) => ({
      x: center.x + front.x * reach * sign,
      y: center.y + front.y * reach * sign,
    });
    const inRoom = (point: Point) =>
      point.x >= 0 && point.y >= 0 && point.x <= room.width && point.y <= room.depth;
    const side = inRoom(at(1)) || !inRoom(at(-1)) ? 1 : -1;
    // 작은 화면에서도 손잡이가 이름표와 겹치지 않게 화면에서 일정 거리 이상 띄운다.
    const from = screen(center.x, center.y);
    const to = screen(at(side).x, at(side).y);
    const apart = Math.hypot(to.left - from.left, to.top - from.top);
    return apart >= SPIN_APART || !apart ? at(side) : at((side * SPIN_APART) / apart);
  }

  /** 화면 위 포인터를 바닥의 한 점에서 본 바닥 방향으로 */
  function floorFrom(center: Point, clientX: number, clientY: number): Point {
    const bounds = stage.current!.getBoundingClientRect();
    const at = screen(center.x, center.y);
    return floorDelta(
      camera,
      scale,
      clientX - bounds.left - at.left,
      clientY - bounds.top - at.top,
    );
  }

  /** 벽을 벗어나지 않게 10mm 단위로 */
  function slideTo(opening: Opening, offset: number) {
    const most = Math.max(0, wallLength(opening.wall, room) - opening.width);
    return Math.min(Math.max(0, Math.round(offset / 10) * 10), most);
  }

  function capture(event: PointerEvent, next: Drag) {
    event.preventDefault();
    event.stopPropagation();
    stage.current?.setPointerCapture(event.pointerId);
    drag.current = next;
    setDragging({ id: next.id, kind: next.kind });
  }

  function startDrag(event: PointerEvent, item: Placement) {
    if (!editable || event.button !== 0) return;
    const target = item === chair ? items.find((other) => other.role === "desk")! : item;
    capture(event, {
      kind: "item",
      id: target.id,
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      from: target,
    });
    onSelect?.(target.id);
  }

  function startSpin(event: PointerEvent, item: Placement) {
    if (!editable || event.button !== 0) return;
    capture(event, {
      kind: "spin",
      id: item.id,
      pointer: event.pointerId,
      from: item,
      grab: floorFrom(centerOf(item), event.clientX, event.clientY),
    });
  }

  function startOpening(event: PointerEvent, opening: Opening) {
    if (!movable || event.button !== 0) return;
    capture(event, {
      kind: "opening",
      id: opening.id,
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      from: opening,
    });
  }

  function moveDrag(event: PointerEvent) {
    const active = drag.current;
    if (!active || active.pointer !== event.pointerId) return;
    if (active.kind === "spin") {
      const to = floorFrom(centerOf(active.from), event.clientX, event.clientY);
      // 가운데에 너무 가까우면 방향이 튄다.
      if (Math.hypot(to.x, to.y) < 80) return;
      onMove?.(
        turnedTo(room, active.from, spun(active.from.angle, active.grab, to, event.shiftKey)),
      );
      return;
    }
    if (Math.abs(event.clientX - active.x) + Math.abs(event.clientY - active.y) < 3) return;
    const delta = floorDelta(camera, scale, event.clientX - active.x, event.clientY - active.y);
    if (active.kind === "opening") {
      const { wall, offset } = active.from;
      const along = wall === "north" || wall === "south" ? delta.x : delta.y;
      onOpening?.(active.id, { offset: slideTo(active.from, offset + along) });
      return;
    }
    onMove?.(
      snap(room, items, {
        ...active.from,
        x: active.from.x + delta.x,
        y: active.from.y + delta.y,
      }),
    );
  }

  function endDrag(event: PointerEvent) {
    if (drag.current?.pointer !== event.pointerId) return;
    drag.current = null;
    setDragging(null);
  }

  function nudge(event: KeyboardEvent, item: Placement) {
    if (!editable) return;
    const step = event.shiftKey ? 10 : GRID;
    const arrow = ARROWS[event.key];
    if (arrow) {
      event.preventDefault();
      const axis = axisOf(camera, arrow[0], arrow[1]);
      onMove?.(clampTo(room, { ...item, x: item.x + axis.x * step, y: item.y + axis.y * step }));
    } else if (event.key === "r" || event.key === "R" || event.key === "ㄱ") {
      event.preventDefault();
      onMove?.(turned(room, item, event.shiftKey ? -TURN_STEP : TURN_STEP));
    } else if (event.key === "Escape") {
      onSelect?.(null);
    }
  }

  /** 손잡이에서 화살표: 15도씩, Shift 와 함께 1도씩 */
  function spinKey(event: KeyboardEvent, item: Placement) {
    const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[event.key];
    if (!by) return;
    event.preventDefault();
    onMove?.(turned(room, item, by * (event.shiftKey ? 1 : TURN_STEP)));
  }

  /** 문·창 이름표에서 화살표: 벽을 따라 5cm, Shift 와 함께 1cm */
  function nudgeOpening(event: KeyboardEvent, opening: Opening) {
    const arrow = ARROWS[event.key];
    if (!arrow) return;
    event.preventDefault();
    const axis = axisOf(camera, arrow[0], arrow[1]);
    const along = opening.wall === "north" || opening.wall === "south" ? axis.x : axis.y;
    const step = event.shiftKey ? 10 : GRID;
    if (along) onOpening?.(opening.id, { offset: slideTo(opening, opening.offset + along * step) });
  }

  const nearY = Math.cos((camera.spin * Math.PI) / 180) >= 0 ? room.depth + 260 : -260;
  const nearX =
    Math.sin((camera.spin * Math.PI) / 180) >= 0 && camera.tilt ? room.width + 260 : -260;

  return (
    <div
      ref={stage}
      className="rm-stage"
      data-view={view}
      data-dragging={dragging ? "" : undefined}
      role="group"
      aria-label={label}
      onPointerDown={() => onSelect?.(null)}
      onPointerMove={moveDrag}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
    >
      {measured && (
        <div
          className="rm-camera"
          aria-hidden="true"
          style={{
            transform: `translate3d(0, ${shift}px, 0) scale3d(${scale}, ${scale}, ${scale}) rotateX(${camera.tilt}deg)`,
          }}
        >
          <div className="rm-turn" style={{ transform: `rotateZ(${camera.spin}deg)` }}>
            <div className={`rm-sway${sway ? " rm-swaying" : ""}`}>
              <div
                className="rm-room"
                style={{
                  transform: `translate3d(${-px(room.width) / 2}px, ${-px(room.depth) / 2}px, 0)`,
                }}
              >
                <div
                  className="rm-shadow"
                  style={{ width: px(room.width + 400), height: px(room.depth + 400) }}
                />
                <div
                  className="rm-floor"
                  data-floor={room.floor ?? "oak"}
                  style={{ width: px(room.width), height: px(room.depth) }}
                >
                  <svg
                    className="rm-ground"
                    viewBox={`0 0 ${room.width} ${room.depth}`}
                    width={px(room.width)}
                    height={px(room.depth)}
                  >
                    {room.openings
                      .filter((opening) => opening.kind === "window")
                      .map((opening) => (
                        <polygon
                          key={opening.id}
                          className="rm-sun"
                          points={sunlight(opening, room)}
                        />
                      ))}
                    {room.openings
                      .filter((opening) => opening.kind === "door" && opening.clear > 0)
                      .map((opening) => (
                        <path
                          key={opening.id}
                          className="rm-swing"
                          data-bad={badIds.has(opening.id) || undefined}
                          d={swing(opening, room)}
                        />
                      ))}
                  </svg>
                  {verdict?.floor.clear
                    .filter((area) => !room.openings.some((opening) => opening.id === area.id))
                    .map((area) => (
                      <span
                        key={area.id}
                        className="rm-zone"
                        data-bad={badIds.has(area.id) || undefined}
                        style={areaBox(area)}
                      />
                    ))}
                  {verdict?.floor.furniture
                    .filter((area) => items.some((item) => chairZoneId(item.id) === area.id))
                    .map((area) => (
                      <span
                        key={area.id}
                        className="rm-zone rm-seat"
                        data-bad={badIds.has(area.id) || undefined}
                        style={areaBox(area)}
                      />
                    ))}
                  {routes.length > 0 && (
                    <svg
                      className="rm-route"
                      viewBox={`0 0 ${room.width} ${room.depth}`}
                      width={px(room.width)}
                      height={px(room.depth)}
                    >
                      {["band", "flow"].map((layer) => (
                        <g key={layer} className={`rm-route-${layer}`}>
                          {routes
                            .filter((found) => !routeId || found.id === routeId)
                            .sort((a, b) => b.width - a.width)
                            .map((found) => (
                              <polyline
                                key={found.id}
                                data-narrow={found.narrowest ? "" : undefined}
                                points={found.points.map((at) => `${at.x},${at.y}`).join(" ")}
                                strokeWidth={layer === "band" ? found.width : undefined}
                              />
                            ))}
                        </g>
                      ))}
                    </svg>
                  )}
                  {shown.map((item) => (
                    <span
                      key={item.id}
                      className="rm-contact"
                      data-role={item.role}
                      style={floorBox(seatOf(item))}
                    />
                  ))}
                  {chosen && <span className="rm-selected" style={floorBox(chosen)} />}
                  {spin && (
                    <svg
                      className="rm-spin-line"
                      viewBox={`0 0 ${room.width} ${room.depth}`}
                      width={px(room.width)}
                      height={px(room.depth)}
                    >
                      <line x1={spin.center.x} y1={spin.center.y} x2={spin.at.x} y2={spin.at.y} />
                    </svg>
                  )}
                  {gaps.length > 0 && (
                    <svg
                      className="rm-gaps"
                      viewBox={`0 0 ${room.width} ${room.depth}`}
                      width={px(room.width)}
                      height={px(room.depth)}
                    >
                      {gaps.map(({ side, from, to }) => (
                        <line key={side} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />
                      ))}
                    </svg>
                  )}
                </div>
                <Walls
                  room={room}
                  tall={tall}
                  clashed={clashed}
                  onGrab={movable ? grab : undefined}
                />
                {shown.map((raw) => {
                  const item = seatOf(raw);
                  const rect = footprint(item);
                  const isGhost = raw === ghost;
                  const moving =
                    dragging?.id === raw.id ||
                    (raw === chair && dragging !== null && dragging.kind !== "opening");
                  const lifted = dragging?.kind === "item" && dragging.id === raw.id;
                  return (
                    <div
                      key={raw.id}
                      className="rm-item"
                      data-testid={`room-item-${raw.role}`}
                      data-moving={moving || undefined}
                      data-editable={editable || undefined}
                      style={{
                        transform: `translate3d(${px(rect.x + rect.width / 2)}px, ${px(rect.y + rect.depth / 2)}px, ${lifted ? px(60) : 0}px) rotateZ(${angles[raw.id] ?? item.angle}deg)`,
                      }}
                      onPointerDown={(event) => startDrag(event, raw)}
                    >
                      <div
                        className="rm-drop"
                        style={{
                          transform: `translate3d(${-px(item.width) / 2}px, ${-px(item.depth) / 2}px, 0)`,
                        }}
                      >
                        <FurnitureShape
                          role={item.role}
                          width={item.width}
                          depth={item.depth}
                          height={item.height}
                          color={item.color}
                          productType={item.productType}
                          angle={item.angle}
                          bad={badIds.has(raw.id) && !isGhost}
                          ghost={isGhost}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {!still && measured && (
        <>
          <span className="rm-measure" style={screen(room.width / 2, nearY)}>
            {cm(room.width)}cm
          </span>
          <span className="rm-measure" style={screen(nearX, room.depth / 2)}>
            {cm(room.depth)}cm
          </span>
          {gaps.map(({ side, label: text, from, to }) => {
            const at = clearestSpot(along(from, to, [0.5, 0.65, 0.8, 1])) ?? to;
            return (
              <span key={side} className="rm-gap-label" style={screen(at.x, at.y)}>
                {text}
              </span>
            );
          })}
          {route && routeAt && !ghost && !gaps.length && (
            <span
              className="rm-route-label"
              data-narrow={narrow || undefined}
              style={screen(routeAt.x, routeAt.y)}
            >
              {narrow ? `${cm(route.width)}cm` : `길 ${cm(route.width)}cm 이상`}
            </span>
          )}
          {items
            .filter((item) => item !== chair && item.role !== ghost?.role)
            .map((item) => {
              const rect = footprint(item);
              return (
                <button
                  key={item.id}
                  type="button"
                  className="rm-tag"
                  data-testid={`room-tag-${item.role}`}
                  data-bad={badIds.has(item.id) || undefined}
                  aria-pressed={selectedId === item.id}
                  aria-label={`${item.label} ${sizeText(item)}, 왼쪽에서 ${cm(rect.x)}cm 위에서 ${cm(rect.y)}cm`}
                  style={screen(
                    rect.x + rect.width / 2,
                    rect.y + rect.depth / 2,
                    camera.tilt ? item.height + 120 : 0,
                  )}
                  onPointerDown={(event) => startDrag(event, item)}
                  onClick={() => onSelect?.(item.id)}
                  onFocus={() => onSelect?.(item.id)}
                  onKeyDown={(event) => nudge(event, item)}
                >
                  {item.label}
                </button>
              );
            })}
          {spin && chosen && (
            <span
              className="rm-turn-tools"
              style={screen(spin.at.x, spin.at.y)}
              onPointerDown={(event) => event.stopPropagation()}
            >
              {([-1, 0, 1] as const).map((by) =>
                by === 0 ? (
                  <button
                    key={by}
                    type="button"
                    role="slider"
                    className="rm-spin"
                    data-testid="turn-handle"
                    aria-label={`${chosen.label} 돌리기`}
                    aria-valuemin={0}
                    aria-valuemax={359}
                    aria-valuenow={chosen.angle}
                    aria-valuetext={`${chosen.angle}도`}
                    title="끌어서 돌리기. Shift를 누르면 1도씩 돕니다"
                    onPointerDown={(event) => startSpin(event, chosen)}
                    onKeyDown={(event) => spinKey(event, chosen)}
                  >
                    {chosen.angle}°
                  </button>
                ) : (
                  <button
                    key={by}
                    type="button"
                    data-testid={by === 1 ? "turn-right" : "turn-left"}
                    aria-label={`${chosen.label} ${by === 1 ? "시계 방향으로" : "반대 방향으로"} ${TURN_STEP}도 돌리기`}
                    title={
                      by === 1
                        ? `시계 방향으로 ${TURN_STEP}도 (R)`
                        : `반대 방향으로 ${TURN_STEP}도 (Shift+R)`
                    }
                    onClick={() => onMove?.(turned(room, chosen, by * TURN_STEP))}
                  >
                    <svg viewBox="0 0 20 20" aria-hidden="true" data-flip={by === -1 || undefined}>
                      <path d="M15.5 10a5.5 5.5 0 1 1-1.6-3.9" />
                      <path d="M14.4 2.8v3.6h-3.6" />
                    </svg>
                  </button>
                ),
              )}
            </span>
          )}
          {movable &&
            !ghost &&
            room.openings.map((opening) => {
              const from = opening.wall === "north" || opening.wall === "south" ? "왼쪽" : "위쪽";
              return (
                <button
                  key={opening.id}
                  type="button"
                  className="rm-opening-tag"
                  data-testid={`opening-tag-${opening.id}`}
                  data-bad={clashed.split(" ").includes(opening.id) || undefined}
                  aria-label={`${OPENING_NAMES[opening.kind]}, ${WALL_LABELS[opening.wall]} ${from} 끝에서 ${cm(opening.offset)}cm. 끌거나 화살표로 벽을 따라 옮깁니다`}
                  title="끌어서 벽을 따라 옮기기"
                  style={openingTagSpot(opening)}
                  onPointerDown={(event) => startOpening(event, opening)}
                  onKeyDown={(event) => nudgeOpening(event, opening)}
                >
                  {OPENING_NAMES[opening.kind]}
                </button>
              );
            })}
          {ghost && (
            <span
              className="rm-tag rm-tag-ghost"
              style={screen(
                footprint(ghost).x + footprint(ghost).width / 2,
                footprint(ghost).y + footprint(ghost).depth / 2,
                camera.tilt ? ghost.height + 120 : 0,
              )}
            >
              {ghost.label} {cm(ghost.width)} × {cm(ghost.depth)}cm
            </span>
          )}
        </>
      )}
    </div>
  );
}
