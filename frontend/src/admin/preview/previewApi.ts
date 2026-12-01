/**
 * 화면 견본 서버. 개발 서버의 `?admin-preview` 에서만 불러온다(transport.ts).
 * 관리자 API 요청을 가로채 예시 데이터로 답한다. 모든 값은 화면 확인용 예시이고
 * 실제 기업·고객·판매가 아니다. 쓰기는 이 탭 메모리에서만 바뀐다.
 */
import type { components } from "../../api/pcSchema";
import type {
  ApprovalDecisionIn,
  ApprovalItem,
  CompanyDocumentDetail,
  CustomerDetail,
  DocumentSaveIn,
  PolicyUpdateIn,
  PurchaseOrder,
  QualityRun,
  SalesPolicy,
  SalesSummary,
  StaffInvite,
  StaffMember,
  VoiceSummary,
} from "../contracts";

type S = components["schemas"];

const NOW = Date.now();
const ago = (minutes: number) => new Date(NOW - minutes * 60_000).toISOString();
const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

class HttpError extends Error {
  constructor(
    readonly status: number,
    message = "",
  ) {
    super(message);
  }
}

/* ── 예시 상담 ───────────────────────────────────────────────────────── */

interface SessionSeed {
  n: number;
  minutes: number;
  activity: S["ConsultationRow"]["activity"];
  budget: number;
  purposes: string[];
  mode: "new" | "replacement";
  question: string;
  answer: string;
  runs: { label: string; team: string; seconds: number; status: string; error?: string }[];
  quote?: { status: "DRAFT" | "CONFIRMED"; items: [string, string, number, number | null][] };
  issue?: { kind: string; status: S["IssueRow"]["status"]; reason: string; assignee?: number };
}

const SEEDS: SessionSeed[] = [
  {
    n: 1,
    minutes: 12,
    activity: "failed",
    budget: 1_800_000,
    purposes: ["gaming"],
    mode: "new",
    question: "QHD 144 프레임으로 배그 하려는데 이 구성이면 되나요?",
    answer:
      "선택하신 그래픽카드면 QHD 144 프레임을 대부분 장면에서 넘깁니다. 파워 용량을 한 번 더 확인해 드릴게요.",
    runs: [
      { label: "상담 조건 분석", team: "consultation", seconds: 9.4, status: "needs_input" },
      { label: "부품 후보 조회", team: "design", seconds: 21.2, status: "needs_input" },
      { label: "선택 부품 호환성 검사", team: "validation", seconds: 2.1, status: "needs_input" },
      {
        label: "현재 가격으로 견적 계산",
        team: "quotation",
        seconds: 30.0,
        status: "failed",
        error: "가격 서버가 응답하지 않았습니다.",
      },
    ],
    issue: {
      kind: "system_failure",
      status: "received",
      reason: "가격 서버가 응답하지 않아 견적을 만들지 못했습니다.",
    },
  },
  {
    n: 2,
    minutes: 34,
    activity: "confirmed",
    budget: 2_500_000,
    purposes: ["video", "gaming"],
    mode: "new",
    question: "영상 편집도 하고 게임도 해요. 4K 편집이 버벅이지 않으면 좋겠어요.",
    answer: "4K 편집에는 메모리 32GB 와 그래픽카드 인코더가 중요해서 그 기준으로 골랐습니다.",
    runs: [
      { label: "상담 조건 분석", team: "consultation", seconds: 7.8, status: "needs_input" },
      { label: "부품 후보 조회", team: "design", seconds: 18.5, status: "needs_input" },
      { label: "현재 가격으로 견적 계산", team: "quotation", seconds: 1.1, status: "needs_input" },
      { label: "견적 재검증 및 승인", team: "quotation", seconds: 0.9, status: "completed" },
    ],
    quote: {
      status: "CONFIRMED",
      items: [
        ["cpu", "예시 CPU 8코어", 389_000, 389_000],
        ["gpu", "예시 그래픽카드 12GB", 1_090_000, 1_050_000],
        ["ram", "예시 메모리 32GB", 139_000, 139_000],
        ["storage", "예시 SSD 2TB", 189_000, 189_000],
        ["motherboard", "예시 메인보드", 259_000, 259_000],
        ["psu", "예시 파워 850W", 149_000, 149_000],
        ["case", "예시 케이스", 109_000, 109_000],
        ["cooler", "예시 쿨러", 69_000, null],
      ],
    },
  },
  {
    n: 3,
    minutes: 48,
    activity: "waiting",
    budget: 1_200_000,
    purposes: ["other"],
    mode: "replacement",
    question: "지금 쓰는 메인보드에 이 그래픽카드 길이가 들어갈까요? 사람이랑 통화하고 싶어요.",
    answer:
      "케이스 내부 길이 정보가 없어 확실하게 말씀드리기 어렵습니다. 담당자가 확인해 드리도록 넘겼습니다.",
    runs: [
      { label: "상담 조건 분석", team: "consultation", seconds: 6.2, status: "needs_input" },
      { label: "선택 부품 호환성 검사", team: "validation", seconds: 1.8, status: "needs_input" },
    ],
    issue: {
      kind: "human_requested",
      status: "working",
      reason: "고객이 상담원 연결을 원합니다. 케이스 길이 근거가 없습니다.",
      assignee: 2,
    },
  },
  {
    n: 4,
    minutes: 190,
    activity: "expired",
    budget: 900_000,
    purposes: ["other"],
    mode: "new",
    question: "사무용으로 싸게 맞추고 싶어요.",
    answer: "문서 작업과 화상 회의 기준으로 내장 그래픽이 있는 CPU 를 먼저 보여 드릴게요.",
    runs: [{ label: "상담 조건 분석", team: "consultation", seconds: 5.1, status: "needs_input" }],
  },
  {
    n: 5,
    minutes: 3,
    activity: "running",
    budget: 3_200_000,
    purposes: ["gaming", "image"],
    mode: "new",
    question: "4K 로 게임하고 사진 보정도 해요.",
    answer: "4K 게임 기준이면 그래픽카드 비중을 크게 두겠습니다.",
    runs: [
      { label: "상담 조건 분석", team: "consultation", seconds: 11.3, status: "needs_input" },
      { label: "부품 후보 조회", team: "design", seconds: 0, status: "running" },
    ],
  },
  {
    n: 6,
    minutes: 70,
    activity: "waiting",
    budget: 1_500_000,
    purposes: ["gaming"],
    mode: "new",
    question: "이 견적에서 할인 더 안 되나요?",
    answer: "할인 한도는 매장 정책에 따릅니다. 지금 견적에는 정책 할인이 적용되지 않았습니다.",
    runs: [
      { label: "상담 조건 분석", team: "consultation", seconds: 8.0, status: "needs_input" },
      { label: "현재 가격으로 견적 계산", team: "quotation", seconds: 1.4, status: "needs_input" },
    ],
    quote: {
      status: "DRAFT",
      items: [
        ["cpu", "예시 CPU 6코어", 219_000, 219_000],
        ["gpu", "예시 그래픽카드 8GB", 489_000, 509_000],
        ["ram", "예시 메모리 16GB", 69_000, 69_000],
      ],
    },
  },
];

