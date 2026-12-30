// 기업 홈·센터장 화면에서 쓰는 계산. 숫자는 실행 기록(admin_work_runs)과 대시보드 응답에서만 만든다.
export type RunStatus =
  "RUNNING" | "WAITING_APPROVAL" | "ESCALATED" | "COMPLETED" | "REJECTED" | "FAILED";

export interface WorkRun {
  run_id: number;
  procedure: string;
  source_ref: string;
  status: RunStatus;
  created_at: string;
  updated_at: string;
}

/** 한국 시각 기준 날짜(YYYY-MM-DD) */
export const kstDay = (at: Date | string) =>
  new Date(new Date(at).getTime() + 9 * 3600_000).toISOString().slice(0, 10);

export interface RunCounts {
  /** 아직 사람이 봐야 하는 것은 날짜와 상관없이 센다 */
  waiting: number;
  escalated: number;
  /** 아래는 오늘 만든 결제 견적 처리 실행만 */
  today: number;
  todayWaiting: number;
  todayEscalated: number;
  completed: number;
  failed: number;
  rejected: number;
}

export function countRuns(runs: WorkRun[], now: Date = new Date()): RunCounts {
  const sales = runs.filter((r) => r.procedure === "S1");
  const day = kstDay(now);
  const today = sales.filter((r) => kstDay(r.created_at) === day);
  const of = (list: WorkRun[], status: RunStatus) => list.filter((r) => r.status === status).length;
  return {
    waiting: of(sales, "WAITING_APPROVAL"),
    escalated: of(sales, "ESCALATED"),
    today: today.length,
    todayWaiting: of(today, "WAITING_APPROVAL"),
    todayEscalated: of(today, "ESCALATED"),
    completed: of(today, "COMPLETED"),
    failed: of(today, "FAILED"),
    rejected: of(today, "REJECTED"),
  };
}

export type DeptKey = "cs" | "sales" | "stock" | "doc";
export type NodeKey = "center" | DeptKey;
/** 화살표: 센터장→부서(down) · 부서→센터장(up) · 부서→부서 */
export type FlowKey = `down:${DeptKey}` | `up:${DeptKey}` | "cs>sales" | "sales>stock";
export type Tone = "blue" | "red" | "amber" | "green";

export interface Step {
  who: string;
  text: string;
  node: NodeKey;
  flows: FlowKey[];
  result: string;
  tone: Tone;
  /** 관리자 결정이 나야 다음으로 간다 */
  wait?: boolean;
}

export const DEPT_KEYS: DeptKey[] = ["cs", "sales", "stock", "doc"];
// 왼쪽 메뉴의 묶음 이름과 같게 둔다 (2026-12-30 사용자 지시)
export const DEPT_NAME: Record<DeptKey, string> = {
  cs: "상담·고객관리",
  sales: "판매 관리",
  stock: "재고 관리",
  doc: "운영 관리",
};
