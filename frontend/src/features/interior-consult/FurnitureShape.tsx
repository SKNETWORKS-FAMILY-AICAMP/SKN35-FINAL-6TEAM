/**
 * 가구 모양. 실제 너비·깊이·높이에 맞춘 네모 상자를 겹쳐 만든다.
 * 색은 상품 색 이름에서 두 가지(틀과 상판·문·천)까지 읽고, 형태 이름(접이식, 수납 머리판,
 * 문·서랍 수, 게이트레그)으로 갈래를 나눈다. 사진과 똑같지는 않고 같은 상품으로 알아볼 정도다.
 */
import { memo, type CSSProperties, type ReactNode } from "react";
import { PX } from "./camera";
import { tonesOf, type Finish, type Rgb, type Shade } from "./shades";
import type { Placement } from "./types";

export interface Tone {
  /** 걸리는 곳이 있는 가구 */
  bad?: boolean;
  /** 아직 고르지 않은 후보를 비춰 보일 때 */
  ghost?: boolean;
}

const mix = (a: Rgb, b: Rgb, amount: number): Rgb =>
  a.map((value, index) => Math.round(value + (b[index] - value) * amount)) as Rgb;

/** 세계 기준 남·서·북·동 면의 밝기. 빛은 왼쪽 위에서 들어온다 */
const SIDE_LIGHT = [0.95, 0.85, 0.76, 0.87];

function paint(color: Rgb, light: number, tone: Tone) {
  const base = tone.bad ? mix(color, [214, 72, 62], 0.55) : color;
  const lit = base.map((value) => Math.round(Math.min(255, value * light)));
  return `rgb(${lit.join(" ")}${tone.ghost ? " / 0.62" : ""})`;
}

export interface BoxProps {
  x: number;
  y: number;
  z?: number;
  w: number;
  d: number;
  h: number;
  color: Rgb;
  /** 면 밝기를 정하는 90도 단위 방향 */
  turn?: number;
  tone?: Tone;
  radius?: number;
  front?: ReactNode;
  top?: ReactNode;
}

/** 여섯 면 가운데 바닥만 뺀 상자. 길이는 mm */
export function Box({
  x,
  y,
  z = 0,
  w,
  d,
  h,
  color,
  turn = 0,
  tone = {},
  radius = 0,
  front,
  top,
}: BoxProps) {
  const px = (value: number) => value * PX;
  const side = (index: number) => paint(color, SIDE_LIGHT[(index + turn) % 4], tone);
  const face = (width: number, height: number, transform: string, background: string) =>
    ({
      width: px(width),
      height: px(height),
      transform,
      background,
      borderRadius: radius ? px(radius) : undefined,
    }) satisfies CSSProperties;
  const at = (ax: number, ay: number, az: number) =>
    `translate3d(${px(ax)}px, ${px(ay)}px, ${px(az)}px)`;
  return (
    <>
      <i className="rm-face" style={face(w, d, at(x, y, z + h), paint(color, 1, tone))}>
        {top}
      </i>
      <i className="rm-face" style={face(w, h, `${at(x, y + d, z + h)} rotateX(-90deg)`, side(0))}>
        {front}
      </i>
      <i
        className="rm-face"
        style={face(d, h, `${at(x, y, z + h)} rotateZ(90deg) rotateX(-90deg)`, side(1))}
      />
      <i
        className="rm-face"
        style={face(w, h, `${at(x + w, y, z + h)} rotateZ(180deg) rotateX(-90deg)`, side(2))}
      />
      <i
        className="rm-face"
        style={face(d, h, `${at(x + w, y + d, z + h)} rotateZ(-90deg) rotateX(-90deg)`, side(3))}
      />
    </>
  );
}

const LINEN: Rgb = [248, 246, 240];
const BLANKET: Rgb = [147, 180, 163];
const PILLOW: Rgb = [255, 254, 250];
const DARK: Rgb = [52, 60, 62];

interface ShapeProps {
  w: number;
  d: number;
  h: number;
  /** 틀(몸통) 색 */
  color: Rgb;
  /** 상판·문·천·자리 색. 이름에 한 색뿐이면 틀과 같다 */
  accent: Shade;
  finish?: Finish;
  type: string;
  turn: number;
  tone: Tone;
}

/** 겉면에 얹는 광택·거울 */
const sheen = (finish?: Finish) =>
  finish ? <span className={`rm-finish rm-${finish}`} /> : undefined;

/** 앞면(남쪽 면) 밝기로 칠한 색. 문처럼 앞면 위에 얹는 조각에 쓴다 */
const frontPaint = (color: Rgb, turn: number, tone: Tone) =>
  paint(color, SIDE_LIGHT[turn % 4], tone);

