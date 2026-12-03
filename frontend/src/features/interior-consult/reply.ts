/** 상담 서버 없이 화면이 스스로 할 수 있는 답. 화면에 있는 값만 말하고 지어내지 않는다. */
import { passText, withObject, withTopic, type Verdict } from "./arrange";
import { mentionedRoles, type Needs } from "./parseNeeds";
import { quoteOf, type ConsultState } from "./state";
import { cm, ROLE_LABELS, sizeText, won, type Role } from "./types";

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

/** 다음에 무엇을 하면 되는지 한 문장 */
export function nextHint(state: ConsultState): string {
  if (!state.measured) return "방의 가로와 세로를 알려 주시면 그 크기로 방을 그려 드려요.";
  if (!state.buy.length)
    return "어떤 가구를 사실 건가요? 침대, 책상, 의자, 옷장, 소파, 테이블을 찾아 드려요.";
  const quote = quoteOf(state);
  if (quote.missing.length) return `${names(quote.missing)} 후보를 보고 골라 주세요.`;
  return `고르신 가구는 모두 ${won(quote.total)}이에요. 배치를 확인하고 견적을 봐 주세요.`;
}

/** 판매점이 정하는 일. 화면에 있는 값으로 답하지 않는다 */
const asksShop = /배송|설치|조립|반품|교환|환불|취소|주문|결제|보증/;
/** 어떻게 하면 좋은지 묻는 말. 화면의 값이 아니라 상담 자료가 답할 일이다 */
const asksAdvice =
  /면\s*(?:좋|되|돼|안)|[아어해놔둬]도\s*(?:되|돼|괜찮)|어디|얼마나|추천|기준|방법|어떤|왜/;
const asksPrice = /얼마|가격|합계|총액|총\s|견적|예산/;
const asksSize = /길이|폭|너비|높이|깊이|크기|사이즈/;
/** 가구가 아니라 빈 곳의 크기를 묻는 말 */
const asksGap = /통로|공간|거리|간격|사이(?!즈)|[앞옆뒤]/;
const asksLayout =
  /걸리는|걸려|막히|막혀|막힌|막는|겹치|겹쳐|들어가|지나갈\s*수|배치.*(?:괜찮|맞|문제|확인)/;

function priceAnswer(state: ConsultState, roles: Role[]): string | null {
  const quote = quoteOf(state);
  if (!quote.lines.length) return null;
  if (roles.length) {
    const lines = quote.lines.filter((line) => roles.includes(line.role));
    if (lines.length < roles.length) return null;
    const each = lines.map((line) => `${ROLE_LABELS[line.role]} ${won(line.product.price)}`);
    return `고르신 가구 가격은 ${each.join(", ")}이에요. 모두 합치면 ${won(quote.total)}이고, 배송비와 설치비는 들어 있지 않아요.`;
  }
  const left =
    quote.left === null
      ? ""
      : quote.left >= 0
        ? ` 예산에서 ${won(quote.left)} 남아요.`
        : ` 예산보다 ${won(-quote.left)} 많아요.`;
  return `지금 고르신 ${quote.lines.length}개는 모두 ${won(quote.total)}이에요.${left} 배송비와 설치비는 들어 있지 않아요.`;
}

/** 조건이 없는 질문에 화면의 값으로 답할 수 있으면 답한다 */
export function answerFromScreen(
  text: string,
  state: ConsultState,
  verdict: Verdict,
): string | null {
  if (asksShop.test(text) || asksAdvice.test(text)) return null;
  const roles = mentionedRoles(text);
  const placed = state.items.filter((item) => roles.includes(item.role));
  if (asksGap.test(text) && !asksLayout.test(text)) return null;
  if (asksSize.test(text)) {
    if (!placed.length || placed.length < roles.length) return null;
    return `지금 방에 놓은 크기는 ${placed.map((item) => `${item.label} ${sizeText(item)}`).join(", ")}예요. 너비, 깊이, 높이 순서입니다.`;
  }
  if (asksPrice.test(text)) return priceAnswer(state, roles);
  if (asksLayout.test(text) && state.items.length && placed.length === roles.length) {
    if (!verdict.blocked)
      return `지금 배치에는 걸리는 곳이 없어요. ${passText(verdict, state.rules)}`;
    return `지금 배치에서 걸리는 곳이에요. ${verdict.issues.map((issue) => issue.text).join(" ")}`;
  }
  return null;
}

export const NO_MATERIAL =
  "예시 화면은 상담 자료를 찾아 답하지 않아요. 방 크기, 예산, 살 가구를 적어 주시면 칸에 옮기고, 지금 배치와 금액은 답해 드려요.";
