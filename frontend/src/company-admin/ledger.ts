// 처리 이력·결제 견적·재고 현황·발주서·고객 피드백 화면의 데이터 계층.
// 서버 호출은 이 파일의 함수로만 한다. 팀 API(/api/pc-admin 등)로 바꿀 때 이 파일만 고치면 되게 모아 둔다.
// 읽기는 /api/admin/work/* (backend/app/admin/work/views.py), 결정·재처리는 기존 API를 그대로 쓴다.
import type { HistoryItem } from "./history";
import { api } from "./api";
import type { Tone } from "./runData";
import type { Quote } from "./types";
import { PART } from "./format";

export interface Payment extends Quote {
  user_id: number;
  session_id: string | null;
}

export interface LedgerQuote {
  quote_id: number;
  user_id: number;
  customer: string;
  paid_at: string;
  total_amount: number;
  items_total: number;
  item_count: number;
  run: { run_id: number; status: string } | null;
}

export interface LedgerQuoteDetail {
  quote_id: number;
  user_id: number;
  customer: string;
  paid_at: string;
  total_amount: number;
  items_total: number;
  items: {
    part_id: number;
    name: string;
    category: string | null;
    quantity: number;
    unit_price: number;
    stocked: boolean;
  }[];
  run: { run_id: number; status: string; updated_at: string } | null;
  steps: { seq: number; role: string; kind: string; status: string; reason: string }[];
  outputs: { output_id: number; status: string }[];
}

export interface LedgerStock {
  part_id: number;
  name: string;
  category: string | null;
  /** 아래 넷은 팀 parts 표에서 그대로 읽는다. 시연 DB는 비어 있을 수 있다 */
  brand: string | null;
  model_number: string | null;
  current_price: number | null;
  image_url: string | null;
  /** 어드민에서 판매를 멈춘 상품 (팀 parts 는 읽기만 하므로 어드민 표에 표시한다) */
  paused: boolean;
  safety_stock: number;
  order_qty: number;
  on_hand: number;
  /** 부족한 부품만: 가장 최근 발주서 상태 */
  po_status: string | null;
}

export interface LedgerMove {
  move_id: number;
  delta: number;
  reason: string;
  source_ref: string;
  run_id: number | null;
  created_at: string;
  balance: number;
  quote_id: number | null;
}

export interface OrderLine {
  part_id: number;
  name: string;
  quantity: number;
  unit_price: number | null;
  amount: number | null;
  reference_price: number | null;
  safety_stock: number | null;
  order_qty: number | null;
}

export interface LedgerOrder {
  output_id: number;
  run_id: number;
  version: number;
  status: string;
  created_at: string;
  file_name: string;
  lines: OrderLine[];
  quote_id: number | null;
  run_status: string;
}

export type ApprovalKind = "po" | "hold" | "block" | "agent";

export interface ApprovalItem {
  key: string;
  kind: ApprovalKind;
  open: boolean;
  status: string;
  at: string;
  run_id?: number;
  quote_id?: number | null;
  lines?: OrderLine[];
  flag_id?: number;
  user_id?: number;
  customer?: string;
  consultation_id?: number | null;
  matched_text?: string;
  flag_kind?: string;
  requested_by_name?: string | null;
  // kind "agent": 5역할 에이전트 승인 건(/api/admin/agent)
  approval_id?: number;
  action?: string;
  role?: string;
  terminated_consultations?: number | null;
}

export const ledger = {
  payments: (search: string, today: boolean, offset: number, limit: number) => {
    const query = new URLSearchParams({
      view: "payments",
      search,
      today: String(today),
      offset: String(offset),
      limit: String(limit),
    });
    return api.get<{ payments: Payment[]; has_more: boolean }>(`/api/admin/work/quotes?${query}`);
  },
  quotes: () => api.get<LedgerQuote[]>("/api/admin/work/quotes"),
  quote: (id: number) => api.get<LedgerQuoteDetail>(`/api/admin/work/quotes/${id}`),
  stock: () => api.get<LedgerStock[]>("/api/admin/work/stock"),
  moves: (partId: number) => api.get<LedgerMove[]>(`/api/admin/work/stock/${partId}/moves`),
  orders: () => api.get<LedgerOrder[]>("/api/admin/work/orders"),
  approvals: () => api.get<ApprovalItem[]>("/api/admin/work/approvals"),
  history: () => api.get<HistoryItem[]>("/api/admin/work/history"),
  agentDecide: (approvalId: number, approve: boolean, minutes: number | null) =>
    api.post(`/api/admin/agent/approvals/${approvalId}`, {
      approve,
      duration_minutes: minutes,
    }),
  // 쓰기는 기존 API 그대로
  decide: (runId: number, approve: boolean, note: string) =>
    api.post(`/api/admin/work/runs/${runId}/decision`, { approve, note }),
  reprocess: (quoteId: number) =>
    api.post<{ run_id: number; status: string }>("/api/admin/work/s1", { quote_id: quoteId }),
  /** 고른 상품 여럿의 안전재고·발주 단위를 한 번에 고친다 (2026-12-30) */
  bulkStock: (part_ids: number[], safety_stock: number, order_qty: number) =>
    api.post("/api/admin/work/stock/bulk", { part_ids, safety_stock, order_qty }),
  /** 확정된 발주서 품목을 입고로 찍는다 (2026-12-30) */
  receiveStock: (run_id: number, lines: { part_id: number; quantity: number }[]) =>
    api.post<{ run_id: number; received: number }>("/api/admin/work/stock/receive", {
      run_id,
      lines,
    }),
  /** 입고를 반려해 발주서를 다시 서류 확인으로 돌려보낸다 (2026-12-30) */
  rejectOrder: (run_id: number, reason = "") =>
    api.post<{ run_id: number; status: string }>("/api/admin/work/stock/reject", {
      run_id,
      reason,
    }),
  /** 어드민 재고 관리에서 뺀다. 팀 상품 자료는 그대로 (2026-12-30) */
  unregisterStock: (partId: number) => api.del(`/api/admin/work/stock/${partId}`),
  /** 고른 상품 여럿의 판매를 멈추거나 다시 연다 (2026-12-30) */
  pauseStock: (part_ids: number[], paused: boolean) =>
    api.post("/api/admin/work/stock/pause", { part_ids, paused }),
  registerStock: (item: {
    part_id: number;
    initial: number;
    safety_stock: number;
    order_qty: number;
  }) => api.post("/api/admin/work/stock/register", item),
  block: (userId: number, reason: string) =>
    api.post(`/api/admin/customers/${userId}/block`, { reason }),
  requestBlock: (userId: number, reason: string) =>
    api.post(`/api/admin/customers/${userId}/block-request`, { reason }),
  dismiss: (flagId: number) => api.post(`/api/admin/abuse-flags/${flagId}/dismiss`),
};

