// 어드민 API 응답 타입 (backend/app/admin/service.py 와 맞춤)

export type Role = "ADMIN" | "AGENT";
export type TicketType = "INQUIRY" | "ISSUE" | "CLAIM" | "ERROR" | "SALES";
export type TicketStatus = "NEW" | "CLASSIFIED" | "IN_PROGRESS" | "DONE";
export type Priority = "LOW" | "NORMAL" | "HIGH" | "URGENT";
export type TeamCode = "CONSULT" | "SALES" | "STOCK" | "DOCS" | "TECH" | "AS" | "CLAIM";
export type DeptCode = "CENTER" | "INTAKE" | "HANDOFF" | "SUPPORT" | TeamCode;

export interface Staff {
  user_id: number;
  company_name: string;
  display_name: string;
  login_id: string;
  role: Role;
  status: string;
  department_code: DeptCode | null;
  department_name: string | null;
}

export interface AdminEvent {
  event_id: number;
  seq: number;
  type: string;
  actor: string;
  department: DeptCode | null;
  ref_kind: string | null;
  ref_id: number | null;
  message: string;
  occurred_at: string;
}

export interface HandoffCard {
  handoff_id: number;
  summary: string;
  customer_request: string;
  created_by_agent: string;
  created_at: string;
  customer: string;
  ticket_id: number | null;
  type: TicketType | null;
  priority: Priority | null;
  department: string | null;
}

export interface TodoItem {
  kind: "ticket" | "abuse";
  ref_id: number;
  type: TicketType | null;
  priority: Priority;
  status: string;
  title: string;
  customer: string | null;
  department: string | null;
  assignee_id: number | null;
  created_at: string;
  user_id?: number;
}

export interface SearchResult {
  customers: { user_id: number; display_name: string; login_id: string | null; status: string }[];
  tickets: {
    ticket_id: number;
    title: string;
    type: TicketType;
    status: TicketStatus;
    priority: Priority;
    customer: string | null;
  }[];
}

export interface Dashboard {
  cards: {
    consultations_today: number;
    consultations_live: number;
    open_tickets: number;
    urgent_tickets: number;
    sales_today: number;
    orders_today: number;
    abuse_open: number;
    unassigned: number;
  };
  todo: TodoItem[];
  handoffs: HandoffCard[];
  top_parts: { name: string; category: string; sold: number }[];
  events: AdminEvent[];
  last_seq: number;
}

export interface CustomerRow {
  user_id: number;
  display_name: string;
  login_id: string | null;
  status: "ACTIVE" | "BLOCKED";
  created_at: string;
  consultations: number;
  quotes: number;
  spent: number;
  flags: number;
  last_seen: string | null;
  /** 마지막으로 산 날 (2026-12-28). */
  last_buy: string | null;
  /** 구매 기록으로 매긴 관리 등급 (2026-12-28). 팀 DB 에 등급 칸이 없다. */
  grade: "vip" | "buyer" | "talker" | "blocked";
}

/** 고객 관리 화면 위 숫자 (2026-12-28). */
export interface CustomerCounts {
  all: number;
  vip: number;
  buyer: number;
  watch: number;
  blocked: number;
  /** 가입한 지 이레가 안 된 고객 (2026-12-28). */
  fresh: number;
}

/** 고객을 다른 자리로 넘긴 기록 (2026-12-28). */
export interface HandoffRow {
  handoff_id: number;
  target: "SALES" | "CENTER";
  target_name: string;
  group_key: string;
  title: string;
  note: string;
  user_ids: number[];
  how_many: number;
  sent_by: string;
  sent_at: string;
  done_by: string | null;
  done_at: string | null;
  done_note: string;
}

/** 고객 관리 에이전트와 주고받은 말 (2026-12-28). */
export interface ChatLine {
  chat_id: number;
  role: "staff" | "ai";
  body: string;
  said_by: string;
  said_at: string;
}

export interface QuoteItem {
  category: string;
  name: string;
  quantity: number;
  unit_price: number;
}

export interface Quote {
  quote_id: number | string;
  consultation_type: "UPGRADE" | "NEW_BUILD" | "FURNITURE";
  payment_reference: string;
  paid_at: string;
  total_amount: number;
  items: QuoteItem[];
}

export interface ConsultationRow {
  consultation_id: number;
  purpose: string;
  requirements: { categories?: string[]; budget?: number };
  status: string;
  started_at: string;
  ended_at: string | null;
  summary: string | null;
  customer_request: string | null;
  ticket_id: number | null;
  ticket_status: TicketStatus | null;
}

