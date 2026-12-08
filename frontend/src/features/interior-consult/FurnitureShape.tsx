/**
 * 가구 모양. 실제 너비·깊이·높이에 맞춘 네모 상자를 겹쳐 만든다.
 * 생김새는 종류를 알아보기 위한 그림이고 제품 사진을 흉내 내지 않는다.
 */
import { memo, type CSSProperties, type ReactNode } from "react";
import { PX } from "./camera";
import type { Placement } from "./types";

type Rgb = [number, number, number];

export interface Tone {
  /** 걸리는 곳이 있는 가구 */
  bad?: boolean;
  /** 아직 고르지 않은 후보를 비춰 보일 때 */
  ghost?: boolean;
}

const COLORS: [RegExp, Rgb][] = [
  [/black|dark/i, [58, 62, 64]],
  [/brown stained|black brown|brown/i, [112, 82, 62]],
  [/oak|ash|pine|birch|wood|natural/i, [214, 178, 132]],
  [/beige|light brown/i, [219, 203, 180]],
  [/blue/i, [96, 124, 158]],
  [/green/i, [122, 148, 122]],
  [/red|pink/i, [196, 128, 118]],
  [/yellow/i, [222, 186, 98]],
  [/grey|gray/i, [158, 163, 163]],
  [/white/i, [243, 241, 235]],
];

function frameColor(name: string): Rgb {
  // "black brown", "white stained oak" 처럼 두 색이 섞인 이름은 나무색을 먼저 본다.
  if (/stained (oak|ash|pine)|oak|ash|pine/i.test(name)) return [214, 178, 132];
  if (/brown/i.test(name) && !/light brown/i.test(name)) return [112, 82, 62];
  return COLORS.find(([word]) => word.test(name))?.[1] ?? [228, 222, 210];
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
  color: Rgb;
  type: string;
  turn: number;
  tone: Tone;
}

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
  const { w, d, h, color, type, turn, tone } = props;
  const shared = { turn, tone };
  const daybed = /day-?bed/i.test(type);
  const base = h <= 420 ? h : 300;
  const mattress = 170;
  const rest = h > base + 120;
  const edge = 45;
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
      <Box
        x={edge}
        y={edge + 20}
        z={base}
        w={w - edge * 2}
        d={d - edge * 2 - 20}
        h={mattress}
        color={LINEN}
        radius={50}
        {...shared}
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
          y={110}
          z={lie}
          w={pillow}
          d={360}
          h={90}
          color={PILLOW}
          radius={90}
          {...shared}
        />
      ))}
      {rest && <Box x={0} y={0} z={base} w={w} d={edge} h={h - base} color={color} {...shared} />}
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
  const { w, d, h, color, type, turn, tone } = props;
  const shared = { turn, tone };
  const work = Math.min(h, 750);
  const slab = 32;
  const cabinet = /drawer|storage|box|combination/i.test(type) || w >= 1350;
  const block = Math.min(360, w * 0.32);
  return (
    <>
      <Legs {...props} top={work - slab} />
      {cabinet && (
        <Box
          x={w - block - 20}
          y={30}
          z={60}
          w={block}
          d={d - 60}
          h={work - slab - 60}
          color={mix(color, DARK, 0.05)}
          {...shared}
          front={<span className="rm-drawers rm-drawers-stack" />}
        />
      )}
      <Box x={0} y={0} z={work - slab} w={w} d={d} h={slab} color={color} {...shared} />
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
  const { w, d, h, color, turn, tone } = props;
  const shared = { turn, tone };
  const seat = Math.min(450, h * 0.58);
  return (
    <>
      <Legs {...props} top={seat - 35} size={32} />
      <Box x={0} y={0} z={seat - 35} w={w} d={d} h={35} color={color} radius={30} {...shared} />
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
  const doors = Math.max(1, Math.round(w / 500));
  const slide = /sliding/i.test(type);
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
        <span
          className={`rm-doors${slide ? " rm-doors-slide" : ""}`}
          style={{ "--doors": slide ? 2 : doors } as CSSProperties}
        >
          {Array.from({ length: slide ? 2 : doors }, (_, index) => (
            <b key={index} data-side={index % 2} />
          ))}
        </span>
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
  const seats = Math.max(2, Math.round((w - arm * 2) / 640));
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
          {...shared}
        />
      ))}
    </>
  );
}

function Table(props: ShapeProps) {
  const { w, d, h, color, turn, tone } = props;
  return (
    <>
      <Legs {...props} top={h - 34} size={55} />
      <Box x={0} y={0} z={h - 34} w={w} d={d} h={34} color={color} turn={turn} tone={tone} />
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
  return (
    <Shape
      w={width}
      d={depth}
      h={height}
      color={frameColor(color)}
      type={productType ?? ""}
      turn={turn}
      tone={{ bad, ghost }}
    />
  );
});