function buildSession(seed: SessionSeed): S["ConsultationDetailOut"] {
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
          total_amount: seed.quote.items.reduce((sum, [, , price]) => sum + price, 0),
          created_at: ago(start - 5),
          items: seed.quote.items.map(([category, name, price, current], index) => ({
            part_id: 9000 + index,
            category,
            part_name_snapshot: name,
            unit_price: price,
            quantity: 1,
            current_price: current,
            current_stock: current === null ? null : 4,
          })),
          validation: { status: seed.quote.status === "CONFIRMED" ? "PASS" : "CONDITIONAL" },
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
      problemNote: seed.n === 3 ? "연락은 [전화번호] 로 주세요" : "",
    },
    messages_list: [
      {
        message_id: seed.n * 10 + 1,
        author: "customer",
        channel: seed.n === 3 ? "voice" : "text",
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
    validations: [
      {
        run_id: runs[0]?.run_id ?? id(0),
        check_type: "CPU_SUPPORT",
        verdict: "PASS",
        severity: "info",
        reason: "메인보드가 이 CPU 를 지원합니다.",
        quote_id: null,
        created_at: ago(start),
      },
      {
        run_id: runs[0]?.run_id ?? id(0),
        check_type: "GPU_CASE",
        verdict: seed.n === 3 ? "UNKNOWN" : "PASS",
        severity: seed.n === 3 ? "warn" : "info",
        reason:
          seed.n === 3
            ? "케이스 내부 길이 근거가 없습니다."
            : "그래픽카드 길이가 케이스 허용 범위 안입니다.",
        quote_id: null,
        created_at: ago(start),
      },
      {
        run_id: runs[0]?.run_id ?? id(0),
        check_type: "PSU_HEADROOM",
        verdict: "CONDITIONAL",
        severity: "warn",
        reason: "최대 전력 기준 여유가 18% 입니다. 20% 이상을 권합니다.",
        quote_id: null,
        created_at: ago(start),
      },
    ],
    issues,
    recorder_gap: false,
  };
}

/* ── 직원 ───────────────────────────────────────────────────────────── */

const staff: StaffMember[] = [
  {
    account_id: 1,
    name: "예시 관리자",
    login_id: "admin",
    role: "admin",
    department: "운영",
    active: true,
    open_issues: 0,
    done_issues: 12,
    joined_at: ago(60 * 24 * 40),
    me: true,
    version: 1,
  },
  {
    account_id: 2,
    name: "예시 상담원 가",
    login_id: "agent-a",
    role: "staff",
    department: "기술 상담",
    active: true,
    open_issues: 1,
    done_issues: 31,
    joined_at: ago(60 * 24 * 30),
    me: false,
    version: 1,
  },
  {
    account_id: 3,
    name: "예시 상담원 나",
    login_id: "agent-b",
    role: "staff",
    department: "교환·반품",
    active: true,
    open_issues: 0,
    done_issues: 18,
    joined_at: ago(60 * 24 * 21),
    me: false,
    version: 1,
  },
  {
    account_id: 4,
    name: "예시 상담원 다",
    login_id: "agent-c",
    role: "staff",
    department: "클레임 대응",
    active: false,
    open_issues: 0,
    done_issues: 7,
    joined_at: ago(60 * 24 * 60),
    me: false,
    version: 1,
  },
];
const invites: StaffInvite[] = [
  {
    code: "EX-7Q2M",
    role: "staff",
    department: "기술 상담",
    expires_at: ago(-60 * 24 * 6),
    used: false,
  },
];

const sessions = SEEDS.map(buildSession);
const issues: S["IssueRow"][] = sessions.flatMap((session) =>
  session.issues.map((issue) => ({
    ...issue,
    assignee_id: issue.assignee_id ?? null,
    assignee_label: issue.assignee_id ? staffName(issue.assignee_id) : null,
    traffic: "live",
  })),
);
issues.push({
  issue_id: 9,
  session_id: id(4),
  kind: "quote_question",
  status: "done",
  reason: "견적 유효기간 문의. 정책 안내로 끝냈습니다.",
  assignee_id: 1,
  assignee_label: staffName(1),
  created_at: ago(300),
  traffic: "live",
});

function staffName(accountId: number) {
  return staff.find((member) => member.account_id === accountId)?.name ?? null;
}

/* ── 승인함 ─────────────────────────────────────────────────────────── */

