/**
 * 화면 견본의 공용 틀. 업종별 예시 자료(pcData, interiorData)가 이 모양으로 채운다.
 * 모든 값은 화면 확인용 예시이고 실제 기업·고객·판매가 아니다.
 */
import type { components } from "../../api/pcSchema";
import type {
  ApprovalItem,
  CompanyDocumentDetail,
  CustomerDetail,
  PurchaseOrder,
  QualityRun,
  SalesPolicy,
  SalesSummary,
  StaffInvite,
  StaffMember,
  VoiceSummary,
} from "../contracts";

export type S = components["schemas"];

const NOW = Date.now();
export const ago = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString();
export const id = (n: number) => `${String(n).padStart(8, "0")}-0000-4000-8000-000000000000`;

export interface SessionSeed {
  n: number;
  minutes: number;
  activity: S["ConsultationRow"]["activity"];
  budget: number;
  purposes: string[];
  mode: string | null;
  question: string;
  answer: string;
  channel?: "text" | "voice";
  /** 고객이 남긴 메모. 연락처는 가려서 저장된 모양으로 둔다 */
  note?: string;
  runs: { label: string; team: string; seconds: number; status: string; error?: string }[];
  /** [검사 이름, 판정, 이유] */
  checks: [string, string, string][];
  quote?: {
    status: "DRAFT" | "CONFIRMED";
    /** [분류, 상품 이름, 견적 때 가격, 지금 가격] */
    items: [string, string, number, number | null][];
    /** 견적 합계가 항목 합계와 다를 때만 적는다 */
    total?: number;
  };
  issue?: { kind: string; status: S["IssueRow"]["status"]; reason: string; assignee?: number };
}

export interface StockRow {
  part_id: string;
  name: string;
  stock_quantity: number | null;
}

/** 업종 하나의 예시 서버 상태. 쓰기는 이 객체에서만 바뀐다 */
export interface PreviewStore {
  session: { company_id: number; company_name: string; catalog_item_count?: number };
  /** 재고 경로 이름. PC 는 parts, 가구는 items */
  stockPath: "parts" | "items";
  stock: StockRow[];
  catalogHealth: () => unknown;
  sessions: S["ConsultationDetailOut"][];
  issues: S["IssueRow"][];
  staff: StaffMember[];
  invites: StaffInvite[];
  approvals: ApprovalItem[];
  purchaseOrders: PurchaseOrder[];
  sales: (period: SalesSummary["period"]) => SalesSummary;
  policy: SalesPolicy;
  documents: CompanyDocumentDetail[];
  customers: CustomerDetail[];
  quality: QualityRun[];
  voice: VoiceSummary;
  teamStats: S["TeamStatsOut"]["teams"];
  feedback: S["FeedbackSummaryOut"];
}