export interface FlagRow {
  flag_id: number;
  user_id?: number;
  customer?: string;
  customer_status?: string;
  kind: "PROFANITY" | "MANUAL";
  matched_text: string;
  score: number | null;
  status: "OPEN" | "REQUESTED" | "BLOCKED" | "DISMISSED";
  created_at: string;
  requested_by_name?: string | null;
}

export interface BlockRow {
  block_id: number;
  user_id: number;
  customer?: string;
  reason: string;
  blocked_at: string;
  blocked_by_name: string;
  unblocked_at?: string | null;
  unblocked_by_name?: string | null;
}

export interface CustomerDetail {
  customer: {
    user_id: number;
    display_name: string;
    login_id: string | null;
    status: string;
    created_at: string;
  };
  consultations: ConsultationRow[];
  quotes: Quote[];
  flags: FlagRow[];
  blocks: BlockRow[];
  /** 고객에게 붙인 쪽지 (2026-12-28). */
  notes: CustomerNote[];
}

/** 고객 쪽지 (2026-12-28). */
export interface CustomerNote {
  note_id: number;
  body: string;
  written_by: string;
  written_at: string;
}

/** 이용 제한 내역 한 줄 (2026-12-28). */
export interface BlockHistoryRow {
  block_id: number;
  /** 언제까지 제한인지. 비면 풀 때까지다 (2026-12-28). */
  blocked_until: string | null;
  user_id: number;
  customer: string;
  reason: string;
  blocked_at: string;
  unblocked_at: string | null;
  blocked_by_name: string;
  unblocked_by_name: string | null;
}

/** 고객 관리 에이전트가 짚어 주는 명단 (2026-12-28). */
export interface InsightRow {
  user_id: number;
  customer: string;
  login_id: string | null;
  grade: CustomerRow["grade"];
  orders: number;
  spent: number;
  consultations: number;
  flags: number;
  last_seen: string | null;
}

export interface InsightGroup {
  key: string;
  title: string;
  why: string;
  total: number;
  sum_spent: number;
  rows: InsightRow[];
}

export interface CustomerInsight {
  as_of: string;
  quiet_days: number;
  groups: InsightGroup[];
}

export interface Message {
  message_id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  flag_status: string | null;
}

export interface SalesStats {
  period: "day" | "week" | "month";
  unit: string;
  summary: {
    revenue: number;
    orders: number;
    average_order: number;
    consultations: number;
    conversion: number;
  };
  trend: { label: string; revenue: number; orders: number }[];
  top10: { name: string; category: string; sold: number; revenue: number }[];
  category_share: { category: string; revenue: number; ratio: number }[];
  demand_vs_sales: { category: string; demand: number; sold: number }[];
  /** PC는 용도, 가구는 놓을 공간 */
  uses: { label: string; count: number }[];
  budgets: { label: string; count: number }[];
}

/** 일별 구매 달력과 고른 날 하루의 구매 목록 (2026-12-28). */
export interface SalesCalendar {
  month: string;
  today: string;
  date: string;
  days: { date: string; orders: number; revenue: number }[];
  month_total: { orders: number; revenue: number };
  rows: {
    quote_id: number;
    reference: string;
    customer: string;
    summary: string;
    amount: number;
    paid_at: string;
  }[];
}

/** 판매 통계 맨 위 '오늘 현황' 줄 (2026-12-28). 기간 선택과 상관없이 늘 오늘 치다. */
export interface TodayBoard {
  date: string;
  revenue: number;
  orders: number;
  revenue_before: number;
  orders_before: number;
  consultations: number;
  issues: number;
  joined: number;
  customers: number;
  handoffs: number;
}

export interface Evidence {
  chunk_key: string;
  title: string;
  url: string | null;
  publisher: string;
  quote: string;
  score: number;
  scope: string;
}

export interface Ticket {
  ticket_id: number;
  type: TicketType;
  status: TicketStatus;
  priority: Priority;
  title: string;
  suggestion: string | null;
  evidence: Evidence[];
  classified_by: string | null;
  created_at: string;
  closed_at: string | null;
  assignee_id: number | null;
  assignee_name: string | null;
  department_code: TeamCode | null;
  department_name: string | null;
  user_id: number | null;
  customer: string | null;
  customer_status: string | null;
  handoff_id: number | null;
}

