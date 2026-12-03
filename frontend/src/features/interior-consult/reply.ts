/** 상담 서버 없이 화면이 스스로 할 수 있는 답. 화면에 있는 값만 말하고 지어내지 않는다. */
import type { Verdict } from "./arrange";
import type { Needs } from "./parseNeeds";
import { quoteOf, type ConsultState } from "./state";
import { cm, ROLE_LABELS, won } from "./types";

export const GREETING = {
  example:
    "예시 상품으로 둘러보는 가구 상담입니다. 방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 예: 방 300×400, 침대랑 책상 80만 원 안에서",
  live: "방 크기와 예산, 살 가구를 적어 주시면 칸에 옮겨 드려요. 가구 고르는 기준이나 배송이 궁금하시면 그대로 물어보세요.",
} as const;

const names = (roles: readonly (keyof typeof ROLE_LABELS)[]) =>
  roles.map((role) => ROLE_LABELS[role]).join(", ");

export function heard(needs: Needs): string | null {
  const parts = [
    needs.room && `방 ${cm(needs.room.width)} × ${cm(needs.room.depth)}cm`,
    needs.budget && `예산 ${won(needs.budget)}`,
    needs.passage && `지나다닐 폭 ${cm(needs.passage)}cm`,
    needs.add.length > 0 && `살 가구 ${names(needs.add)}`,
    needs.remove.length > 0 && `빼는 가구 ${names(needs.remove)}`,
  ].filter(Boolean);
  return parts.length ? `적어 주신 조건을 칸에 옮겼어요. ${parts.join(" · ")}` : null;
}

/** 다음에 무엇을 하면 되는지 한 문장 */
export function nextHint(state: ConsultState): string {
  if (!state.measured) return "방의 가로와 세로를 알려 주시면 그 크기로 방을 그려 드려요.";
  if (!state.buy.length)
    return "어떤 가구를 사실 건가요? 침대, 책상, 의자, 옷장, 소파, 테이블을 찾아 드려요.";
  const quote = quoteOf(state);
  if (quote.missing.length) return `${names(quote.missing)} 후보를 보고 골라 주세요.`;
  return `고르신 가구는 모두 ${won(quote.total)}이에요. 배치를 확인하고 견적을 봐 주세요.`;
}

const asksLayout = /배치|놓|들어가|들어갈|겹|막|통로|길|자리/;
const asksPrice = /얼마|가격|합계|총|견적|예산/;
/** 판매점이 정하는 일. 화면에 있는 값으로 답하지 않는다 */
const asksShop = /배송|설치|조립|반품|교환|환불|취소|주문|결제|보증/;

/** 조건이 없는 질문에 화면의 값으로 답할 수 있으면 답한다 */
export function answerFromScreen(
  text: string,
  state: ConsultState,
  verdict: Verdict,
): string | null {
  if (asksShop.test(text)) return null;
  const quote = quoteOf(state);
  if (asksPrice.test(text) && quote.lines.length) {
    const left =
      quote.left === null
        ? ""
        : quote.left >= 0
          ? ` 예산에서 ${won(quote.left)} 남아요.`
          : ` 예산보다 ${won(-quote.left)} 많아요.`;
    return `지금 고르신 ${quote.lines.length}개는 모두 ${won(quote.total)}이에요.${left} 배송비와 설치비는 들어 있지 않아요.`;
  }
  if (asksLayout.test(text) && state.items.length) {
    if (!verdict.blocked)
      return "지금 배치에는 걸리는 곳이 없어요. 배치 단계에서 끌어 옮겨 보실 수 있어요.";
    return `지금 배치에서 걸리는 곳이에요. ${verdict.issues.map((issue) => issue.text).join(" ")}`;
  }
  return null;
}

export const NO_MATERIAL =
  "예시 화면은 상담 자료를 찾아 답하지 않아요. 방 크기, 예산, 살 가구를 적어 주시면 칸에 옮기고, 지금 배치와 금액은 답해 드려요.";
