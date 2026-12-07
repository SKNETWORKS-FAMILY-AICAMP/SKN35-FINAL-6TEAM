/** 상담 서버 없이 화면이 스스로 할 수 있는 답. 화면에 있는 값만 말하고 지어내지 않는다. */
import { withObject, withTopic } from "./arrange";
import { type Needs } from "./parseNeeds";
import { quoteOf, type ConsultState } from "./state";
import { cm, ROLE_LABELS, won, type Role } from "./types";

export const GREETING = {
  example:
    "예시 상품으로 둘러보는 가구 상담입니다. 방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 예: 방 300×400, 침대랑 책상 80만 원 안에서",
  live: "방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 가구 고르는 기준이나 배송이 궁금하시면 그대로 물어보세요.",
} as const;

const names = (roles: readonly Role[]) => roles.map((role) => ROLE_LABELS[role]).join(", ");

/** 읽은 조건에서 화면이 실제로 바꿀 것만 남기고, 바꾸지 않는 것은 이유를 적는다 */
export function settle(read: Needs, state: ConsultState): { needs: Needs; notes: string[] } {
  const buying = (role: Role) => state.buy.includes(role);
  const having = (role: Role) => Boolean(state.own[role]);
  const kept = read.add.filter(having);
  const listed = read.add.filter(buying);
  const absent = read.remove.filter((role) => !buying(role) && !having(role));
  const unsized = read.owned.filter((role) => !having(role));
  return {
    needs: {
      ...read,
      add: read.add.filter((role) => !buying(role) && !having(role)),
      remove: read.remove.filter((role) => buying(role) || having(role)),
      owned: read.owned.filter(buying),
    },
    notes: [
      kept.length > 0 &&
        `${withTopic(names(kept))} 이미 있는 가구로 적혀 있어요. 새로 사시려면 방 단계에서 바꿔 주세요.`,
      listed.length > 0 &&
        `${withTopic(names(listed))} 이미 살 가구에 있어요. 가구 단계에서 크기와 가격을 보고 골라 주세요.`,
      absent.length > 0 && `${withTopic(names(absent))} 지금 목록에 없어요.`,
      unsized.length > 0 &&
        `집에 있는 ${withObject(names(unsized))} 방 단계에서 크기와 함께 적어 주시면 같이 놓아 볼게요.`,
    ].filter((note) => note !== false),
  };
}

export function heard(needs: Needs): string | null {
  const parts = [
    needs.room && `방 ${cm(needs.room.width)} × ${cm(needs.room.depth)}cm`,
    needs.budget && `예산 ${won(needs.budget)}`,
    needs.passage && `지나다닐 폭 ${cm(needs.passage)}cm`,
    needs.add.length > 0 && `살 가구 ${names(needs.add)}`,
    needs.remove.length > 0 && `빼는 가구 ${names(needs.remove)}`,
    needs.owned.length > 0 && `사지 않는 가구 ${names(needs.owned)}`,
  ].filter(Boolean);
  return parts.length ? `적어 주신 조건을 칸에 옮겼어요. ${parts.join(" · ")}.` : null;
}

/** 상담 화면에서 고객이 확정한 값만 전달한다. 치수는 mm, 금액은 원 단위다. */
export function screenContext(state: ConsultState) {
  const quote = quoteOf(state);
  return {
    room_mm: state.measured ? [state.room.width, state.room.depth] : null,
    drawing_openings_mm: state.measured
      ? state.room.openings.map(({ kind, wall, offset, width, clear }) => ({
          kind,
          wall,
          offset,
          width,
          clear,
        }))
      : [],
    budget_krw: state.budget,
    owned_mm: state.own,
    wanted: state.buy,
    selected: quote.lines.map(({ role, product }) => ({
      role,
      name: product.name.slice(0, 48),
      price_krw: product.price,
      size_mm: [product.width_mm, product.depth_mm, product.height_mm],
    })),
    subtotal_krw: quote.total,
    missing: quote.missing,
  };
}
