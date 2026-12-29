// 처리 이력(2026-12-23 사용자 결정): 결정은 센터장 화면에서 하고, 여기서는 지난 기록과 누락된 일을 찾아 센터장에게 보낸다.
import type { PageProps } from "./AdminApp";
import { adminStorefront } from "./api";
import { approvalCase, type Case } from "./centerCases";
import { kstDay, type DeptKey } from "./homeData";
import { AGENT_ACTION, PO_STATUS, type ApprovalItem, type ApprovalKind } from "./ledger";
import type { Tone } from "./runData";
import type { Priority } from "./types";

export type HistoryKind = "ticket" | ApprovalKind;

export interface HistoryItem extends Omit<ApprovalItem, "kind" | "at"> {
  kind: HistoryKind;
  created_at: string;
  /** 처리한 때와 처리한 사람. 기록이 없으면 null */
  decided_at: string | null;
  decided_by: string | null;
  note: string;
  ticket_id?: number;
  title?: string;
  priority?: Priority;
  assignee_name?: string | null;
  // 센터장에게 보냈을 때만: 처음 요청과 부서별 작업
  request?: string;
  story?: { dept: DeptKey | "center" | null; who: string; text: string; at: string | null }[];
}

export type HistoryState = "done" | "missed" | "waiting";

export const KIND_LABEL: Record<HistoryKind, string> = {
  ticket: "이슈",
  po: "발주",
  hold: "보류",
  block: "고객 차단",
  agent: "이용 정지",
};

/** 누락 = 오늘 이전에 들어왔는데 아직 처리하지 않은 것 */
export function stateOf(item: HistoryItem, today: string): HistoryState {
  if (!item.open) return "done";
  return kstDay(item.created_at) < today ? "missed" : "waiting";
}

/** 게시판에서 이 기록이 놓이는 날: 처리한 날, 처리 전이면 들어온 날. 처리한 때를 모르면 null */
export function dayOf(item: HistoryItem): string | null {
  const at = item.open ? item.created_at : item.decided_at;
  return at && kstDay(at);
}

export function nameOf(item: HistoryItem): Pick<Case, "who" | "problem"> {
  if (item.kind === "ticket")
    return {
      who: item.customer ? `${item.customer}님` : `이슈 ${item.ticket_id}번`,
      problem: item.title ?? "",
    };
  if (item.kind === "agent" && item.action !== "TEMPORARY_SUSPENSION")
    return {
      who: item.customer ? `${item.customer}님` : "자동 점검",
      problem: `${AGENT_ACTION[item.action ?? ""] ?? item.action} 확인`,
    };
  return approvalCase({ ...item, kind: item.kind, at: item.created_at });
}

export function resultOf(item: HistoryItem, today: string): { text: string; tone: Tone } {
  if (item.open)
    return stateOf(item, today) === "missed"
      ? { text: "누락", tone: "red" }
      : { text: "처리 전", tone: "amber" };
  if (item.kind === "ticket") return { text: "이슈 완료", tone: "green" };
  if (item.kind === "po") {
    const [text, tone] = PO_STATUS[item.status] ?? [item.status, "gray" as const];
    return { text: `발주 ${text}`, tone };
  }
  if (item.kind === "hold")
    return item.status === "WAITING_APPROVAL"
      ? { text: "발주 승인으로 넘어감", tone: "blue" }
      : item.status === "REJECTED"
        ? { text: "발주 반려", tone: "gray" }
        : { text: "재고 반영 완료", tone: "green" };
  if (item.status === "BLOCKED") return { text: "차단함", tone: "red" };
  if (item.status === "DISMISSED") return { text: "감지 해제", tone: "gray" };
  if (item.status === "APPROVED")
    return { text: item.action === "TEMPORARY_SUSPENSION" ? "정지함" : "승인", tone: "green" };
  return { text: item.status === "REJECTED" ? "반려함" : "취소됨", tone: "gray" };
}

/** 이미 처리한 기록을 다시 보거나 바꿀 수 있는 화면 */
export function placeOf(
  item: HistoryItem,
): { label: string; page: Parameters<PageProps["go"]>[0]; query: string } | null {
  if (item.kind === "po")
    return { label: "발주서 보기", page: "orders", query: `?run=${item.run_id}` };
  if (item.kind === "hold" && item.quote_id)
    return { label: "견적 보기", page: "quotes", query: `?quote=${item.quote_id}` };
  if (item.kind === "block")
    return { label: "고객 정보 보기", page: "customers", query: `?customer=${item.user_id}` };
  if (item.kind === "agent")
    return { label: "처리 이력에서 보기", page: "approve", query: `?key=${item.key}` };
  return null;
}

// ── 담기와 센터장에게 보내기. 고객 이름은 저장하지 않고 기록 번호만 둔다
export const BASKET_MAX = 20;
const BASKET = `adm-history-basket:${adminStorefront}`;
const OUTBOX = `adm-center-outbox:${adminStorefront}`;

export interface Parcel {
  keys: string[];
  note: string;
  /** 다른 업무 화면의 '센터장에서 결정하기': 정리 없이 바로 그 건을 연다 */
  direct: boolean;
}

function read<T>(name: string, fallback: T): T {
  try {
    return (JSON.parse(window.sessionStorage.getItem(name) ?? "null") as T | null) ?? fallback;
  } catch {
    return fallback;
  }
}
function write(name: string, value: unknown) {
  try {
    window.sessionStorage.setItem(name, JSON.stringify(value));
  } catch {
    // 저장소를 못 쓰면 화면을 옮길 때 담은 기록이 사라진다
  }
}

export const readBasket = () => read<string[]>(BASKET, []);
export const saveBasket = (keys: string[]) => write(BASKET, keys);

export function sendToCenter(go: PageProps["go"], keys: string[], note = "") {
  write(OUTBOX, { keys, note, direct: false } satisfies Parcel);
  go("center");
}
export function decideInCenter(go: PageProps["go"], key: string) {
  write(OUTBOX, { keys: [key], note: "", direct: true } satisfies Parcel);
  go("center");
}
/** 센터장 화면이 열릴 때 한 번만 꺼낸다 */
export function takeParcel(): Parcel | null {
  const parcel = read<Parcel | null>(OUTBOX, null);
  write(OUTBOX, null);
  return parcel?.keys.length ? parcel : null;
}
