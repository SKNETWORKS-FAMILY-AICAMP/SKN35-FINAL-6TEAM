// 실행 기록 화면의 타입·이름·요약 규칙 (backend/app/admin/work 의 저장 값과 맞춤)
import type { WorkRun } from "./homeData";

export type Tone = "blue" | "amber" | "red" | "green" | "gray";

export interface RunStep {
  step_id: number;
  seq: number;
  role: string;
  kind: string;
  status: string;
  attempt: number;
  input: unknown;
  output: unknown;
  reason: string;
  created_at: string;
}

export interface RunDetail {
  run: WorkRun & { entry: string };
  steps: RunStep[];
  /** 멈춘 견적에서 아직 재고에 없는 상품 */
  unregistered: { part_id: number; name: string; quantity: number }[];
  requests: {
    request_id: number;
    from_role: string;
    to_role: string;
    form_id: string;
    request: unknown;
    response: unknown;
    status: string;
    attempt: number;
  }[];
  tool_runs: {
    tool_run_id: number;
    tool: string;
    params: unknown;
    ok: number;
    result: unknown;
    error: string | null;
  }[];
  outputs: {
    output_id: number;
    kind: string;
    version: number;
    status: string;
    lines: unknown;
    file_name: string;
  }[];
}

export const RUN_STATUS: Record<string, [string, Tone]> = {
  RUNNING: ["처리 중", "blue"],
  WAITING_APPROVAL: ["승인 대기", "amber"],
  ESCALATED: ["사람 확인", "red"],
  COMPLETED: ["완료", "green"],
  REJECTED: ["반려", "gray"],
  FAILED: ["실패", "red"],
};
export const STEP_KIND: Record<string, string> = {
  COLLECT: "모으기",
  DRAFT: "작성",
  REVIEW: "검토",
  ACTION: "조치",
  APPROVAL: "승인",
};
export const STEP_RESULT: Record<string, [string, Tone]> = {
  OK: ["통과", "green"],
  REJECTED: ["반려", "red"],
  ERROR: ["오류", "red"],
  WAITING: ["대기", "amber"],
};
export const FORM_NAME: Record<string, string> = {
  QUOTE_CHECK: "견적 대조",
  STOCK_CHANGE: "재고 차감안",
  STOCK_CHECK: "부족 검사",
  PURCHASE_ORDER: "발주 수량",
};
export const TOOL_NAME: Record<string, string> = {
  read_quote: "견적 조회",
  read_stock: "재고 조회",
  read_parts: "부품 조회",
};
export const OUTPUT_STATUS: Record<string, [string, Tone]> = {
  DRAFT: ["초안", "amber"],
  CONFIRMED: ["확정", "green"],
  REJECTED: ["반려", "gray"],
};

/** 절차 코드를 작업 로그에 보일 우리말로 (2026-12-30: 발주·입고 두 가지를 더함) */
const RUN_TITLE: Record<string, string> = {
  S1: "결제 견적 처리",
  DEMO_STOCK: "시연용 재고 등록",
  STOCK_REGISTER: "재고 등록",
  INBOUND: "입고 서류 처리",
  PURCHASE: "발주 서류 만들기",
};
export const runTitle = (procedure: string) => RUN_TITLE[procedure] ?? procedure;
export const quoteNo = (sourceRef: string) => /^quote:(\d+)$/.exec(sourceRef)?.[1] ?? null;

/** 단계 사유에 들어 있는 폼 이름(QUOTE_CHECK 등)을 사람이 읽는 이름으로 바꾼다 */
export const readable = (reason: string) =>
  // "unregistered: 재고에 …"처럼 앞에 붙은 규칙 코드는 뺀다
  reason
    .replace(/^[a-z_]+: (?=[가-힣])/, "")
    .replace(/QUOTE_CHECK|STOCK_CHANGE|STOCK_CHECK|PURCHASE_ORDER/g, (id) => FORM_NAME[id] ?? id);

/** '12', '#12', '견적 76번', '실행 8' 처럼 적은 번호를 실행 번호나 견적 번호로 찾는다 */
export function matchRun(run: WorkRun, query: string): boolean {
  const text = query.replace(/실행|견적|[#번\s]/g, "");
  return !text || String(run.run_id) === text || quoteNo(run.source_ref) === text;
}

export function runSummary(status: string, steps: Pick<RunStep, "status" | "reason">[]): string {
  const bad = [...steps].reverse().find((s) => s.status === "REJECTED" || s.status === "ERROR");
  if (status === "ESCALATED")
    return `멈춘 이유: ${readable(bad?.reason || "단계 기록에서 확인해 주세요.")}`;
  if (status === "FAILED")
    return `실패한 이유: ${readable(bad?.reason || "단계 기록에서 확인해 주세요.")}`;
  if (status === "WAITING_APPROVAL") return "발주 초안을 만들고 관리자의 승인을 기다립니다.";
  if (status === "REJECTED") return "관리자가 반려했습니다.";
  const last = [...steps].reverse().find((s) => s.reason);
  return last ? `마지막 기록: ${readable(last.reason)}` : "처리를 마쳤습니다.";
}