// ---- 표시 규칙 ----

export const PO_STATUS: Record<string, [string, Tone]> = {
  DRAFT: ["승인 대기", "amber"],
  CONFIRMED: ["확정", "green"],
  REJECTED: ["반려", "gray"],
};

export type QuoteKey = "NONE" | "RUNNING" | "WAIT" | "HOLD" | "DONE" | "REJECT" | "FAIL";
export const QUOTE_STATE: Record<QuoteKey, [string, Tone]> = {
  NONE: ["처리 전", "gray"],
  RUNNING: ["처리 중", "blue"],
  WAIT: ["승인 대기", "amber"],
  HOLD: ["보류 · 사람 확인", "red"],
  DONE: ["완료", "green"],
  REJECT: ["발주 반려", "gray"],
  FAIL: ["실패", "red"],
};

export function quoteKey(run: { status: string } | null): QuoteKey {
  if (!run) return "NONE";
  switch (run.status) {
    case "WAITING_APPROVAL":
      return "WAIT";
    case "ESCALATED":
      return "HOLD";
    case "COMPLETED":
      return "DONE";
    case "REJECTED":
      return "REJECT";
    case "FAILED":
      return "FAIL";
    default:
      return "RUNNING";
  }
}

export type StockKey = "OK" | "SHORT" | "WAIT";
export interface StockState {
  key: StockKey;
  text: string;
  tone: Tone;
}

/** 재고 상태: 부족하면 가장 최근 발주서 상태까지 같이 보여 준다 */
export function stockState(
  item: Pick<LedgerStock, "on_hand" | "safety_stock" | "po_status">,
): StockState {
  if (item.on_hand >= item.safety_stock) return { key: "OK", text: "정상", tone: "green" };
  if (item.po_status === "DRAFT")
    return { key: "WAIT", text: "부족 · 발주 승인 대기", tone: "amber" };
  if (item.po_status === "CONFIRMED")
    return { key: "SHORT", text: "부족 · 발주 확정(입고 전)", tone: "blue" };
  if (item.po_status === "REJECTED") return { key: "SHORT", text: "부족 · 발주 반려", tone: "red" };
  return { key: "SHORT", text: "부족", tone: "red" };
}

/** 발주 수량 = max(발주 단위, 안전재고 − 현재고) (backend work/forms.py 와 같은 규칙) */
export const orderQty = (item: Pick<LedgerStock, "on_hand" | "safety_stock" | "order_qty">) =>
  Math.max(item.order_qty, item.safety_stock - item.on_hand);

/** 막대 길이 기준. 시안처럼 최대 10칸에 맞추되, 그보다 많이 가진 부품은 가장 큰 값에 맞춘다 */
export const levelWidth = (value: number, max: number) =>
  Math.min(100, (value / Math.max(10, max)) * 100);

// 5역할 에이전트가 사람에게 올리는 일의 이름(agent_runtime 승인 종류)
export const AGENT_ACTION: Record<string, string> = {
  TEMPORARY_SUSPENSION: "고객 이용 정지",
  APPEAL_REVIEW: "정지 재검토",
  PURCHASE_ORDER: "발주 초안",
  PAPER_VALUES: "서류 값",
  DOCUMENT_REVIEW: "문서",
  CLAIM_DECISION: "환불·반품",
  NEW_PRODUCT_TARGET: "신상품 목표",
};

export function approvalTitle(item: ApprovalItem): string {
  if (item.kind === "po") {
    const lines = item.lines ?? [];
    return lines.length === 1
      ? `${lines[0].name} ${lines[0].quantity}개 발주`
      : `${PART} ${lines.length}종 발주`;
  }
  if (item.kind === "hold") return `견적 ${item.quote_id ?? "?"}번 처리 멈춤`;
  if (item.kind === "agent")
    return item.action === "TEMPORARY_SUSPENSION"
      ? `고객 ${item.customer ?? "?"} 이용 정지 여부`
      : `${AGENT_ACTION[item.action ?? ""] ?? item.action} 확인`;
  return `${item.customer} 차단 여부`;
}

// 승인할 일의 처리 순서: 결제까지 끝난 견적이 멈춘 것 → 고객 확인 → 발주. 같은 종류는 오래된 것부터.
const APPROVAL_ORDER: ApprovalKind[] = ["hold", "agent", "block", "po"];
export const inOrder = (items: ApprovalItem[]) =>
  [...items].sort(
    (a, b) =>
      APPROVAL_ORDER.indexOf(a.kind) - APPROVAL_ORDER.indexOf(b.kind) || a.at.localeCompare(b.at),
  );