const approvals: ApprovalItem[] = [
  {
    approval_id: "ap-1",
    kind: "purchase_order",
    status: "pending",
    title: "그래픽카드 5개 발주",
    reason: "재고 2개가 안전재고 3개보다 적습니다. 확정 견적 1건이 같은 그래픽카드를 썼습니다.",
    requested_by: { actor: "rule", label: "재고 규칙" },
    related: { session_id: id(2), quote_id: id(2000), item: "예시 그래픽카드 12GB" },
    system_result:
      "발주 수량 5개 = max(발주 단위 5, 안전재고 3 − 현재고 2). 발주서 초안 v1 을 만들었습니다.",
    evidence: [
      { label: "현재고", value: "2개" },
      { label: "안전재고", value: "3개" },
      { label: "발주 단위", value: "5개" },
      { label: "참고 판매가", value: "1,050,000원", source: "상품 DB" },
      { label: "원가", value: "자료 없음", source: "거래처 단가 미등록" },
    ],
    if_waiting: "발주서는 초안으로 남고 외부로 보내지 않습니다. 재고는 그대로입니다.",
    outcomes: {
      approve:
        "발주서가 확정됩니다. 외부 발송과 입고는 따로 처리해야 하고 재고 수량은 늘지 않습니다.",
      reject: "발주서가 반려됩니다. 이미 반영한 판매 차감은 되돌리지 않습니다.",
    },
    actions: ["approve", "reject"],
    reason_required_for: ["reject"],
    created_at: ago(26),
    decided_at: null,
    decided_by: null,
    memo: null,
    history: [
      { at: ago(27), actor: "rule", who: "견적 규칙", text: "확정 견적 합계 대조 통과" },
      { at: ago(27), actor: "rule", who: "재고 규칙", text: "재고 차감안 기록 (3 → 2)" },
      { at: ago(26), actor: "rule", who: "재고 규칙", text: "부족 검사: 안전재고 미달" },
      { at: ago(26), actor: "tool", who: "서류 도구", text: "발주서 초안 v1 작성" },
    ],
    version: 1,
  },
  {
    approval_id: "ap-2",
    kind: "quote_mismatch",
    status: "pending",
    title: "견적 합계 20,000원 불일치",
    reason: "견적 합계와 항목 합계가 다릅니다. 자동 처리를 멈췄습니다.",
    requested_by: { actor: "rule", label: "견적 합계 대조" },
    related: { session_id: id(6), quote_id: id(6000) },
    system_result:
      "견적 합계 797,000원, 항목 합계 777,000원. 한 번 다시 계산했지만 같은 결과입니다.",
    evidence: [
      { label: "견적 합계", value: "797,000원" },
      { label: "항목 합계", value: "777,000원" },
      { label: "차이", value: "20,000원" },
      { label: "가격 변동", value: "그래픽카드 489,000 → 509,000원", source: "상품 DB" },
    ],
    if_waiting: "견적은 보류 상태로 남고 고객 승인을 받지 않습니다.",
    outcomes: {
      reprocess: "지금 가격으로 견적을 다시 계산합니다. 원인이 그대로면 다시 보류됩니다.",
    },
    actions: ["reprocess"],
    reason_required_for: [],
    created_at: ago(64),
    decided_at: null,
    decided_by: null,
    memo: null,
    history: [
      {
        at: ago(64),
        actor: "rule",
        who: "견적 합계 대조",
        text: "불일치로 보류, 재시도 1회 같은 결과",
      },
    ],
    version: 1,
  },
  {
    approval_id: "ap-3",
    kind: "customer_block",
    status: "pending",
    title: "고객 차단 여부",
    reason: "상담 중 욕설이 두 번 감지됐습니다. 차단은 사람이 정합니다.",
    requested_by: { actor: "ai", label: "욕설 감지" },
    related: { session_id: id(4), customer: "예시 고객 D" },
    system_result: "욕설 의심 2건(가림 처리). 신뢰도 높음 1건, 검토 필요 1건.",
    evidence: [
      { label: "감지 문장 1", value: '"[가림] 왜 이렇게 비싸"' },
      { label: "감지 문장 2", value: '"[가림]"' },
      { label: "이전 차단", value: "없음" },
    ],
    if_waiting: "고객은 계속 상담할 수 있습니다. 감지 기록만 남습니다.",
    outcomes: {
      approve: "고객을 차단합니다. 관리자가 나중에 해제할 수 있습니다.",
      reject: "감지를 해제합니다. 기록은 해제로 남습니다.",
    },
    actions: ["approve", "reject"],
    reason_required_for: ["approve"],
    created_at: ago(150),
    decided_at: null,
    decided_by: null,
    memo: null,
    history: [{ at: ago(150), actor: "ai", who: "욕설 감지", text: "의심 문장 2건 가림" }],
    version: 1,
  },
  {
    approval_id: "ap-4",
    kind: "unverifiable_combo",
    status: "approved",
    title: "확인 불가 조합 안내 허용",
    reason: "케이스 길이 근거가 없는 조합을 고객이 그대로 원했습니다.",
    requested_by: { actor: "rule", label: "호환성 검사" },
    related: { session_id: id(3) },
    system_result: "GPU_CASE 확인 불가. 고객 동의 후 진행 요청.",
    evidence: [{ label: "근거", value: "케이스 제조사 사양에 내부 길이 없음" }],
    if_waiting: "견적을 확정할 수 없습니다.",
    outcomes: {
      approve: "확인 불가 안내를 붙여 견적을 진행합니다.",
      reject: "다른 케이스를 권합니다.",
    },
    actions: ["approve", "reject"],
    reason_required_for: [],
    created_at: ago(400),
    decided_at: ago(380),
    decided_by: "예시 관리자",
    memo: "고객이 실측 후 연락하기로 함",
    history: [
      { at: ago(400), actor: "rule", who: "호환성 검사", text: "확인 불가" },
      {
        at: ago(380),
        actor: "human",
        who: "예시 관리자",
        text: "승인 · 고객이 실측 후 연락하기로 함",
      },
    ],
    version: 2,
  },
];

/* ── 발주서 ─────────────────────────────────────────────────────────── */

