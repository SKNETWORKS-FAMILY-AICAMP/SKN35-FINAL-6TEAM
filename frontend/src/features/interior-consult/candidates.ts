/** 후보 목록: 이 방에 들어가는지 재고, 고르기 쉬운 순서로 늘어놓는다. */
import { hasSpot, swingsOpen } from "./arrange";
import { countOf, productPlacement, type ConsultState } from "./state";
import type { Product } from "./types";

export type Fit = "fits" | "blocked" | "tall" | "unknown";

export interface Candidate {
  product: Product;
  fit: Fit;
}

export const SORTS = {
  fit: "들어가는 것 먼저",
  price: "낮은 가격부터",
  small: "작은 것부터",
} as const;
export type Sort = keyof typeof SORTS;

const area = (product: Product) =>
  product.width_mm && product.depth_mm ? product.width_mm * product.depth_mm : Infinity;

/** 지금 놓인 다른 가구는 그대로 두고 빈 자리가 있는지 본다. 크기와 문 여는 방식이 같으면 한 번만 잰다 */
export function measureFit(state: ConsultState, products: Product[]): Candidate[] {
  const seen = new Map<string, Fit>();
  return products.map((product) => {
    const item = productPlacement(product);
    if (!item) return { product, fit: "unknown" };
    const key = `${item.width}x${item.depth}x${item.height}:${swingsOpen(item)}`;
    let fit = seen.get(key);
    if (!fit) {
      const others = state.items.filter((other) => other.role !== item.role);
      fit =
        item.height > state.room.height
          ? "tall"
          : hasSpot(state.room, others, item, state.rules)
            ? "fits"
            : "blocked";
      seen.set(key, fit);
    }
    return { product, fit };
  });
}

const FIT_ORDER: Record<Fit, number> = { fits: 0, unknown: 1, blocked: 2, tall: 3 };

export function sortCandidates(candidates: Candidate[], sort: Sort): Candidate[] {
  const byPrice = (a: Candidate, b: Candidate) =>
    a.product.price - b.product.price || a.product.sku.localeCompare(b.product.sku);
  return [...candidates].sort((a, b) => {
    if (sort === "price") return byPrice(a, b);
    if (sort === "small") return area(a.product) - area(b.product) || byPrice(a, b);
    return FIT_ORDER[a.fit] - FIT_ORDER[b.fit] || byPrice(a, b);
  });
}

/** 이 종류에 쓸 수 있는 돈. 다른 종류로 고른 가격(× 개수)을 뺀 나머지 */
export function roomInBudget(state: ConsultState, product: Product): number | null {
  if (state.budget === null) return null;
  const others = Object.values(state.picks).reduce(
    (sum, item) => sum + (item.role === product.role ? 0 : item.price * countOf(state, item.role)),
    0,
  );
  return state.budget - others;
}

/** 이 상품을 정한 개수만큼 살 때 드는 돈 */
export const costOf = (state: ConsultState, product: Product) =>
  product.price * countOf(state, product.role);