export interface TicketDetail {
  ticket: Ticket;
  handoff: {
    handoff_id: number;
    consultation_id: number;
    summary: string;
    customer_request: string;
    check_points: string[];
    result_snapshot: {
      quote?: { payment_reference: string; total_amount: number } | null;
      sentiment?: string;
      needs_human?: boolean;
    };
    created_by_agent: string;
    created_at: string;
  } | null;
  logs: {
    log_id: number;
    actor_type: string;
    actor_name: string;
    action: string;
    memo: string | null;
    created_at: string;
  }[];
  messages: Message[];
}

export interface Department {
  code: DeptCode;
  name: string;
  parent_code: DeptCode | null;
  agent_name: string | null;
  description: string;
  members: { user_id: number; display_name: string; role: Role; status: string }[];
  open: number;
  in_progress: number;
  done: number;
  urgent: number;
  avg_hours: number | null;
  live: number | null;
}

export interface DocumentRow {
  doc_id: number;
  title: string;
  kind: "MANUAL" | "POLICY" | "FAQ";
  version: number;
  status: "UPLOADED" | "INDEXED" | "FAILED";
  chunk_count: number;
  updated_at: string;
  uploaded_by_name: string | null;
  length: number;
}

export interface DocumentDetail extends DocumentRow {
  content: string;
  chunks: string[];
}

export interface Policy {
  categories: string[];
  shipping_fee: number;
  free_shipping_over: number;
  assembly_fee: number;
  discount_rate: number;
  quote_valid_days: number;
  return_days: number;
}

export interface StaffList {
  /** 새로 만들지 않고 남아 있던 번호를 알려 줄 때 */
  reused_code?: string;
  members: {
    user_id: number;
    display_name: string;
    login_id: string;
    role: Role;
    status: "ACTIVE" | "INACTIVE";
    created_at: string;
    department_code: DeptCode | null;
    department_name: string | null;
    open_tickets: number;
    done_tickets: number;
  }[];
  invite_codes: {
    code: string;
    role: Role;
    expires_at: string | null;
    used_at: string | null;
    created_at: string;
    department_name: string | null;
    used_by_name: string | null;
  }[];
}

export interface OfficeState {
  rooms: Department[];
  open_tickets: {
    ticket_id: number;
    type: TicketType;
    status: TicketStatus;
    priority: Priority;
    title: string;
    department_code: TeamCode | null;
    assignee_name: string | null;
  }[];
  live_consultations: {
    consultation_id: number;
    purpose: string;
    customer: string;
    started_at: string;
  }[];
  events: AdminEvent[];
  last_seq: number;
}

/** 마케팅 화면 (2026-12-28). 용어는 유통·MD 실무어를 쓴다. */
export interface PartCard {
  part_id: number;
  category: string;
  brand: string | null;
  name: string;
  model_number: string | null;
  price: number;
  stock: number;
  image_url: string | null;
  sold: number;
  revenue: number;
  focus: {
    focus_id: number;
    reason: string;
    plan: string;
    added_by: string;
    added_at: string;
  } | null;
}

export interface SkewRow {
  category: string;
  kinds: number;
  used: number;
  sold: number;
  top2_share: number;
  skewed: boolean;
}

/** 품목군마다 판매와 재고를 나란히 (2026-12-28) */
export interface MerchCategory {
  category: string;
  kinds: number;
  sold: number;
  revenue: number;
  stock: number;
  stock_value: number;
  short: number;
  /** 재고 자산 ÷ 판매 금액. 클수록 돈이 오래 묶여 있다 */
  cover: number | null;
}

/** 지금 손 쓸 일. 백엔드가 숫자만 보고 규칙으로 뽑는다 (2026-12-28) */
export interface MerchAdvice {
  level: "danger" | "warn" | "info";
  head: string;
  title: string;
  detail: string;
  /** 누르면 에이전트에게 넘길 질문 */
  ask: string;
}

export interface Merchandising {
  as_of: string;
  /** 어느 기간으로 센 값인지 (2026-12-28) */
  period: "7d" | "30d" | "90d" | "all";
  by_category: MerchCategory[];
  advice: MerchAdvice[];
  low_stock_line: number;
  summary: {
    kinds: number;
    used: number;
    idle: number;
    low: number;
    focus: number;
    tied_up: number;
  };
  skew: SkewRow[];
  groups: { key: string; title: string; cards: PartCard[] }[];
}