function Legs({ w, d, top, size = 45, ...rest }: ShapeProps & { top: number; size?: number }) {
  const inset = 25;
  return [
    [inset, inset],
    [w - inset - size, inset],
    [inset, d - inset - size],
    [w - inset - size, d - inset - size],
  ].map(([x, y]) => (
    <Box
      key={`${x}-${y}`}
      x={x}
      y={y}
      w={size}
      d={size}
      h={top}
      color={mix(rest.color, DARK, 0.12)}
      turn={rest.turn}
      tone={rest.tone}
    />
  ));
}

function Bed(props: ShapeProps) {
  const { w, d, h, color, accent, type, turn, tone } = props;
  const shared = { turn, tone };
  const daybed = /day-?bed/i.test(type);
  // 수납 머리판: 머리 쪽에 낮은 선반이 붙는다. 높이는 상품 높이를 넘기지 않는다.
  const headboard = /headboard/i.test(type);
  const base = h <= 420 ? h : 300;
  const twin = /2 mattresses/i.test(type);
  const mattress = twin ? 220 : 170;
  const rest = h > base + 120;
  const edge = 45;
  const head = headboard ? Math.min(300, d * 0.15) : edge;
  const lie = base + mattress;
  const pillows = w >= 1300 ? 2 : 1;
  const pillow = Math.min(620, (w - 160) / pillows - 40);
  return (
    <>
      <Box
        x={0}
        y={0}
        w={w}
        d={d}
        h={base}
        color={color}
        {...shared}
        front={/drawer|storage/i.test(type) ? <span className="rm-drawers" /> : undefined}
      />
      {headboard && (
        <Box
          x={0}
          y={0}
          z={base}
          w={w}
          d={head}
          h={Math.max(120, h - base)}
          color={accent.rgb}
          {...shared}
          front={<span className="rm-shelves" />}
        />
      )}
      <Box
        x={edge}
        y={head + 20}
        z={base}
        w={w - edge * 2}
        d={d - edge - head - 20}
        h={mattress}
        color={LINEN}
        radius={50}
        {...shared}
        front={twin ? <span className="rm-twin" /> : undefined}
      />
      <Box
        x={edge - 12}
        y={d * 0.36}
        z={base + 20}
        w={w - edge * 2 + 24}
        d={d * 0.64 - edge - 10}
        h={mattress + 22}
        color={BLANKET}
        radius={60}
        {...shared}
        top={<span className="rm-fold" />}
      />
      {Array.from({ length: pillows }, (_, index) => (
        <Box
          key={index}
          x={80 + index * ((w - 160) / pillows) + ((w - 160) / pillows - pillow) / 2}
          y={head + 65}
          z={lie}
          w={pillow}
          d={360}
          h={90}
          color={PILLOW}
          radius={90}
          {...shared}
        />
      ))}
      {rest && !headboard && (
        <Box x={0} y={0} z={base} w={w} d={edge} h={h - base} color={accent.rgb} {...shared} />
      )}
      {rest && daybed && (
        <>
          <Box
            x={0}
            y={edge}
            z={base}
            w={edge}
            d={d - edge * 2}
            h={h - base}
            color={color}
            {...shared}
          />
          <Box x={0} y={d - edge} z={base} w={w} d={edge} h={h - base} color={color} {...shared} />
        </>
      )}
    </>
  );
}

function Desk(props: ShapeProps) {
  const { w, d, h, color, accent, type, turn, tone } = props;
  const shared = { turn, tone };
  const work = Math.min(h, 750);
  const slab = 32;
  const cabinet = /drawer|storage|box|combination/i.test(type) || w >= 1350;
  const block = Math.min(360, w * 0.32);
  return (
    <>
      <Legs {...props} color={accent.rgb} top={work - slab} />
      {cabinet && (
        <Box
          x={w - block - 20}
          y={30}
          z={60}
          w={block}
          d={d - 60}
          h={work - slab - 60}
          color={mix(accent.rgb, DARK, 0.05)}
          {...shared}
          front={<span className="rm-drawers rm-drawers-stack" />}
        />
      )}
      <Box
        x={0}
        y={0}
        z={work - slab}
        w={w}
        d={d}
        h={slab}
        color={color}
        {...shared}
        top={sheen(props.finish)}
      />
      {h > 900 && (
        <Box
          x={0}
          y={0}
          z={work}
          w={w}
          d={Math.min(240, d * 0.4)}
          h={h - work}
          color={color}
          {...shared}
          front={<span className="rm-shelves" />}
        />
      )}
      {w >= 700 && d >= 380 && !tone.ghost && (
        <>
          <Box
            x={w * 0.36}
            y={d * 0.52}
            z={work}
            w={300}
            d={190}
            h={12}
            color={[190, 196, 196]}
            radius={14}
            {...shared}
          />
          <Box
            x={w * 0.36}
            y={d * 0.52 - 12}
            z={work}
            w={300}
            d={12}
            h={200}
            color={DARK}
            {...shared}
            front={<span className="rm-screen" />}
          />
        </>
      )}
    </>
  );
}

