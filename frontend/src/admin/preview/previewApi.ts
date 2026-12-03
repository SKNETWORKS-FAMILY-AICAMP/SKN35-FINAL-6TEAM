/**
 * 화면 견본 서버. 개발 서버의 `?admin-preview` 에서만 불러온다(transport.ts).
 * 관리자 API 요청을 가로채 업종별 예시 자료로 답한다. 모든 값은 화면 확인용 예시이고
 * 실제 기업·고객·판매가 아니다. 쓰기는 이 탭 메모리에서만 바뀐다.
 */
import type {
  ApprovalDecisionIn,
  CompanyDocumentDetail,
  DocumentSaveIn,
  PolicyUpdateIn,
  SalesSummary,
  StaffInvite,
} from "../contracts";
import { INTERIOR_STORE } from "./interiorData";
import { PC_STORE } from "./pcData";
import { ago, id, staffName, type PreviewStore, type S } from "./previewStore";

const STORES: Record<string, PreviewStore> = { pc: PC_STORE, interior: INTERIOR_STORE };

class HttpError extends Error {
  constructor(
    readonly status: number,
    message = "",
  ) {
    super(message);
  }
}

/** 예시의 오늘은 최근 9시간이다. 밤에 열어도 오늘 상담이 비지 않는다 */
const TODAY = 60 * 9;

function summary({ sessions: all, issues }: PreviewStore): S["ConsultationSummaryOut"] {
  const since = ago(TODAY);
  const sessions = all.filter((session) => session.created_at >= since);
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
  const runs: Record<string, number> = {};
  for (const run of sessions.flatMap((session) => session.runs))
    runs[run.status] = (runs[run.status] ?? 0) + 1;
  const quotes = sessions.flatMap((session) => session.quotes);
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
    since,
    include_test: false,
    sessions_total: all.length,
    sessions_today: sessions.length,
    runs_today: runs,
    failed_runs_today: failed.length,
    system_failures_today: failed.length,
    quotes_today: {
      drafted: quotes.filter((quote) => quote.status === "DRAFT").length,
      confirmed: quotes.filter((quote) => quote.status === "CONFIRMED").length,
    },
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

function runsList({ sessions }: PreviewStore): S["RunListRow"][] {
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

function read(domain: string, url: URL): unknown {
  const store = STORES[domain];
  const path = url.pathname.replace(`/api/${domain}-admin`, "");
  const segments = path.split("/").filter(Boolean);
  if (path === "/session") return store.session;
  if (path === "/catalog/health") return store.catalogHealth();
  if (path === "/consultations/summary") return summary(store);
  if (path === "/consultations") return { items: store.sessions.map(rowOf), next_before: null };
  if (segments[0] === "consultations" && segments[1]) {
    const session = store.sessions.find((item) => item.session_id === segments[1]);
    if (!session) throw new HttpError(404);
    return segments[2] === "events" ? session.events : session;
  }
  if (path === "/issues") {
    const openOnly = url.searchParams.get("open_only") !== "false";
    return store.issues.filter((issue) => !openOnly || issue.status !== "done");
  }
  if (path === "/runs") return runsList(store);
  if (path === "/teams/stats")
    return { since: ago(60 * 24 * 7), include_test: false, teams: store.teamStats };
  if (path === "/quotes")
    return store.sessions.flatMap((session) =>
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
  if (path === "/feedback/summary") return store.feedback;
  if (path === `/${store.stockPath}`) {
    const query = url.searchParams.get("query") ?? "";
    return { items: store.stock.filter((row) => row.name.includes(query)), next_after: null };
  }
  if (path === "/approvals") return { items: store.approvals };
  if (path === "/purchase-orders") return store.purchaseOrders;
  if (path === "/sales/summary")
    return store.sales((url.searchParams.get("period") as SalesSummary["period"]) ?? "day");
  if (path === "/policy") return store.policy;
  if (path === "/documents")
    return store.documents.map(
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
    return store.documents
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
    const doc = store.documents.find((item) => item.document_id === segments[1]);
    if (!doc) throw new HttpError(404);
    return doc;
  }
  if (path === "/staff") return store.staff;
  if (path === "/invites") return store.invites;
  if (path === "/customers")
    return store.customers.map(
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
    const customer = store.customers.find((item) => item.customer_id === segments[1]);
    if (!customer) throw new HttpError(404);
    return customer;
  }
  if (path === "/quality/runs") return store.quality;
  if (path === "/voice/summary") return store.voice;
  throw new HttpError(404);
}

function send(domain: string, url: URL, method: string, body: Record<string, unknown>): unknown {
  const store = STORES[domain];
  const { issues, approvals, purchaseOrders, staff, invites, documents } = store;
  const path = url.pathname.replace(`/api/${domain}-admin`, "");
  const segments = path.split("/").filter(Boolean);
  if (path === "/session") return method === "DELETE" ? null : store.session;
  if (segments[0] === "issues" && method === "PATCH") {
    const issue = issues.find((item) => item.issue_id === Number(segments[1]));
    if (!issue) throw new HttpError(404);
    if (issue.status !== body.expected_status || issue.assignee_id !== body.expected_assignee_id)
      throw new HttpError(409);
    if (body.status) issue.status = body.status as typeof issue.status;
    if (body.assign === "self") {
      issue.assignee_id = 1;
      issue.assignee_label = staffName(staff, 1);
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
    if (update.expected_version !== store.policy.version) throw new HttpError(409);
    const changes = (Object.keys(update.values) as (keyof typeof update.values)[])
      .filter(
        (key) => JSON.stringify(update.values[key]) !== JSON.stringify(store.policy.values[key]),
      )
      .map((field) => ({
        field,
        from: String(store.policy.values[field]),
        to: String(update.values[field]),
      }));
    store.policy = {
      ...store.policy,
      version: store.policy.version + 1,
      effective_at: new Date().toISOString(),
      values: update.values,
      history: [
        {
          version: store.policy.version + 1,
          at: new Date().toISOString(),
          who: "예시 관리자",
          changes,
        },
        ...store.policy.history,
      ],
    };
    return store.policy;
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
  if (segments[0] === store.stockPath && segments[2] === "stock") {
    const row = store.stock.find((item) => item.part_id === segments[1]);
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