const purchaseOrders: PurchaseOrder[] = [
  {
    po_id: "po-3",
    number: "PO-0003",
    version: 1,
    status: "draft",
    sent: false,
    received: false,
    item: { item_id: 9001, name: "예시 그래픽카드 12GB", category: "gpu" },
    quantity: 5,
    stock: { current: 2, safety: 3, unit: 5 },
    basis: "발주 수량 = max(발주 단위 5, 안전재고 3 − 현재고 2) = 5",
    unit_cost: null,
    reference_price: 1_050_000,
    quote_id: id(2000),
    approval_id: "ap-1",
    created_at: ago(26),
    history: [{ at: ago(26), actor: "tool", who: "서류 도구", text: "초안 v1 작성" }],
  },
  {
    po_id: "po-2",
    number: "PO-0002",
    version: 1,
    status: "approved",
    sent: false,
    received: false,
    item: { item_id: 9004, name: "예시 SSD 2TB", category: "storage" },
    quantity: 5,
    stock: { current: 1, safety: 3, unit: 5 },
    basis: "발주 수량 = max(5, 3 − 1) = 5",
    unit_cost: null,
    reference_price: 189_000,
    quote_id: null,
    approval_id: null,
    created_at: ago(60 * 26),
    history: [
      { at: ago(60 * 26), actor: "tool", who: "서류 도구", text: "초안 v1 작성" },
      { at: ago(60 * 25), actor: "human", who: "예시 관리자", text: "승인" },
    ],
  },
  {
    po_id: "po-1",
    number: "PO-0001",
    version: 1,
    status: "rejected",
    sent: false,
    received: false,
    item: { item_id: 9007, name: "예시 쿨러", category: "cooler" },
    quantity: 5,
    stock: { current: 2, safety: 3, unit: 5 },
    basis: "발주 수량 = max(5, 3 − 2) = 5",
    unit_cost: null,
    reference_price: 69_000,
    quote_id: null,
    approval_id: null,
    created_at: ago(60 * 50),
    history: [
      { at: ago(60 * 49), actor: "human", who: "예시 관리자", text: "반려 · 단종 예정 상품" },
    ],
  },
];

/* ── 판매 통계 ──────────────────────────────────────────────────────── */

function sales(period: SalesSummary["period"]): SalesSummary {
  const labels =
    period === "day"
      ? Array.from({ length: 14 }, (_, i) => {
          const day = new Date(NOW - (13 - i) * 86_400_000);
          return `${day.getMonth() + 1}.${day.getDate()}`;
        })
      : period === "week"
        ? Array.from({ length: 12 }, (_, i) => `${12 - i}주 전`).map((label, i) =>
            i === 11 ? "이번 주" : label,
          )
        : ["7월", "8월", "9월", "10월", "11월", "12월"];
  const counts = labels.map(
    (_, i) => ((i * 7) % 5) + (period === "day" ? 1 : period === "week" ? 6 : 24),
  );
  const series = labels.map((label, i) => ({
    label,
    count: counts[i],
    amount: counts[i] * 1_640_000 + ((i * 131_000) % 400_000),
    partial: i === labels.length - 1,
  }));
  const confirmed = counts.reduce((a, b) => a + b, 0);
  return {
    period,
    from: ago(60 * 24 * (period === "day" ? 13 : period === "week" ? 83 : 180)),
    to: ago(0),
    basis: "confirmed_quotes",
    kpis: {
      consultations: Math.round(confirmed * 3.4),
      quotes_drafted: Math.round(confirmed * 1.7),
      quotes_confirmed: confirmed,
      amount: series.reduce((sum, row) => sum + row.amount, 0),
      consult_to_quote: 0.5,
      quote_to_confirm: 0.59,
      handoff_rate: 0.12,
      avg_minutes: 6.4,
      ai_cost_per_consult: null,
    },
    series,
    top_items: [
      { name: "예시 그래픽카드 12GB", category: "gpu", quantity: 14, amount: 14_700_000 },
      { name: "예시 CPU 8코어", category: "cpu", quantity: 12, amount: 4_668_000 },
      { name: "예시 메모리 32GB", category: "ram", quantity: 11, amount: 1_529_000 },
      { name: "예시 SSD 2TB", category: "storage", quantity: 10, amount: 1_890_000 },
      { name: "예시 파워 850W", category: "psu", quantity: 9, amount: 1_341_000 },
    ],
    by_category: [
      { category: "gpu", amount: 18_200_000, quantity: 18, requested: 41 },
      { category: "cpu", amount: 6_100_000, quantity: 16, requested: 33 },
      { category: "motherboard", amount: 3_400_000, quantity: 13, requested: 19 },
      { category: "ram", amount: 1_900_000, quantity: 15, requested: 22 },
      { category: "storage", amount: 2_300_000, quantity: 12, requested: 17 },
      { category: "psu", amount: 1_600_000, quantity: 11, requested: 9 },
      { category: "case", amount: 1_100_000, quantity: 10, requested: 6 },
      { category: "cooler", amount: 600_000, quantity: 9, requested: 4 },
    ],
  };
}

/* ── 정책·문서·고객·품질·음성 ────────────────────────────────────────── */

let policy: SalesPolicy = {
  version: 3,
  effective_at: ago(60 * 24 * 2),
  values: {
    shipping_fee: 3000,
    free_shipping_threshold: 1_000_000,
    assembly_fee: 30_000,
    discount_rate: 0.03,
    quote_valid_days: 7,
    return_days: 7,
    categories: ["cpu", "motherboard", "ram", "gpu", "storage", "psu", "case", "cooler"],
  },
  applied_to_quotes: false,
  history: [
    {
      version: 3,
      at: ago(60 * 24 * 2),
      who: "예시 관리자",
      changes: [{ field: "discount_rate", from: "5%", to: "3%" }],
    },
    {
      version: 2,
      at: ago(60 * 24 * 9),
      who: "예시 관리자",
      changes: [{ field: "assembly_fee", from: "20,000원", to: "30,000원" }],
    },
  ],
};