function Chair(props: ShapeProps) {
  const { w, d, h, color, accent, type, turn, tone } = props;
  const shared = { turn, tone };
  const seat = Math.min(450, h * 0.58);
  // 접이식 의자: 가는 다리와 얇은 자리, 등받이는 위쪽 띠 하나만이라 뒤가 비친다.
  if (/folding/i.test(type)) {
    const band = Math.min(140, (h - seat) * 0.4);
    return (
      <>
        <Legs {...props} top={seat - 22} size={22} />
        <Box
          x={0}
          y={0}
          z={seat - 22}
          w={w}
          d={d}
          h={22}
          color={accent.rgb}
          radius={20}
          {...shared}
        />
        {[22, w - 44].map((x) => (
          <Box key={x} x={x} y={0} z={seat} w={22} d={22} h={h - seat} color={color} {...shared} />
        ))}
        <Box
          x={22}
          y={0}
          z={h - band}
          w={w - 44}
          d={22}
          h={band}
          color={mix(color, DARK, 0.06)}
          {...shared}
        />
      </>
    );
  }
  return (
    <>
      <Legs {...props} top={seat - 35} size={32} />
      <Box
        x={0}
        y={0}
        z={seat - 35}
        w={w}
        d={d}
        h={35}
        color={accent.rgb}
        radius={30}
        {...shared}
      />
      <Box
        x={10}
        y={0}
        z={seat + 90}
        w={w - 20}
        d={28}
        h={h - seat - 90}
        color={mix(color, DARK, 0.06)}
        {...shared}
      />
    </>
  );
}

function Wardrobe(props: ShapeProps) {
  const { w, d, h, color, type, turn, tone } = props;
  const shared = { turn, tone };
  const open = /combination/i.test(type) && h < 2250 && d <= 520;
  if (open)
    return (
      <>
        <Box x={0} y={0} w={w} d={30} h={h} color={color} {...shared} />
        <Box x={0} y={30} w={28} d={d - 30} h={h} color={color} {...shared} />
        <Box x={w - 28} y={30} w={28} d={d - 30} h={h} color={color} {...shared} />
        {[0.06, 0.34, 0.97].map((at) => (
          <Box
            key={at}
            x={28}
            y={30}
            z={h * at}
            w={w - 56}
            d={d - 50}
            h={24}
            color={color}
            {...shared}
          />
        ))}
        {h > 1500 &&
          Array.from({ length: Math.max(2, Math.floor((w - 160) / 130)) }, (_, index) => (
            <Box
              key={`c${index}`}
              x={90 + index * 130}
              y={90}
              z={h * 0.5}
              w={70}
              d={d - 170}
              h={h * 0.42}
              color={
                ([BLANKET, [206, 190, 166], [120, 134, 150], [222, 206, 190]] as Rgb[])[index % 4]
              }
              {...shared}
            />
          ))}
      </>
    );
  // "5 doors+3 drawers" 처럼 이름에 수가 있으면 그대로 따른다.
  const named = (word: string) => Number(new RegExp(`(\\d+) ${word}`, "i").exec(type)?.[1] ?? 0);
  const slide = /sliding/i.test(type);
  const doors = slide ? 2 : named("doors") || Math.max(1, Math.round(w / 500));
  const drawers = named("drawers");
  // 문 색은 둘째 색. 거울과 다른 문이 섞인 이름(FARDAL/ÅHEIM)은 한 짝씩 번갈아 둔다.
  const { accent } = props;
  const mixed = accent.finish === "mirror" && props.finish !== "mirror";
  const door = (index: number): Shade =>
    mixed && index % 2 === 0 ? { rgb: color, finish: props.finish } : accent;
  return (
    <Box
      x={0}
      y={0}
      w={w}
      d={d}
      h={h}
      color={color}
      {...shared}
      front={
        <>
          <span
            className={`rm-doors${slide ? " rm-doors-slide" : ""}`}
            data-drawers={drawers ? "" : undefined}
            style={{ "--doors": doors } as CSSProperties}
          >
            {Array.from({ length: doors }, (_, index) => (
              <b
                key={index}
                data-side={index % 2}
                data-finish={door(index).finish}
                style={{ backgroundColor: frontPaint(door(index).rgb, turn, tone) }}
              />
            ))}
          </span>
          {drawers > 0 && (
            <span
              className="rm-drawer-row"
              style={
                {
                  "--drawers": drawers,
                  backgroundColor: frontPaint(accent.rgb, turn, tone),
                } as CSSProperties
              }
            />
          )}
        </>
      }
    />
  );
}