export function buildSession(seed: SessionSeed, stock: StockRow[]): S["ConsultationDetailOut"] {
  const sessionId = id(seed.n);
  const start = seed.minutes;
  let clock = start;
  let seq = 0;
  const events: S["EventRow"][] = [];
  const runs: S["RunRow"][] = [];
  seed.runs.forEach((run, index) => {
    const runId = id(seed.n * 100 + index);
    const startedAt = ago(clock);
    const finished = run.status === "running" ? null : ago(clock - run.seconds / 60);
    const push = (
      type: string,
      status: string,
      message: string,
      team: string | null,
      error: Record<string, unknown> | null = null,
      artifact: string | null = null,
    ) =>
      events.push({
        seq: ++seq,
        run_id: runId,
        team,
        type,
        status,
        occurred_at: startedAt,
        message,
        error,
        artifact_kind: artifact,
      });
    push("run.started", "running", run.label, null);
    push("task.started", "running", run.label, run.team);
    if (run.status === "failed") {
      push("task.failed", "failed", run.error ?? "실패", run.team);
      push("run.failed", "failed", run.error ?? "실패", null, {
        retryable: true,
        message: run.error,
      });
    } else if (run.status !== "running") {
      push(
        "task.completed",
        "completed",
        `${run.label} 완료`,
        run.team,
        null,
        run.team === "quotation" ? "quotation" : null,
      );
      push(`run.${run.status}`, run.status, `${run.label} 완료 · 고객 입력 대기`, null);
    }
    runs.push({ run_id: runId, status: run.status, started_at: startedAt, finished_at: finished });
    clock -= Math.max(1, run.seconds / 60 + 1);
  });
  const quotes: S["QuoteSnapshot"][] = seed.quote
    ? [
        {
          quote_id: id(seed.n * 1000),
          version: 1,
          status: seed.quote.status,
          currency: "KRW",
          total_amount:
            seed.quote.total ?? seed.quote.items.reduce((sum, [, , price]) => sum + price, 0),
          created_at: ago(start - 5),
          items: seed.quote.items.map(([category, name, price, current]) => {
            const item = stock.find((row) => row.name === name)!;
            return {
              part_id: Number(item.part_id),
              category,
              part_name_snapshot: name,
              unit_price: price,
              quantity: 1,
              current_price: current,
              current_stock: current === null ? null : item.stock_quantity,
            };
          }),
          validation: {
            status: seed.checks.some(([, verdict]) => verdict === "FAIL")
              ? "FAIL"
              : seed.checks.every(([, verdict]) => verdict === "PASS")
                ? "PASS"
                : "CONDITIONAL",
          },
          fees_applied: false,
          run_id: runs.at(-1)?.run_id ?? id(0),
          recorded_at: ago(start - 5),
        },
      ]
    : [];
  const issues: S["IssueOut"][] = seed.issue
    ? [
        {
          issue_id: seed.n,
          session_id: sessionId,
          kind: seed.issue.kind,
          status: seed.issue.status,
          reason: seed.issue.reason,
          created_at: ago(start - 2),
          assignee_id: seed.issue.assignee ?? null,
        },
      ]
    : [];
  return {
    session_id: sessionId,
    created_at: ago(start),
    last_activity_at: ago(Math.max(0, clock)),
    status: seed.activity === "confirmed" ? "quote_confirmed" : "active",
    activity: seed.activity,
    traffic: "live",
    survey: { mode: seed.mode, budget: seed.budget, purposes: seed.purposes },
    messages: 2,
    last_run_status: runs.at(-1)?.status ?? null,
    open_issues: issues.filter((issue) => issue.status !== "done").length,
    last_quote: quotes[0]
      ? {
          quote_id: quotes[0].quote_id,
          version: 1,
          status: quotes[0].status,
          total_amount: quotes[0].total_amount,
          items: quotes[0].items.length,
        }
      : null,
    missing_events: 0,
    survey_detail: {
      mode: seed.mode,
      budget: seed.budget,
      purposes: seed.purposes,
      problemNote: seed.note ?? "",
    },
    messages_list: [
      {
        message_id: seed.n * 10 + 1,
        author: "customer",
        channel: seed.channel ?? "text",
        content: seed.question,
        created_at: ago(start - 1),
      },
      {
        message_id: seed.n * 10 + 2,
        author: "ai",
        channel: "text",
        content: seed.answer,
        created_at: ago(start - 1.2),
      },
    ],
    runs,
    events,
    quotes,
    validations: seed.checks.map(([check_type, verdict, reason]) => ({
      run_id: runs[0]?.run_id ?? id(0),
      check_type,
      verdict,
      severity: verdict === "PASS" ? "info" : "warn",
      reason,
      quote_id: null,
      created_at: ago(start),
    })),
    issues,
    recorder_gap: false,
  };
}

export function issuesOf(
  sessions: S["ConsultationDetailOut"][],
  staff: StaffMember[],
): S["IssueRow"][] {
  return sessions.flatMap((session) =>
    session.issues.map((issue) => ({
      ...issue,
      assignee_id: issue.assignee_id ?? null,
      assignee_label: staffName(staff, issue.assignee_id ?? null),
      traffic: "live",
    })),
  );
}

export function staffName(staff: StaffMember[], accountId: number | null) {
  return staff.find((member) => member.account_id === accountId)?.name ?? null;
}

/** [상품 이름, 분류, 가격, 확정 견적 하나에 들어간 수, 상담 가운데 이 분류를 원한 비율] */
export type Good = [
  name: string,
  category: string,
  price: number,
  perQuote: number,
  wanted: number,
];

/**
 * 기간별 예시 판매. 하루 확정 수(daily, 마지막이 오늘)를 되풀이해 날짜대로 묶고,
 * 금액과 분류 합계는 모두 같은 상품 수에서 계산한다.
 */
