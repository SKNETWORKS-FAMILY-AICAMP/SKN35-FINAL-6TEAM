/**
 * 관리자 화면이 기대하는 응답 모양.
 *
 * 서버에 아직 없는 기능(승인함, 발주서, 판매 통계, 정책, 문서, 직원, 고객, 품질)은 이 모양을
 * 제안 계약으로 두고 화면을 먼저 만든다. 서버가 생기면 OpenAPI 계약(pcSchema)으로 옮기고
 * 이 파일의 해당 타입을 지운다. 경로는 모두 `/api/{pc|interior}-admin` 아래다.
 */

export type Actor = "ai" | "rule" | "tool" | "human";

export interface HistoryLine {
  at: string;
  actor: Actor;
  who: string;
  text: string;
}

/* ── 승인함: GET /approvals, POST /approvals/{id}/decision ─────────────── */

export type ApprovalKind =
  | "purchase_order"
  | "quote_mismatch"
  | "customer_block"
  | "policy_exception"
  | "unverifiable_combo";

export interface ApprovalItem {
  approval_id: string;
  kind: ApprovalKind;
  status: "pending" | "approved" | "rejected" | "reprocess_requested";
  title: string;
  /** 왜 사람에게 왔는가 */
  reason: string;
  requested_by: { actor: Actor; label: string };
  related: {
    session_id?: string | null;
    quote_id?: string | null;
    run_id?: string | null;
    customer?: string | null;
    item?: string | null;
  };
  /** AI·규칙이 내놓은 결과 */
  system_result: string;
  evidence: { label: string; value: string; source?: string | null }[];
  /** 승인하지 않고 두면 어떻게 되나 */
  if_waiting: string;
  outcomes: Partial<Record<ApprovalDecision, string>>;
  actions: ApprovalDecision[];
  /** 반려·차단처럼 사유가 꼭 필요한 결정 */
  reason_required_for: ApprovalDecision[];
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
  memo: string | null;
  history: HistoryLine[];
  version: number;
}

export type ApprovalDecision = "approve" | "reject" | "reprocess";

export interface ApprovalDecisionIn {
  decision: ApprovalDecision;
  memo: string;
  /** 다른 관리자가 먼저 처리했으면 409 */
  expected_version: number;
}

/* ── 발주서: GET /purchase-orders ─────────────────────────────────────── */

export interface PurchaseOrder {
  po_id: string;
  number: string;
  version: number;
  status: "draft" | "approved" | "rejected";
  /** 승인, 외부 발송, 입고는 서로 다른 상태다 */
  sent: boolean;
  received: boolean;
  item: { item_id: number; name: string; category: string };
  quantity: number;
  stock: { current: number; safety: number; unit: number };
  basis: string;
  unit_cost: number | null;
  reference_price: number | null;
  quote_id: string | null;
  approval_id: string | null;
  created_at: string;
  history: HistoryLine[];
}

/* ── 판매 통계: GET /sales/summary?period= ────────────────────────────── */

export interface SalesSummary {
  period: "day" | "week" | "month";
  from: string;
  to: string;
  /** 결제 기능이 없어 확정 견적을 기준으로 센다 */
  basis: "confirmed_quotes";
  kpis: {
    consultations: number;
    quotes_drafted: number;
    quotes_confirmed: number;
    amount: number;
    consult_to_quote: number | null;
    quote_to_confirm: number | null;
    handoff_rate: number | null;
    avg_minutes: number | null;
    ai_cost_per_consult: number | null;
  };
  series: { label: string; amount: number; count: number; partial: boolean }[];
  top_items: { name: string; category: string; quantity: number; amount: number }[];
  by_category: { category: string; amount: number; quantity: number; requested: number }[];
}

/* ── 판매 정책: GET /policy, PATCH /policy ────────────────────────────── */

export interface PolicyValues {
  shipping_fee: number;
  free_shipping_threshold: number;
  assembly_fee: number;
  discount_rate: number;
  quote_valid_days: number;
  return_days: number;
  categories: string[];
}

export interface SalesPolicy {
  version: number;
  effective_at: string;
  values: PolicyValues;
  /** 저장된 값이 실제 견적 계산에 쓰이는가. false 면 저장만 된 상태 */
  applied_to_quotes: boolean;
  history: {
    version: number;
    at: string;
    who: string;
    changes: { field: keyof PolicyValues; from: string; to: string }[];
  }[];
}

export interface PolicyUpdateIn {
  values: PolicyValues;
  expected_version: number;
}

/* ── 기업 문서: GET /documents, GET /documents/{id}, GET /documents/search ─ */

export interface CompanyDocument {
  document_id: string;
  title: string;
  kind: "policy" | "manual" | "faq" | "maker";
  version: number;
  updated_at: string;
  /** 등록과 검색 가능은 다르다. indexed 일 때만 AI 가 근거로 찾는다 */
  index_status: "pending" | "indexing" | "indexed" | "failed";
  chunks: number;
  cited_in_answers: number;
}

export interface CompanyDocumentDetail extends CompanyDocument {
  passages: { index: number; text: string }[];
}

/** POST /documents, PATCH /documents/{id} (expected_version 이 다르면 409) */
export interface DocumentSaveIn {
  title: string;
  kind: CompanyDocument["kind"];
  body: string;
  expected_version?: number;
}

export interface DocumentSearchHit {
  document_id: string;
  title: string;
  passage_index: number;
  text: string;
  score: number;
}

/* ── 직원: GET /staff, PATCH /staff/{id}, GET·POST /invites ────────────── */

export interface StaffMember {
  account_id: number;
  name: string;
  login_id: string;
  role: "admin" | "staff";
  department: string;
  active: boolean;
  open_issues: number;
  done_issues: number;
  joined_at: string;
  me: boolean;
  version: number;
}

export interface StaffInvite {
  code: string;
  role: "admin" | "staff";
  department: string;
  expires_at: string;
  used: boolean;
}

/* ── 고객: GET /customers, GET /customers/{id} ────────────────────────── */

export interface CustomerRow {
  customer_id: string;
  label: string;
  consultations: number;
  confirmed_quotes: number;
  confirmed_amount: number;
  status: "normal" | "review" | "blocked";
  last_at: string;
}

export interface CustomerDetail extends CustomerRow {
  joined_at: string;
  preferences: { label: string; value: string; source: "customer" | "ai" }[];
  consult_history: {
    session_id: string;
    at: string;
    purpose: string;
    outcome: "confirmed" | "handoff" | "open" | "ended";
    request: string;
  }[];
  open_issues: number;
  handoffs: number;
  block_history: { at: string; who: string; action: "block" | "unblock"; reason: string }[];
}

/* ── 품질: GET /quality/runs ──────────────────────────────────────────── */

export interface QualityRun {
  run_id: string;
  suite: string;
  /** 운영 기록이 아니라 평가 데이터로 잰 결과 */
  source: "benchmark" | "production";
  ran_at: string;
  code_version: string;
  model: string;
  environment: string;
  samples: number;
  failed: number;
  metrics: {
    name: string;
    value: number;
    unit: "%" | "ms" | "건" | "원";
    target: number | null;
    better: "higher" | "lower";
  }[];
}

/* ── 음성 운영: GET /voice/summary ───────────────────────────────────── */

export interface VoiceSummary {
  since: string;
  voice_sessions: number;
  switched_to_text: number;
  stt_errors: number;
  name_checks: { asked: number; confirmed: number; corrected: number };
  latency_ms: { stage: string; p50: number | null; p95: number | null; samples: number }[];
  pipeline: { stt: string; llm: string; tts: string; version: string };
}