function Sofa(props: ShapeProps) {
  const { w, d, h, color, type, turn, tone } = props;
  const shared = { turn, tone };
  const seat = Math.min(430, h * 0.52);
  const soft = mix(color, LINEN, 0.14);
  const corner = /u-shaped|corner/i.test(type);
  const deep = corner ? Math.min(950, d * 0.4) : d;
  const arm = 190;
  const named = Number(/(\d+)-seat/i.exec(type)?.[1] ?? 0);
  const seats =
    !corner && named >= 2 && named <= 4 ? named : Math.max(2, Math.round((w - arm * 2) / 640));
  const cushion = (w - arm * 2) / seats;
  return (
    <>
      <Box x={0} y={0} w={w} d={deep} h={seat - 110} color={color} {...shared} />
      <Box x={0} y={0} z={seat - 110} w={w} d={230} h={h - seat + 110} color={color} {...shared} />
      {(corner ? [0, w - 900] : [0, w - arm]).map((x) => (
        <Box
          key={x}
          x={x}
          y={corner ? deep : 0}
          w={corner ? 900 : arm}
          d={corner ? d - deep : d}
          h={corner ? seat : seat + 150}
          color={color}
          radius={30}
          {...shared}
        />
      ))}
      {Array.from({ length: seats }, (_, index) => (
        <Box
          key={index}
          x={arm + index * cushion + 8}
          y={235}
          z={seat - 110}
          w={cushion - 16}
          d={deep - 245}
          h={130}
          color={soft}
          radius={40}
          top={sheen(props.accent.finish)}
          {...shared}
        />
      ))}
    </>
  );
}

function Table(props: ShapeProps) {
  const { w, d, h, color, accent, type, turn, tone } = props;
  const shared = { turn, tone };
  const slab = 34;
  // 게이트레그: 접은 채로 놓인다. 가운데 좁은 판 양옆으로 날개가 늘어져 있다.
  if (/gateleg/i.test(type)) {
    const leaf = Math.min(520, h - slab - 120);
    return (
      <>
        <Box
          x={w * 0.25}
          y={d * 0.3}
          w={w * 0.5}
          d={d * 0.4}
          h={h - slab}
          color={accent.rgb}
          {...shared}
          front={<span className="rm-shelves" />}
        />
        <Box x={0} y={0} z={h - slab} w={w} d={d} h={slab} color={color} {...shared} />
        {[0, w - 20].map((x) => (
          <Box
            key={x}
            x={x}
            y={20}
            z={h - slab - leaf}
            w={20}
            d={d - 40}
            h={leaf}
            color={color}
            {...shared}
          />
        ))}
      </>
    );
  }
  const folding = /folding/i.test(type);
  return (
    <>
      <Legs {...props} color={accent.rgb} top={h - slab} size={folding ? 30 : 55} />
      <Box
        x={0}
        y={0}
        z={h - slab}
        w={w}
        d={d}
        h={slab}
        color={color}
        {...shared}
        top={/extendable/i.test(type) ? <span className="rm-seam" /> : sheen(props.finish)}
      />
    </>
  );
}

const SHAPES = {
  bed: Bed,
  desk: Desk,
  chair: Chair,
  wardrobe: Wardrobe,
  sofa: Sofa,
  table: Table,
} as const;

export const FurnitureShape = memo(function FurnitureShape({
  role,
  width,
  depth,
  height,
  color,
  productType,
  angle,
  bad = false,
  ghost = false,
}: Pick<Placement, "role" | "width" | "depth" | "height" | "color" | "productType" | "angle"> &
  Tone) {
  const Shape = SHAPES[role];
  // 면 밝기는 가장 가까운 90도 방향으로 정한다. 비스듬해도 빛이 오는 쪽은 크게 다르지 않다.
  const turn = Math.round((((angle % 360) + 360) % 360) / 90) % 4;
  const [main, accent] = tonesOf(color);
  return (
    <Shape
      w={width}
      d={depth}
      h={height}
      color={main.rgb}
      finish={main.finish}
      accent={accent}
      type={productType ?? ""}
      turn={turn}
      tone={{ bad, ghost }}
    />
  );
});