export function buildSales(
  period: SalesSummary["period"],
  daily: number[],
  goods: Good[],
  feedback: S["FeedbackSummaryOut"],
): SalesSummary {
  const today = new Date(NOW);
  const weekday = (today.getDay() + 6) % 7;
  const size = { day: 14, week: 12, month: 6 }[period];
  const dayAt = (back: number) => new Date(NOW - back * 86_400_000);
  const bucketOf = (back: number) => {
    if (period === "day") return back;
    if (period === "week") return Math.floor((back - weekday + 6) / 7);
    const day = dayAt(back);
    return (today.getFullYear() - day.getFullYear()) * 12 + today.getMonth() - day.getMonth();
  };
  const labelOf = (bucket: number) => {
    if (period === "week") return bucket ? `${bucket}주 전` : "이번 주";
    if (period === "month") return `${((today.getMonth() - bucket + 12) % 12) + 1}월`;
    const day = dayAt(bucket);
    return `${day.getMonth() + 1}.${day.getDate()}`;
  };
  const counts = Array.from({ length: size }, () => 0);
  let back = 0;
  for (; bucketOf(back) < size; back += 1)
    counts[size - 1 - bucketOf(back)] += daily[daily.length - 1 - (back % daily.length)];

  const confirmed = counts.reduce((a, b) => a + b, 0);
  const scale = confirmed / feedback.confirmed;
  const consultations = Math.round(feedback.sessions * scale);
  const drafted = Math.round((feedback.confirmed + feedback.quoted_not_confirmed) * scale);
  const handoffs = feedback.issue_kinds.reduce((sum, item) => sum + item.count, 0);
  const sold = goods.map(([name, category, price, perQuote, wanted]) => {
    const quantity = Math.round(perQuote * confirmed);
    return {
      name,
      category,
      quantity,
      amount: quantity * price,
      requested: Math.round(wanted * consultations),
    };
  });
  const amount = sold.reduce((sum, row) => sum + row.amount, 0);
  let counted = 0;
  let spent = 0;
  const series = counts.map((count, i) => {
    counted += count;
    const until =
      i === size - 1 ? amount : Math.round((amount * counted) / confirmed / 1000) * 1000;
    const row = {
      label: labelOf(size - 1 - i),
      count,
      amount: until - spent,
      partial: i === size - 1,
    };
    spent = until;
    return row;
  });
  return {
    period,
    from: ago(60 * 24 * (back - 1)),
    to: ago(0),
    basis: "confirmed_quotes",
    kpis: {
      consultations,
      quotes_drafted: drafted,
      quotes_confirmed: confirmed,
      amount,
      consult_to_quote: drafted / consultations,
      quote_to_confirm: confirmed / drafted,
      handoff_rate: handoffs / feedback.sessions,
      avg_minutes: 6.4,
      ai_cost_per_consult: null,
    },
    series,
    top_items: [...sold]
      .sort((a, b) => b.quantity - a.quantity)
      .slice(0, 5)
      .map(({ name, category, quantity, amount }) => ({ name, category, quantity, amount })),
    by_category: [...sold]
      .sort((a, b) => b.amount - a.amount)
      .map(({ category, amount, quantity, requested }) => ({
        category,
        amount,
        quantity,
        requested,
      })),
  };
}

export interface CustomerSeed {
  label: string;
  consultations: number;
  confirmed: number;
  amount: number;
  status?: CustomerDetail["status"];
  /** 이 고객의 마지막 상담. 시각, 질문, 결과를 여기서 가져온다 */
  last: SessionSeed;
  purpose: string;
  preferences: CustomerDetail["preferences"];
}

function outcomeOf(seed: SessionSeed): CustomerDetail["consult_history"][number]["outcome"] {
  if (seed.activity === "confirmed") return "confirmed";
  if (seed.issue?.kind === "human_requested") return "handoff";
  return seed.activity === "expired" ? "ended" : "open";
}

export function buildCustomers(rows: CustomerSeed[]): CustomerDetail[] {
  return rows.map(({ last, status = "normal", ...row }, index) => {
    const handoff = outcomeOf(last) === "handoff" ? 1 : 0;
    return {
      customer_id: `cu-${index + 1}`,
      label: row.label,
      consultations: row.consultations,
      confirmed_quotes: row.confirmed,
      confirmed_amount: row.amount,
      status,
      last_at: ago(last.minutes),
      joined_at: ago(60 * 24 * (30 + index * 7)),
      preferences: row.preferences,
      consult_history: [
        {
          session_id: id(last.n),
          at: ago(last.minutes),
          purpose: row.purpose,
          outcome: outcomeOf(last),
          request: last.question,
        },
      ],
      open_issues: last.issue ? 1 : 0,
      handoffs: handoff,
      block_history:
        status === "blocked"
          ? [
              {
                at: ago(last.minutes - 5),
                who: "예시 관리자",
                action: "block",
                reason: "상담 중 반복 욕설",
              },
            ]
          : [],
    };
  });
}