const documents: CompanyDocumentDetail[] = [
  {
    document_id: "doc-1",
    title: "교환·반품 정책",
    kind: "policy",
    version: 4,
    updated_at: ago(60 * 24 * 3),
    index_status: "indexed",
    chunks: 3,
    cited_in_answers: 17,
    passages: [
      {
        index: 1,
        text: "단순 변심 반품은 받은 날부터 7일 안에 신청할 수 있습니다. 정품 봉인 스티커가 훼손되면 반품이 어렵습니다.",
      },
      {
        index: 2,
        text: "초기 불량은 받은 날부터 14일 안에 같은 상품으로 교환합니다. 조립 PC 는 점검 뒤 부품 단위로 교환합니다.",
      },
      { index: 3, text: "반품 배송비는 단순 변심이면 고객이, 불량이면 매장이 냅니다." },
    ],
  },
  {
    document_id: "doc-2",
    title: "AS 처리 절차",
    kind: "manual",
    version: 2,
    updated_at: ago(60 * 24 * 12),
    index_status: "indexed",
    chunks: 2,
    cited_in_answers: 6,
    passages: [
      { index: 1, text: "전원이 켜지지 않으면 메인보드 디버그 LED 를 먼저 확인합니다." },
      { index: 2, text: "제조사 AS 대상 부품은 제조사 센터 접수를 안내합니다." },
    ],
  },
  {
    document_id: "doc-3",
    title: "배송 안내 자주 묻는 질문",
    kind: "faq",
    version: 1,
    updated_at: ago(30),
    index_status: "indexing",
    chunks: 0,
    cited_in_answers: 0,
    passages: [],
  },
  {
    document_id: "doc-4",
    title: "그래픽카드 제조사 보증 안내",
    kind: "maker",
    version: 1,
    updated_at: ago(60 * 24),
    index_status: "failed",
    chunks: 0,
    cited_in_answers: 0,
    passages: [],
  },
];

const customers: CustomerDetail[] = [
  ["예시 고객 A", 4, 2, 4_120_000, "normal", 34],
  ["예시 고객 B", 1, 0, 0, "normal", 12],
  ["예시 고객 C", 2, 0, 0, "normal", 48],
  ["예시 고객 D", 3, 1, 890_000, "review", 150],
  ["예시 고객 E", 6, 3, 7_480_000, "normal", 60 * 20],
  ["예시 고객 F", 1, 0, 0, "blocked", 60 * 24 * 4],
].map(([label, consultations, confirmed, amount, status, minutes], index) => ({
  customer_id: `cu-${index + 1}`,
  label: label as string,
  consultations: consultations as number,
  confirmed_quotes: confirmed as number,
  confirmed_amount: amount as number,
  status: status as CustomerDetail["status"],
  last_at: ago(minutes as number),
  joined_at: ago(60 * 24 * (30 + index * 7)),
  preferences: [
    { label: "용도", value: index % 2 ? "게임" : "영상 편집", source: "customer" },
    { label: "선호 브랜드", value: "조용한 쿨러를 원함", source: "ai" },
  ],
  consult_history: [
    {
      session_id: id(index + 1),
      at: ago(minutes as number),
      purpose: index % 2 ? "게임" : "영상 편집",
      outcome: (confirmed as number) > 0 ? "confirmed" : status === "review" ? "handoff" : "open",
      request: SEEDS[index % SEEDS.length].question,
    },
  ],
  open_issues: status === "review" ? 1 : 0,
  handoffs: status === "review" ? 1 : 0,
  block_history:
    status === "blocked"
      ? [{ at: ago(60 * 24 * 4), who: "예시 관리자", action: "block", reason: "반복 욕설" }]
      : [],
}));

const quality: QualityRun[] = [
  {
    run_id: "q-1",
    suite: "추천 평가 120문항",
    source: "benchmark",
    ran_at: ago(60 * 20),
    code_version: "c1e580b",
    model: "gpt-5-mini",
    environment: "개발 서버 · 공용 DB 읽기",
    samples: 120,
    failed: 9,
    metrics: [
      { name: "요구 조건 충족률", value: 86.7, unit: "%", target: 90, better: "higher" },
      { name: "예산 준수율", value: 97.5, unit: "%", target: 95, better: "higher" },
      { name: "필수 호환 규칙 위반", value: 0, unit: "건", target: 0, better: "lower" },
      { name: "응답 시간 p95", value: 24_300, unit: "ms", target: 15_000, better: "lower" },
    ],
  },
  {
    run_id: "q-2",
    suite: "호환 규칙 회귀",
    source: "benchmark",
    ran_at: ago(60 * 26),
    code_version: "8495e53",
    model: "규칙",
    environment: "단위 시험",
    samples: 231,
    failed: 0,
    metrics: [
      { name: "비호환 차단율", value: 100, unit: "%", target: 100, better: "higher" },
      { name: "견적 가격 일치율", value: 100, unit: "%", target: 100, better: "higher" },
    ],
  },
  {
    run_id: "q-3",
    suite: "음성 상품명 인식",
    source: "benchmark",
    ran_at: ago(60 * 30),
    code_version: "f38cb26",
    model: "gpt-4o-mini-transcribe",
    environment: "합성음 왕복",
    samples: 60,
    failed: 11,
    metrics: [
      { name: "모델명 완전 일치", value: 81.7, unit: "%", target: 90, better: "higher" },
      { name: "잘못 확정", value: 0, unit: "건", target: 0, better: "lower" },
    ],
  },
];

const voice: VoiceSummary = {
  since: ago(60 * 24 * 7),
  voice_sessions: 23,
  switched_to_text: 4,
  stt_errors: 2,
  name_checks: { asked: 9, confirmed: 7, corrected: 2 },
  latency_ms: [
    { stage: "말 끝 → 받아쓰기 확정", p50: 620, p95: 1300, samples: 41 },
    { stage: "상품명 정규화", p50: 4, p95: 11, samples: 41 },
    { stage: "상담 답 첫 글자", p50: 6900, p95: 13300, samples: 38 },
    { stage: "읽기 첫 소리", p50: 1320, p95: 2400, samples: 38 },
    { stage: "말 끝 → 첫 소리", p50: 410, p95: 900, samples: 41 },
  ],
  pipeline: {
    stt: "브라우저 받아쓰기",
    llm: "gpt-5-mini",
    tts: "gpt-4o-mini-tts (marin)",
    version: "f38cb26",
  },
};

/* ── 라우팅 ─────────────────────────────────────────────────────────── */

const SESSION = { company_id: 0, company_name: "예시 기업" };
const INTERIOR_SESSION = {
  company_id: 0,
  company_name: "예시 가구 기업",
  catalog_item_count: 1240,
};

