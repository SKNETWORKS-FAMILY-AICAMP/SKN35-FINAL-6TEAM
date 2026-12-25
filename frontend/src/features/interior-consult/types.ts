/** 가구 상담 화면이 다루는 값. 길이는 모두 mm 정수이고 화면에서만 cm 로 바꿔 보인다. */

export const ROLES = ["bed", "desk", "chair", "wardrobe", "sofa", "table"] as const;
export type Role = (typeof ROLES)[number];

export const ROLE_LABELS: Record<Role, string> = {
  bed: "침대",
  desk: "책상",
  chair: "의자",
  wardrobe: "옷장",
  sofa: "소파",
  table: "테이블",
};

export interface Product {
  sku: string;
  role: Role;
  name: string;
  product_type: string | null;
  color: string;
  price: number;
  width_mm: number | null;
  depth_mm: number | null;
  height_mm: number | null;
  image_url: string | null;
  source_url: string | null;
  /** 가격을 읽은 기준. 판매점이 직접 등록한 가격이면 없다 */
  price_note?: string | null;
  /** 서버가 알려 준 재고. 예시 상품에는 없다 */
  stock?: number | null;
}

export interface Size {
  width: number;
  depth: number;
  height: number;
}

export type Wall = "north" | "east" | "south" | "west";

export const WALLS: readonly Wall[] = ["north", "east", "south", "west"];

export const WALL_LABELS: Record<Wall, string> = {
  north: "위쪽 벽",
  east: "오른쪽 벽",
  south: "아래쪽 벽",
  west: "왼쪽 벽",
};

export interface Opening {
  id: string;
  kind: "door" | "window";
  wall: Wall;
  /** 벽의 왼쪽(세로 벽은 위쪽) 끝에서 문·창까지 */
  offset: number;
  width: number;
  /** 열 때 비워 둘 깊이. 미닫이문과 창은 0 일 수 있다 */
  clear: number;
  /** 창 높이. 문은 쓰지 않는다. 없으면 WINDOW_HEIGHT */
  height?: number;
  /** 바닥에서 창 아래까지. 문은 쓰지 않는다. 없으면 WINDOW_SILL */
  sill?: number;
}

export const WINDOW_HEIGHT = 1200;
export const WINDOW_SILL = 900;

/** 창의 위아래. 방 높이를 넘지 않게 줄인다 */
export function windowSpan(opening: Opening, ceiling: number) {
  const sill = Math.min(Math.max(0, opening.sill ?? WINDOW_SILL), Math.max(0, ceiling - 100));
  const height = Math.min(Math.max(100, opening.height ?? WINDOW_HEIGHT), ceiling - sill);
  return { sill, height };
}

/** 바닥 마감. 그림에만 쓰고 배치 판정과 견적에는 쓰지 않는다 */
export type FloorFinish = "oak" | "light" | "walnut" | "gray";

export const FLOOR_FINISHES: readonly { value: FloorFinish; label: string }[] = [
  { value: "oak", label: "밝은 나무" },
  { value: "light", label: "흰 나무" },
  { value: "walnut", label: "짙은 나무" },
  { value: "gray", label: "회색 타일" },
];

export interface Room extends Size {
  openings: Opening[];
  /** 없으면 밝은 나무 */
  floor?: FloorFinish;
}

/** 90도 단위로 돌린 횟수. 0 이면 등이 위쪽 벽을 보고 앞이 아래를 향한다. */
export type Turn = 0 | 1 | 2 | 3;

export interface Placement extends Size {
  id: string;
  role: Role;
  label: string;
  /** 가구를 감싸는 네모의 왼쪽 위 */
  x: number;
  y: number;
  /** 위에서 볼 때 시계 방향 각도(0~359). 0 이면 등이 위쪽 벽을 보고 앞이 아래를 향한다 */
  angle: number;
  /** 고른 상품이면 SKU, 이미 있는 가구면 null */
  sku: string | null;
  color: string;
  productType: string | null;
}

export interface OwnItem extends Size {
  role: Role;
}

export const won = (value: number) => `${value.toLocaleString("ko-KR")}원`;

/** 1200 → "120", 1255 → "125.5" */
export const cm = (mm: number) => String(Math.round(mm) / 10);

export const sizeText = (item: { width: number; depth: number; height?: number }) =>
  `${cm(item.width)} × ${cm(item.depth)}${item.height ? ` × ${cm(item.height)}` : ""}cm`;
