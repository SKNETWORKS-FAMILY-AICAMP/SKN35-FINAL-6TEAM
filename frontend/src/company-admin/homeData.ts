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

export type NodeKey = "center" | "cs" | "sales" | "stock" | "doc" | "human";
export type PathKey = "plan" | "pass" | "po" | "abuse" | "hold";
export type Tone = "blue" | "red" | "amber" | "green";

export interface Step {
  who: string;
  text: string;
  node?: NodeKey;
  path?: PathKey;
  result: string;
  tone: Tone;
  /** 사람에게 함께 넘기는 단계 */
  toHuman?: string;
}

/** 오늘 실행 상태로 원형 브리핑의 순서를 만든다. 없는 일은 단계도 만들지 않는다. */
export function buildStory(c: RunCounts, abuseOpen: number): Step[] {
  const steps: Step[] = [];
  if (c.today) {
    const passed = c.today - c.todayEscalated - c.failed;
    steps.push({
      who: "센터장",
      node: "center",
      tone: "blue",
      result: `계획 ${c.today}건`,
      text: `오늘 결제 견적 ${c.today}건의 처리 계획을 세우고 판매에 맡겼습니다.`,
    });
    steps.push({
      who: "판매·고객관리",
      path: "plan",
      node: "sales",
      tone: "blue",
      result: `검토 ${c.today}건`,
      text: `${c.today}건이 판매 검토로 넘어갔습니다.`,
    });
    if (c.todayEscalated)
      steps.push({
        who: "판매 → 사람",
        path: "hold",
        node: "human",
        tone: "red",
        result: `확인 ${c.todayEscalated}건`,
        text: `${c.todayEscalated}건은 진행을 멈추고 사람 확인을 기다립니다.`,
      });
    if (c.failed)
      steps.push({
        who: "실패",
        node: "center",
        tone: "red",
        result: `실패 ${c.failed}건`,
        text: `${c.failed}건은 실행에 실패했습니다.`,
      });
    if (passed > 0)
      steps.push({
        who: "판매 → 재고",
        path: "pass",
        node: "stock",
        tone: "blue",
        result: `전달 ${passed}건`,
        text: `${passed}건은 재고 처리로 넘어갔습니다.`,
      });
    if (c.todayWaiting)
      steps.push({
        who: "재고 → 사람",
        path: "po",
        node: "human",
        tone: "amber",
        result: `승인 대기 ${c.todayWaiting}건`,
        text: `${c.todayWaiting}건은 발주 초안을 만들고 승인을 기다립니다.`,
      });
    if (c.completed)
      steps.push({
        who: "재고",
        node: "stock",
        tone: "green",
        result: `완료 ${c.completed}건`,
        text: `${c.completed}건은 처리를 마쳤습니다.`,
      });
    if (c.rejected)
      steps.push({
        who: "사람",
        node: "human",
        tone: "amber",
        result: `반려 ${c.rejected}건`,
        text: `${c.rejected}건은 발주를 반려했습니다.`,
      });
  }
  if (abuseOpen)
    steps.push({
      who: "상담 → 사람",
      path: "abuse",
      node: "cs",
      tone: "red",
      result: `비속어 ${abuseOpen}건`,
      toHuman: `차단 확인 ${abuseOpen}건`,
      text: `비속어 감지 ${abuseOpen}건은 사람이 확인해야 합니다.`,
    });
  return steps;
}