const furnitureStock = [
  ["예시 옷장 · 흰색 · SKU-A01", 6],
  ["예시 책상 · 참나무 · SKU-B02", 2],
  ["예시 선반 · 검은색 · SKU-C03", 14],
  ["예시 소파 · 회색 · SKU-D04", 1],
  ["예시 침대 · 흰색 · SKU-E05", null],
].map(([name, stock_quantity], i) => ({
  part_id: String(7000 + i),
  name: name as string,
  stock_quantity: stock_quantity as number | null,
}));

function furnitureHealth() {
  const rows: [string, number, number][] = [
    ["wardrobe", 340, 338],
    ["other_storage", 290, 290],
    ["shelving", 210, 205],
    ["kitchen_bathroom", 150, 150],
    ["accessory", 120, 118],
    ["desk", 60, 60],
    ["table", 40, 40],
    ["bed", 18, 17],
    ["sofa", 12, 12],
  ];
  const total = rows.reduce((sum, [, count]) => sum + count, 0);
  return {
    checked_at: ago(0),
    source: "예시 출처",
    total,
    categories: rows.map(([category, count, priced]) => ({
      category,
      total: count,
      priced,
      stock_known: count,
      in_stock: Math.round(count * 0.96),
      with_image: count,
      reviewed: null,
    })),
    price_status: [],
    data_status: [{ value: "unverified", count: total }],
    price_basis: [{ value: "GBP_ECB_REFERENCE", count: total }],
    revisions: [],
    fx_date_min: "2026-11-30",
    fx_date_max: "2026-11-30",
    compatibility: [],
    provenance_note:
      "출처, 가격 기준, 환율 기준일, 검증 상태는 상품마다 저장된 값이 아니라 카탈로그를 적재할 때 기록한 값입니다.",
  };
}

function summary(): S["ConsultationSummaryOut"] {
  const open = issues.filter((issue) => issue.status !== "done");
  const failed = sessions.flatMap((session) =>
    session.events
      .filter((event) => event.type === "run.failed")
      .map((event) => ({
        session_id: session.session_id,
        run_id: event.run_id ?? id(0),
        at: event.occurred_at,
        message: event.message,
        system: true,
      })),
  );
  return {
    recorder: {
      enabled: true,
      traffic: "live",
      queued: 0,
      written: 412,
      dropped: 0,
      dead_letters: 0,
      failures: 0,
      sessions_with_gaps: 0,
    },
    since: ago(60 * 9),
    include_test: false,
    sessions_total: sessions.length,
    sessions_today: sessions.length,
    runs_today: { needs_input: 11, completed: 1, failed: 1, running: 1 },
    failed_runs_today: failed.length,
    system_failures_today: failed.length,
    quotes_today: { drafted: 1, confirmed: 1 },
    open_issues_total: open.length,
    open_issues: open.map((issue) => ({ ...issue })),
    failed_runs: failed,
  };
}

function rowOf(session: S["ConsultationDetailOut"]): S["ConsultationRow"] {
  const {
    session_id,
    created_at,
    last_activity_at,
    status,
    activity,
    traffic,
    survey,
    messages,
    last_run_status,
    open_issues,
    last_quote,
    missing_events,
  } = session;
  return {
    session_id,
    created_at,
    last_activity_at,
    status,
    activity,
    traffic,
    survey,
    messages,
    last_run_status,
    open_issues,
    last_quote,
    missing_events,
  };
}

function runsList(): S["RunListRow"][] {
  return sessions
    .flatMap((session) =>
      session.runs.map((run) => {
        const own = session.events.filter((event) => event.run_id === run.run_id);
        const failure = own.find((event) => event.type === "run.failed");
        return {
          run_id: run.run_id,
          session_id: session.session_id,
          status: run.status,
          label: own[0]?.message ?? "실행",
          team: own.find((event) => event.team)?.team ?? null,
          started_at: run.started_at,
          finished_at: run.finished_at,
          duration_ms: run.finished_at
            ? new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()
            : null,
          failure: failure?.message ?? null,
          system_failure: Boolean(failure),
        };
      }),
    )
    .sort((a, b) => b.started_at.localeCompare(a.started_at));
}

const stock = Array.from({ length: 8 }, (_, i) => ({
  part_id: String(9000 + i),
  name: [
    "예시 CPU 8코어",
    "예시 그래픽카드 12GB",
    "예시 메모리 32GB",
    "예시 SSD 2TB",
    "예시 메인보드",
    "예시 파워 850W",
    "예시 케이스",
    "예시 쿨러",
  ][i],
  stock_quantity: [7, 2, 12, 1, 5, 4, 9, null][i] as number | null,
}));

