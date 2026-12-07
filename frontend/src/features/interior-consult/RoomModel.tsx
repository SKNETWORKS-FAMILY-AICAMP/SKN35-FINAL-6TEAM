/**
 * 실측한 방을 입체로 세운 모형. 가구를 끌어 옮기고, 화살표와 R 로도 옮기고 돌린다.
 * 바닥에 그린 길은 실제로 계산한 값이다. 장식용 선을 그리지 않는다.
 */
import {
  memo,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import {
  chairZoneId,
  clampTo,
  footprint,
  gapsAround,
  GRID,
  pairedChair,
  snap,
  turned,
  type Verdict,
} from "./arrange";
import { axisOf, farWalls, fit, floorDelta, PLAN, project, PX, solidCamera } from "./camera";
import { Box, FurnitureShape } from "./FurnitureShape";
import type { Rect } from "./layout";
import { openingClashes } from "./openings";
import type { Point, Route } from "./route";
import { cm, sizeText, WALLS, type Opening, type Placement, type Room, type Wall } from "./types";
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

/** clashed: 다른 문·창과 겹친 문·창 id 를 빈칸으로 이은 것 */
function WallFace({ wall, room, clashed }: { wall: Wall; room: Room; clashed: string }) {
  const long = wall === "north" || wall === "south" ? room.width : room.depth;
  const flipped = wall === "west" || wall === "south";
  return (
    <span className="rm-wall-face">
      {room.openings
        .filter((opening) => opening.wall === wall)
        .map((opening) => {
          const left = flipped ? long - opening.offset - opening.width : opening.offset;
          const top = opening.kind === "door" ? room.height - DOOR_HEIGHT : room.height * 0.24;
          const height = opening.kind === "door" ? DOOR_HEIGHT : room.height * 0.48;
          return (
            <span
              key={opening.id}
              className={`rm-opening rm-${opening.kind}`}
              data-bad={clashed.split(" ").includes(opening.id) || undefined}
              style={{
                left: px(left),
                top: px(Math.max(0, top)),
                width: px(opening.width),
                height: px(Math.min(height, room.height)),
              }}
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
}: {
  room: Room;
  tall: Wall[];
  clashed: string;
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
          <WallFace wall={wall} room={room} clashed={clashed} />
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
  still = false,
  sway = false,
  label,
}: RoomModelProps) {
  const stage = useRef<HTMLDivElement>(null);
  const [measured, setBox] = useState<{ width: number; height: number } | null>(null);
  const box = measured ?? { width: 640, height: 480 };
  const drag = useRef<{
    id: string;
    pointer: number;
    x: number;
    y: number;
    from: Placement;
  } | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);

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
  const routeAt = route && labelPoint(route);
  const editable = !still && Boolean(onMove);
  const chosen = items.find((item) => item.id === selectedId && item !== chair) ?? null;
  const gaps = chosen && !ghost ? gapLines(room, items, chosen) : [];

  /** 가구 이름표에 가리지 않게 가장 먼 자리를 고른다 */
  function clearestSpot(spots: Point[]): Point | null {
    const tags = items
      .filter((item) => item !== chair)
      .map((item) => {
        const rect = footprint(item);
        return screen(
          rect.x + rect.width / 2,
          rect.y + rect.depth / 2,
          camera.tilt ? item.height + 120 : 0,
        );
      });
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
    // 책상과 짝인 의자는 책상 앞에 놓고 같은 쪽을 보게 돌린다.
    if (item !== chair) return item;
    const desk = items.find((other) => other.role === "desk")!;
    const rect = footprint(desk);
    const turn = ((desk.turn + 2) % 4) as Placement["turn"];
    const size = footprint({ ...item, turn });
    const middleX = rect.x + (rect.width - size.width) / 2;
    const middleY = rect.y + (rect.depth - size.depth) / 2;
    const tuck = 120;
    return {
      ...item,
      turn,
      x: [middleX, rect.x - size.width + tuck, middleX, rect.x + rect.width - tuck][desk.turn],
      y: [rect.y + rect.depth - tuck, middleY, rect.y - size.depth + tuck, middleY][desk.turn],
    };
  }

  function startDrag(event: PointerEvent, item: Placement) {
    if (!editable || event.button !== 0) return;
    const target = item === chair ? items.find((other) => other.role === "desk")! : item;
    event.preventDefault();
    event.stopPropagation();
    stage.current?.setPointerCapture(event.pointerId);
    drag.current = {
      id: target.id,
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      from: target,
    };
    onSelect?.(target.id);
    setDragging(target.id);
  }

  function moveDrag(event: PointerEvent) {
    const active = drag.current;
    if (!active || active.pointer !== event.pointerId) return;
    const delta = floorDelta(camera, scale, event.clientX - active.x, event.clientY - active.y);
    if (Math.abs(event.clientX - active.x) + Math.abs(event.clientY - active.y) < 3) return;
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
    const arrow = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[
      event.key
    ];
    if (arrow) {
      event.preventDefault();
      const axis = axisOf(camera, arrow[0], arrow[1]);
      onMove?.(clampTo(room, { ...item, x: item.x + axis.x * step, y: item.y + axis.y * step }));
    } else if (event.key === "r" || event.key === "R" || event.key === "ㄱ") {
      event.preventDefault();
      onMove?.(turned(room, item, event.shiftKey ? -1 : 1));
    } else if (event.key === "Escape") {
      onSelect?.(null);
    }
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
                <div className="rm-floor" style={{ width: px(room.width), height: px(room.depth) }}>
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
                        style={boxOf(area.rect)}
                      />
                    ))}
                  {verdict?.floor.furniture
                    .filter((area) => items.some((item) => chairZoneId(item.id) === area.id))
                    .map((area) => (
                      <span
                        key={area.id}
                        className="rm-zone rm-seat"
                        data-bad={badIds.has(area.id) || undefined}
                        style={boxOf(area.rect)}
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
                      style={boxOf(footprint(seatOf(item)))}
                    />
                  ))}
                  {chosen && <span className="rm-selected" style={boxOf(footprint(chosen))} />}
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
                <Walls room={room} tall={tall} clashed={clashed} />
                {shown.map((raw) => {
                  const item = seatOf(raw);
                  const rect = footprint(item);
                  const isGhost = raw === ghost;
                  const moving = dragging === raw.id || (raw === chair && dragging !== null);
                  return (
                    <div
                      key={raw.id}
                      className="rm-item"
                      data-testid={`room-item-${raw.role}`}
                      data-moving={moving || undefined}
                      data-editable={editable || undefined}
                      style={{
                        transform: `translate3d(${px(rect.x + rect.width / 2)}px, ${px(rect.y + rect.depth / 2)}px, ${dragging === raw.id ? px(60) : 0}px) rotateZ(${item.turn * 90}deg)`,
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
                          turn={item.turn}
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
          {editable && chosen && !ghost && (
            <span
              className="rm-turn-tools"
              style={screen(
                footprint(chosen).x + footprint(chosen).width / 2,
                footprint(chosen).y + footprint(chosen).depth / 2,
                camera.tilt ? chosen.height + 120 : 0,
              )}
              onPointerDown={(event) => event.stopPropagation()}
            >
              {([-1, 1] as const).map((by) => (
                <button
                  key={by}
                  type="button"
                  data-testid={by === 1 ? "turn-right" : "turn-left"}
                  aria-label={`${chosen.label} ${by === 1 ? "시계 방향으로" : "반대 방향으로"} 돌리기`}
                  title={by === 1 ? "시계 방향으로 돌리기 (R)" : "반대 방향으로 돌리기 (Shift+R)"}
                  onClick={() => onMove?.(turned(room, chosen, by))}
                >
                  <svg viewBox="0 0 20 20" aria-hidden="true" data-flip={by === -1 || undefined}>
                    <path d="M15.5 10a5.5 5.5 0 1 1-1.6-3.9" />
                    <path d="M14.4 2.8v3.6h-3.6" />
                  </svg>
                </button>
              ))}
            </span>
          )}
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