function read(domain: string, url: URL): unknown {
  const path = url.pathname.replace(`/api/${domain}-admin`, "");
  const segments = path.split("/").filter(Boolean);
  if (path === "/session") return domain === "pc" ? SESSION : INTERIOR_SESSION;
  if (domain === "interior") {
    if (path === "/items") return { items: furnitureStock, next_after: null };
    if (path === "/catalog/health") return furnitureHealth();
    throw new HttpError(404);
  }
  if (path === "/catalog/health")
    return {
      checked_at: ago(0),
      source: "예시 출처",
      total: 9919,
      categories: [
        ["cpu", 492, 83],
        ["motherboard", 947, 7],
        ["ram", 2659, 73],
        ["gpu", 1270, 5],
        ["storage", 1993, 0],
        ["psu", 566, 0],
        ["case", 1048, 9],
        ["cooler", 944, 1],
      ].map(([category, total, reviewed]) => ({
        category: category as string,
        total: total as number,
        priced: total as number,
        stock_known: total as number,
        in_stock: Math.round((total as number) * 0.94),
        with_image: total as number,
        reviewed: reviewed as number,
      })),
      price_status: [{ value: "test", count: 9919 }],
      data_status: [{ value: "unverified", count: 9919 }],
      price_basis: [{ value: "USD_FX_REFERENCE", count: 9919 }],
      revisions: [{ value: "0000000example", count: 9919 }],
      fx_date_min: "2026-11-06",
      fx_date_max: "2026-11-06",
      compatibility: [
        { value: "CONDITIONAL", count: 20284 },
        { value: "SUPPORTED", count: 2818 },
      ],
    } satisfies S["CatalogHealthOut"];
  if (path === "/consultations/summary") return summary();
  if (path === "/consultations") return { items: sessions.map(rowOf), next_before: null };
  if (segments[0] === "consultations" && segments[1]) {
    const session = sessions.find((item) => item.session_id === segments[1]);
    if (!session) throw new HttpError(404);
    return segments[2] === "events" ? session.events : session;
  }
  if (path === "/issues") {
    const openOnly = url.searchParams.get("open_only") !== "false";
    return issues.filter((issue) => !openOnly || issue.status !== "done");
  }
  if (path === "/runs") return runsList();
  if (path === "/teams/stats")
    return {
      since: ago(60 * 24 * 7),
      include_test: false,
      teams: [
        { team: "consultation", tasks: 41, failed: 1, finished: 40, p50_ms: 8200, p95_ms: 14100 },
        { team: "design", tasks: 96, failed: 2, finished: 94, p50_ms: 6900, p95_ms: 31800 },
        { team: "validation", tasks: 88, failed: 0, finished: 88, p50_ms: 1800, p95_ms: 4200 },
        { team: "quotation", tasks: 23, failed: 1, finished: 23, p50_ms: 1100, p95_ms: 30000 },
      ],
    } satisfies S["TeamStatsOut"];
  if (path === "/quotes")
    return sessions.flatMap((session) =>
      session.quotes.map((quote) => ({
        quote_id: quote.quote_id,
        session_id: session.session_id,
        run_id: quote.run_id,
        version: quote.version,
        status: quote.status,
        total_amount: quote.total_amount,
        items: quote.items.length,
        validation_status: quote.validation.status as string,
        workflow_status: null,
        fees_applied: false,
        recorded_at: quote.recorded_at,
      })),
    );
  if (path === "/feedback/summary")
    return {
      include_test: false,
      sessions: 37,
      recorded_since: ago(60 * 24 * 7),
      without_survey: 3,
      purposes: [
        { value: "gaming", count: 22 },
        { value: "video", count: 9 },
        { value: "other", count: 7 },
        { value: "image", count: 4 },
      ],
      modes: [
        { value: "new", count: 29 },
        { value: "replacement", count: 8 },
      ],
      budget_bands: [
        { value: "100~200만 원", count: 15 },
        { value: "200~300만 원", count: 9 },
        { value: "100만 원 미만", count: 7 },
        { value: "300만 원 이상", count: 6 },
      ],
      quoted_not_confirmed: 6,
      confirmed: 11,
      stopped_at: [
        { value: "부품 후보 조회 · 대기", count: 8 },
        { value: "상담 조건 분석 · 대기", count: 6 },
        { value: "현재 가격으로 견적 계산 · 실패", count: 2 },
        { value: "선택 부품 호환성 검사 · 대기", count: 2 },
      ],
      issue_kinds: [
        { value: "human_requested", count: 4 },
        { value: "system_failure", count: 2 },
        { value: "quote_question", count: 1 },
      ],
      satisfaction: null,
      uncollected: [
        "고객 만족도 평가",
        "추천을 고르지 않은 이유",
        "견적 수정 요청 사유",
        "결제로 이어졌는지",
      ],
    } satisfies S["FeedbackSummaryOut"];
  if (path === "/parts") {
    const query = url.searchParams.get("query") ?? "";
    return { items: stock.filter((row) => row.name.includes(query)), next_after: null };
  }
  if (path === "/approvals") return { items: approvals };
  if (path === "/purchase-orders") return purchaseOrders;
  if (path === "/sales/summary")
    return sales((url.searchParams.get("period") as SalesSummary["period"]) ?? "day");
  if (path === "/policy") return policy;
  if (path === "/documents")
    return documents.map(
      ({
        document_id,
        title,
        kind,
        version,
        updated_at,
        index_status,
        chunks,
        cited_in_answers,
      }) => ({
        document_id,
        title,
        kind,
        version,
        updated_at,
        index_status,
        chunks,
        cited_in_answers,
      }),
    );
  if (segments[0] === "documents" && segments[1] === "search") {
    const query = (url.searchParams.get("q") ?? "").trim();
    if (query.length < 2) return [];
    return documents
      .flatMap((doc) =>
        doc.passages
          .filter((passage) => passage.text.includes(query))
          .map((passage) => ({
            document_id: doc.document_id,
            title: doc.title,
            passage_index: passage.index,
            text: passage.text,
            score: 0.8,
          })),
      )
      .slice(0, 5);
  }
  if (segments[0] === "documents" && segments[1]) {
    const doc = documents.find((item) => item.document_id === segments[1]);
    if (!doc) throw new HttpError(404);
    return doc;
  }
  if (path === "/staff") return staff;
  if (path === "/invites") return invites;
  if (path === "/customers")
    return customers.map(
      ({
        customer_id,
        label,
        consultations,
        confirmed_quotes,
        confirmed_amount,
        status,
        last_at,
      }) => ({
        customer_id,
        label,
        consultations,
        confirmed_quotes,
        confirmed_amount,
        status,
        last_at,
      }),
    );
  if (segments[0] === "customers" && segments[1]) {
    const customer = customers.find((item) => item.customer_id === segments[1]);
    if (!customer) throw new HttpError(404);
    return customer;
  }
  if (path === "/quality/runs") return quality;
  if (path === "/voice/summary") return voice;
  throw new HttpError(404);
}

function send(domain: string, url: URL, method: string, body: Record<string, unknown>): unknown {
  const path = url.pathname.replace(`/api/${domain}-admin`, "");
  const segments = path.split("/").filter(Boolean);
  if (path === "/session")
    return method === "DELETE" ? null : domain === "pc" ? SESSION : INTERIOR_SESSION;
  const stockPath =
    (domain === "pc" && segments[0] === "parts") ||
    (domain === "interior" && segments[0] === "items");
  if (domain === "interior" && !stockPath) throw new HttpError(404);
  if (segments[0] === "issues" && method === "PATCH") {
    const issue = issues.find((item) => item.issue_id === Number(segments[1]));
    if (!issue) throw new HttpError(404);
    if (issue.status !== body.expected_status || issue.assignee_id !== body.expected_assignee_id)
      throw new HttpError(409);
    if (body.status) issue.status = body.status as typeof issue.status;
    if (body.assign === "self") {
      issue.assignee_id = 1;
      issue.assignee_label = staffName(1);
    }
    if (body.assign === "release") {
      issue.assignee_id = null;
      issue.assignee_label = null;
    }
    return issue;
  }
  if (segments[0] === "approvals" && segments[2] === "decision") {
    const item = approvals.find((approval) => approval.approval_id === segments[1]);
    if (!item) throw new HttpError(404);
    const decision = body as unknown as ApprovalDecisionIn;
    if (item.version !== decision.expected_version || item.status !== "pending")
      throw new HttpError(409);
    item.status =
      decision.decision === "approve"
        ? "approved"
        : decision.decision === "reject"
          ? "rejected"
          : "reprocess_requested";
    item.decided_at = new Date().toISOString();
    item.decided_by = "예시 관리자";
    item.memo = decision.memo || null;
    item.version += 1;
    item.history = [
      ...item.history,
      {
        at: item.decided_at,
        actor: "human",
        who: "예시 관리자",
        text: `${DECISION_TEXT[decision.decision]}${decision.memo ? ` · ${decision.memo}` : ""}`,
      },
    ];
    if (item.kind === "purchase_order") {
      const order = purchaseOrders.find((po) => po.approval_id === item.approval_id);
      if (order) order.status = decision.decision === "approve" ? "approved" : "rejected";
    }
    return item;
  }
  if (path === "/policy" && method === "PATCH") {
    const update = body as unknown as PolicyUpdateIn;
    if (update.expected_version !== policy.version) throw new HttpError(409);
    const changes = (Object.keys(update.values) as (keyof typeof update.values)[])
      .filter((key) => JSON.stringify(update.values[key]) !== JSON.stringify(policy.values[key]))
      .map((field) => ({
        field,
        from: String(policy.values[field]),
        to: String(update.values[field]),
      }));
    policy = {
      ...policy,
      version: policy.version + 1,
      effective_at: new Date().toISOString(),
      values: update.values,
      history: [
        { version: policy.version + 1, at: new Date().toISOString(), who: "예시 관리자", changes },
        ...policy.history,
      ],
    };
    return policy;
  }
  if (segments[0] === "staff" && method === "PATCH") {
    const member = staff.find((item) => item.account_id === Number(segments[1]));
    if (!member) throw new HttpError(404);
    if (member.me && ("role" in body || "active" in body)) throw new HttpError(422);
    if (body.expected_version !== member.version) throw new HttpError(409);
    const changes: Record<string, unknown> = { ...body };
    delete changes.expected_version;
    Object.assign(member, changes, { version: member.version + 1 });
    return member;
  }
  if (path === "/invites" && method === "POST") {
    const invite: StaffInvite = {
      code: `EX-${Math.random().toString(36).slice(2, 6).toUpperCase()}`,
      role: body.role as StaffInvite["role"],
      department: String(body.department),
      expires_at: new Date(Date.now() + Number(body.days ?? 7) * 86_400_000).toISOString(),
      used: false,
    };
    invites.unshift(invite);
    return invite;
  }
  if (segments[0] === "documents") {
    const save = body as unknown as DocumentSaveIn;
    const existing = segments[1]
      ? documents.find((doc) => doc.document_id === segments[1])
      : undefined;
    if (segments[1] && !existing) throw new HttpError(404);
    if (existing && save.expected_version !== existing.version) throw new HttpError(409);
    const passages = splitPassages(save.body);
    const doc: CompanyDocumentDetail = {
      document_id: existing?.document_id ?? `doc-${documents.length + 1}`,
      title: save.title,
      kind: save.kind,
      version: (existing?.version ?? 0) + 1,
      updated_at: new Date().toISOString(),
      index_status: "pending",
      chunks: passages.length,
      cited_in_answers: existing?.cited_in_answers ?? 0,
      passages,
    };
    if (existing) Object.assign(existing, doc);
    else documents.unshift(doc);
    return doc;
  }
  if (stockPath && segments[2] === "stock") {
    const rows = domain === "pc" ? stock : furnitureStock;
    const row = rows.find((item) => item.part_id === segments[1]);
    if (!row) throw new HttpError(404);
    if (row.stock_quantity !== body.expected_stock_quantity) throw new HttpError(409);
    row.stock_quantity = body.stock_quantity as number;
    return row;
  }
  throw new HttpError(404);
}

const DECISION_TEXT = { approve: "승인", reject: "반려", reprocess: "다시 처리 요청" } as const;

/** 600자 안쪽, 빈 줄·제목 경계로 나눈다. 서버 분할 규칙이 정해지면 그쪽을 따른다. */
function splitPassages(text: string) {
  const blocks = text
    .split(/\n\s*\n|(?=^##\s)/m)
    .map((block) => block.trim())
    .filter(Boolean);
  const passages: { index: number; text: string }[] = [];
  for (const block of blocks) {
    for (let start = 0; start < block.length; start += 600)
      passages.push({ index: passages.length + 1, text: block.slice(start, start + 600) });
  }
  return passages;
}

let installed = false;

/** 관리자 API 와 서버 상태 확인만 가로챈다. 나머지 요청은 그대로 보낸다. */
export function installPreviewFetch() {
  if (installed) return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, window.location.origin);
    if (url.pathname === "/api/health")
      return Response.json({ status: "ok", mode: "catalog", database: "ok" });
    const match = url.pathname.match(/^\/api\/(pc|interior)-admin(\/.*)?$/);
    if (!match) return original(input, init);
    await new Promise((resolve) => setTimeout(resolve, 180 + Math.random() * 320));
    if (init?.signal?.aborted) throw new DOMException("aborted", "AbortError");
    const method = (init?.method ?? "GET").toUpperCase();
    try {
      const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
      const data = method === "GET" ? read(match[1], url) : send(match[1], url, method, body);
      if (data === null) return new Response(null, { status: 204 });
      return Response.json(structuredClone(data));
    } catch (error) {
      const status = error instanceof HttpError ? error.status : 500;
      return Response.json({ detail: "예시 서버 오류" }, { status });
    }
  };
}
