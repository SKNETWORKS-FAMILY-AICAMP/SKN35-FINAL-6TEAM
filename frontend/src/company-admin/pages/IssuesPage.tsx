// 상담 이슈(시안 v17): 목록 · 상담 내용과 처리 · 고객/처리 제안/이력. TicketModal은 기업 홈과 위쪽 검색에서 연다.
import { useEffect, useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg, type ChipTone } from "../components/v2";
import {
  deptText,
  agentLabel,
  DEPT_SHORT,
  PRIORITY_LABEL,
  STATUS_LABEL,
  TYPE_LABEL,
  when,
  won,
} from "../format";
import type {
  CustomerDetail,
  Message,
  TeamCode,
  Ticket,
  TicketDetail,
  TicketStatus,
  TicketType,
} from "../types";
import { Modal, PriorityBadge, TypeBadge, Say, Suggestion } from "../ui";
import { useData } from "../useData";

const COLUMNS: TicketStatus[] = ["NEW", "CLASSIFIED", "IN_PROGRESS", "DONE"];
const TEAMS: TeamCode[] = ["CONSULT", "SALES", "STOCK", "DOCS"];

export function TicketModal({
  id,
  onClose,
  onError,
  toast,
  onChanged,
}: {
  id: number;
  onClose: () => void;
  onChanged: () => void;
  /** 쓰지 않는다. 아직 넘겨주는 화면(센터장 등)이 있어 받기만 한다 */
  staff?: PageProps["staff"];
} & Pick<PageProps, "onError" | "toast">) {
  const { data, setData } = useData(
    () => api.get<TicketDetail>(`/api/admin/tickets/${id}`),
    [id],
    onError,
  );
  const [memo, setMemo] = useState("");
  if (!data)
    return (
      <Modal title={`이슈 #${id}`} onClose={onClose}>
        <p className="adm-muted">불러오는 중…</p>
      </Modal>
    );
  const t = data.ticket;

  async function patch(changes: Record<string, unknown>, message: string) {
    try {
      setData(await api.patch<TicketDetail>(`/api/admin/tickets/${id}`, changes));
      toast(message);
      setMemo("");
      onChanged();
    } catch (e) {
      onError(e);
    }
  }

  return (
    <Modal
      title={
        <>
          이슈 #{t.ticket_id} <TypeBadge type={t.type} /> <PriorityBadge priority={t.priority} />
        </>
      }
      onClose={onClose}
      wide
    >
      <div className="adm-ticket">
        <div className="adm-ticket-main">
          <h3>{t.title}</h3>
          <p className="adm-muted">
            고객님 {t.customer}
            {t.customer_status === "BLOCKED" ? " (차단됨)" : ""} · 접수 {when(t.created_at)} · 분류{" "}
            {agentLabel(t.classified_by)}
          </p>

          {data.handoff && (
            <section className="adm-doc">
              <h4>
                📄 전달 요약{" "}
                <small className="adm-muted">
                  전달 에이전트 · {agentLabel(data.handoff.created_by_agent)}
                </small>
              </h4>
              <p>
                <b>고객님 요청</b> {data.handoff.customer_request}
              </p>
              <p>{data.handoff.summary}</p>
              {data.handoff.check_points.length > 0 && (
                <ul className="adm-checks">
                  {data.handoff.check_points.map((c) => (
                    <li key={c}>☐ {c}</li>
                  ))}
                </ul>
              )}
              {data.handoff.result_snapshot.quote && (
                <p className="adm-muted">
                  결제 견적 {data.handoff.result_snapshot.quote.payment_reference} ·{" "}
                  {won(data.handoff.result_snapshot.quote.total_amount)}
                </p>
              )}
            </section>
          )}

          <section className="adm-doc is-agent">
            <h4>🤖 처리 제안</h4>
            <Suggestion text={t.suggestion ?? "제안 없음"} />
            {t.evidence.length > 0 && (
              <ul className="adm-evidence">
                {t.evidence.map((e) => (
                  <li key={e.chunk_key}>
                    <b>[{e.chunk_key}]</b> {e.title}{" "}
                    <small className="adm-muted">· {e.publisher}</small>
                    <q>{e.quote}</q>
                    {e.url && (
                      <a href={e.url} target="_blank" rel="noreferrer">
                        원문
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h4>대화 기록</h4>
            <div className="adm-chat is-compact">
              {data.messages.map((m) => (
                <div
                  key={m.message_id}
                  className={`adm-bubble is-${m.role} ${m.flag_status ? "is-flagged" : ""}`}
                >
                  <span>{m.content}</span>
                </div>
              ))}
            </div>
          </section>
        </div>

        <aside className="adm-ticket-side">
          <h4>처리</h4>
          <dl className="adm-dl">
            <dt>상태</dt>
            <dd>{STATUS_LABEL[t.status]}</dd>
            <dt>넘긴 팀</dt>
            <dd>{deptText(t.department_name ?? "-")}</dd>
          </dl>
          <label className="adm-field">
            상태 변경
            <select
              value={t.status}
              onChange={(e) => patch({ status: e.target.value }, "상태를 바꿨습니다.")}
            >
              {COLUMNS.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </label>
          {/* 담당자 지정은 없앴다. 넘길 팀만 고른다 (2026-12-24) */}
          <label className="adm-field">
            넘길 팀
            <select
              value={t.department_code ?? ""}
              onChange={(e) => patch({ department: e.target.value }, "맡을 팀을 바꿨습니다.")}
            >
              {TEAMS.map((d) => (
                <option key={d} value={d}>
                  {DEPT_SHORT[d]}
                </option>
              ))}
            </select>
          </label>
          <label className="adm-field">
            처리 메모
            <textarea
              rows={3}
              value={memo}
              onChange={(e) => setMemo(e.target.value)}
              placeholder="고객님 안내 내용, 확인 결과"
            />
          </label>
          <button
            type="button"
            className="adm-btn is-block"
            disabled={!memo.trim()}
            onClick={() => patch({ memo }, "메모를 남겼습니다.")}
          >
            메모 남기기
          </button>
          <h4>처리 기록</h4>
          <ol className="adm-logs">
            {data.logs.map((l) => (
              <li key={l.log_id}>
                <b>{l.actor_name}</b> <small className="adm-muted">{when(l.created_at)}</small>
                <br />
                {l.memo}
              </li>
            ))}
          </ol>
        </aside>
      </div>
    </Modal>
  );
}

/** 상담 한 줄. 이슈가 생긴 상담만 ticket_id 를 가진다. */
type ConsultRow = {
  consultation_id: number;
  user_id: number | null;
  purpose: string;
  created_at: string;
  customer: string | null;
  /** 서버가 자료를 보고 판정한 상태 (2026-12-27) */
  state: ConsultState;
  messages: number;
  last_at: string | null;
  quotes: number;
  ticket_id: number | null;
  /** 목록 줄 꼬리표 (2026-12-28). 이슈가 없으면 모두 비어 있다. */
  issue_type: IssueType | null;
  issue_step: IssueStep | null;
  issue_level: IssueLevel | null;
  /** 사전에 걸린 욕설 */
  abusive: number;
  /** 닫힌 상담인지. 상태가 아니라 줄에 붙는 표시다 (2026-12-28). */
  closed: number;
  /** 분류기만 걸려 사람이 봐야 하는 거친 말 */
  rude: number;
};
// 이슈 표(admin_tickets)의 값 그대로. 화면에는 한국어로 바꿔 보인다.
type IssueType = "INQUIRY" | "ISSUE" | "CLAIM" | "ERROR" | "SALES";
type IssueStep = "NEW" | "CLASSIFIED" | "IN_PROGRESS" | "DONE";
type IssueLevel = "LOW" | "NORMAL" | "HIGH" | "URGENT";
const ISSUE_TYPE_LABEL: Record<IssueType, string> = {
  INQUIRY: "문의",
  ISSUE: "이슈",
  CLAIM: "클레임",
  ERROR: "오류",
  SALES: "판매",
};
const ISSUE_TYPE_TONE: Record<IssueType, "blue" | "amber" | "red" | "green" | "gray"> = {
  INQUIRY: "blue",
  ISSUE: "amber",
  CLAIM: "red",
  ERROR: "red",
  SALES: "green",
};
const ISSUE_STEP_LABEL: Record<IssueStep, string> = {
  NEW: "새로 들어옴",
  CLASSIFIED: "분류됨",
  IN_PROGRESS: "처리 중",
  DONE: "끝남",
};
// 'done'(종결)은 2026-12-28 에 상태에서 빠졌다. 탭으로는 남지만 줄의 상태는 아니다.
type ConsultState = "live" | "stalled" | "quoted" | "purchased" | "done" | "unanswered" | "blank";
// 이름은 상담 도구들이 쓰는 말을 따랐다 (2026-12-28).
// Zendesk 의 '신규'(아직 아무 조치 없음), 채널톡의 '종료됨' 과 같은 뜻이다.
// '응대 중' 이라 하지 않는다: 우리 상담은 실시간이 아니라 최근에 말이 오갔을 뿐이다.
const STATE_LABEL: Record<ConsultState, string> = {
  live: "응대 중",
  stalled: "응대 보류",
  quoted: "견적 발행",
  purchased: "구매 확정",
  done: "종결",
  unanswered: "접수 완료",
  blank: "미접수",
};
const STATE_TONE: Record<ConsultState, ChipTone> = {
  live: "blue",
  stalled: "amber",
  quoted: "green",
  purchased: "green",
  done: "gray",
  unanswered: "red",
  blank: "gray",
};
type ConsultCounts = {
  all: number;
  live: number;
  stalled: number;
  quoted: number;
  purchased: number;
  done: number;
  unanswered: number;
  blank: number;
  issue: number;
  /** 오늘 들어온 상담. 기간 고르기와 상관없이 늘 오늘 수다 (2026-12-28). */
  today: number;
  /** 이슈 갈래별 수 (2026-12-28). */
  "issue:ABUSE": number;
  "issue:CLAIM": number;
  "issue:INQUIRY": number;
  "issue:ISSUE": number;
  "issue:ERROR": number;
  "issue:SALES": number;
  quote: number;
  "quote:BOUGHT": number;
  "quote:NOT": number;
};
type ConsultList = { items: ConsultRow[]; counts: ConsultCounts };
type ConsultFilter = ConsultState | "" | "issue" | IssueFilter | QuoteFilter | "done" | "today";
// 견적서가 나온 상담. 구매까지 갔는지로 더 좁힌다 (2026-12-28).
type QuoteFilter = "quote" | "quote:BOUGHT" | "quote:NOT";
// 이슈 안에서 더 좁혀 보는 값 (2026-12-28 사용자 지시).
type IssueFilter =
  "issue:ABUSE" | "issue:CLAIM" | "issue:INQUIRY" | "issue:ISSUE" | "issue:ERROR" | "issue:SALES";
const ISSUE_FILTERS: [IssueFilter, string][] = [
  ["issue:ABUSE", "비속어 감지"],
  ["issue:CLAIM", "클레임"],
  ["issue:INQUIRY", "문의"],
  ["issue:ERROR", "오류"],
  ["issue:ISSUE", "이슈"],
  ["issue:SALES", "판매"],
];
// 상태는 서버가 자료를 보고 판정한다 (2026-12-27, 12-28 다시 나눔).
// "진행 중"이라는 말은 쓰지 않는다: 고객이 상담을 끝낼 길이 사실상 없어
// 안 끝난 상담이 모두 그렇게 보였다.
// '신규 접수'는 고객이 설문(예산·용도)을 냈는데 우리가 한 마디도 안 한 것이다.
// '미작성'은 설문도 대화도 없는 것이다.
// 순서는 사용자 지시(2026-12-28): 지금 말이 오가는 것과 돈이 걸린 것을 먼저 본다.
// 탭이 너무 많아 분간이 안 된다는 지적에 따라 둘로 나눴다 (2026-12-28 사용자 지시).
// 앞줄은 손이 가야 하는 것만. 나머지는 '전체' 옆 '더 보기' 를 눌러야 나온다.
// 콜센터에서 쓰는 말로 맞췄다 (2026-12-28 사용자 지시).
// 응대 중 = 지금 말이 오가는 것, 접수 완료 = 신청서만 들어오고 응대 전,
// 견적 발행 = 견적서가 나간 것, 구매 확정 = 결제까지 끝난 것.
const CONSULT_FILTERS: [ConsultFilter, string][] = [
  // 첫 칸은 위 숫자 칸의 '오늘 상담' 과 같은 수여야 한다 (2026-12-28 사용자 지적).
  ["today", "오늘 상담"],
  ["live", "응대 중"],
  ["issue", "이슈"],
  ["purchased", "구매 확정"],
  ["quote", "견적 발행"],
  ["unanswered", "접수 완료"],
  ["", "전체"],
];
// 굳이 처리할 일이 없는 것들. 평소에는 접어 둔다.
const MORE_FILTERS: [ConsultFilter, string][] = [
  ["stalled", "응대 보류"],
  ["done", "종결"],
  ["blank", "미접수"],
];
// 견적 발행 탭 안에서 더 좁혀 본다. 지금 자료는 견적과 구매가 늘 함께 일어난다.
const QUOTE_FILTERS: [ConsultFilter, string][] = [
  ["quote:BOUGHT", "구매까지"],
  ["quote:NOT", "구매 전"],
];

const COUNT_KEY: Record<ConsultFilter, keyof ConsultCounts> = {
  "": "all",
  live: "live",
  stalled: "stalled",
  quoted: "quoted",
  done: "done",
  purchased: "purchased",
  unanswered: "unanswered",
  blank: "blank",
  issue: "issue",
  "issue:ABUSE": "issue:ABUSE",
  "issue:CLAIM": "issue:CLAIM",
  "issue:INQUIRY": "issue:INQUIRY",
  "issue:ISSUE": "issue:ISSUE",
  "issue:ERROR": "issue:ERROR",
  "issue:SALES": "issue:SALES",
  today: "today",
  quote: "quote",
  "quote:BOUGHT": "quote:BOUGHT",
  "quote:NOT": "quote:NOT",
};

const TYPE_TONE: Record<TicketType, ChipTone> = {
  INQUIRY: "gray",
  ERROR: "red",
  ISSUE: "blue",
  CLAIM: "amber",
  SALES: "green",
};
const STATUS_TONE: Record<TicketStatus, ChipTone> = {
  NEW: "red",
  CLASSIFIED: "amber",
  IN_PROGRESS: "blue",
  DONE: "gray",
};

type PaneProps = { onChanged: () => void } & Pick<PageProps, "go" | "toast" | "onError">;

// --- 상담 하나를 깊게 보는 칸 (2026-12-28) -------------------------------------
// 센터장 화면은 승인·반려·차단 같은 결재를 맡는다. 여기는 상담 하나를 두고
// 고객이 낸 설문, 같은 고객의 지난 상담, 다시 연락할 날짜, 쌓이는 메모를 다룬다.

type SurveyRow = { label: string; value: string };
type PastRow = {
  consultation_id: number;
  purpose: string;
  created_at: string;
  state: ConsultState;
  messages: number;
};
type Followup = {
  consultation_id: number;
  due_on: string;
  reason: string;
  done_at: string | null;
  updated_by: string;
  updated_at: string;
};
type NoteRow = { note_id: number; body: string; written_by: string; written_at: string };
type ChatRow = {
  chat_id: number;
  role: "staff" | "ai";
  body: string;
  said_by: string;
  said_at: string;
};
type ConsultDetail = {
  consultation_id: number;
  customer: string;
  survey: SurveyRow[];
  past: PastRow[];
  followup: Followup | null;
  notes: NoteRow[];
  chat: ChatRow[];
  /** 이 상담에서 나온 견적서. 없으면 null (2026-12-28). */
  quote: Quote | null;
};

// 오늘 날짜를 'YYYY-MM-DD' 로. 기간 고르기의 기본값으로 쓴다 (2026-12-28).
function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** 상담이 들어온 날로 거르기. 빠른 단추와 날짜 칸을 함께 둔다. */
function RangeBar({
  since,
  until,
  oldest,
  order,
  onPick,
  onOrder,
}: {
  since: string;
  until: string;
  oldest: boolean;
  onPick: (since: string, until: string) => void;
  onOrder: (how: "priority" | "suggest" | "new" | "old") => void;
  order: string;
}) {
  const all = !since && !until;
  const isToday = since === today() && until === today();
  const isWeek = since === daysAgo(6) && until === today();
  return (
    <div className="range">
      <b>기간</b>
      <button
        type="button"
        className={isToday ? "on" : ""}
        onClick={() => onPick(today(), today())}
      >
        오늘
      </button>
      <button
        type="button"
        className={isWeek ? "on" : ""}
        onClick={() => onPick(daysAgo(6), today())}
      >
        최근 7일
      </button>
      <button type="button" className={all ? "on" : ""} onClick={() => onPick("", "")}>
        전체
      </button>
      <input
        type="date"
        value={since}
        aria-label="시작 날짜"
        onChange={(e) => onPick(e.target.value, until)}
      />
      <small>부터</small>
      <input
        type="date"
        value={until}
        aria-label="끝 날짜"
        onChange={(e) => onPick(since, e.target.value)}
      />
      <small>까지</small>
      <span className="gap" />
      {/* 차례 묶음은 한 덩어리로 둔다. 낱개로 흩어지면 줄이 쪼개져 보기 나쁘다
          (2026-12-28 사용자 지적, R21). */}
      <span className="orderset">
        <b>차례</b>
        {/* 긴급·추천은 순위, 오름·내림은 날짜 순 (2026-12-28 사용자 확인).
            긴급: 욕설 → 급한 이슈 → 높은 이슈 → 최근 순. */}
        <button
          type="button"
          className={order === "priority" ? "on" : ""}
          onClick={() => onOrder("priority")}
        >
          긴급
        </button>
        {/* 추천: 상담 관리 에이전트가 남긴 판단(이슈 등급·말 검토·구매 전 견적·
            답 없는 상담·기다린 날)을 점수로 모아 매긴 차례. */}
        <button
          type="button"
          className={order === "suggest" ? "on" : ""}
          onClick={() => onOrder("suggest")}
        >
          추천
        </button>
        <button
          type="button"
          className={order === "" && !oldest ? "on" : ""}
          onClick={() => onOrder("new")}
        >
          내림차순
        </button>
        <button
          type="button"
          className={order === "" && oldest ? "on" : ""}
          onClick={() => onOrder("old")}
        >
          오름차순
        </button>
      </span>
    </div>
  );
}

/** 지난 상담을 오른쪽 접는 칸으로 (2026-12-28).
    고객 대화가 길면 대화 밑이 너무 멀어져, 오른쪽으로 옮긴다. */
function PastFold({ rows, onOpen }: { rows: PastRow[]; onOpen: (id: number) => void }) {
  const summary = rows.length ? `${rows.length}건` : "없음";
  return (
    <Fold title="이 고객님의 지난 상담" summary={summary}>
      {rows.length === 0 ? (
        <p className="pad">
          <small>지난 상담이 없습니다.</small>
        </p>
      ) : (
        <ul className="plain pad">
          {rows.slice(0, 8).map((r) => (
            <li key={r.consultation_id}>
              <button type="button" className="linklike" onClick={() => onOpen(r.consultation_id)}>
                <Chip tone={STATE_TONE[r.state]}>{STATE_LABEL[r.state]}</Chip>{" "}
                <small>
                  {r.purpose} {when(r.created_at)} · 대화 {r.messages}개
                </small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}

type QuoteItem = { name: string; quantity: number; unit_price: number };
type Quote = {
  quote_id: number;
  consultation_type: string | null;
  currency: string | null;
  total_amount: number | null;
  paid_at: string | null;
  payment_reference: string | null;
  created_at: string;
  items: QuoteItem[];
};

const BUILD_LABEL: Record<string, string> = {
  NEW_BUILD: "새로 맞춤",
  UPGRADE: "부품 바꿈",
  REPAIR: "고장 수리",
};

/** 이 상담에서 나온 견적서 (2026-12-28 사용자 지시).

    지금까지는 설문만 보였다. 견적서가 발행된 상담은 품목과 금액을 함께 본다.
    결제 시각이 있으면 구매까지 간 것이므로 그렇게 적는다. */
function QuoteFold({ quote }: { quote: Quote | null }) {
  if (!quote) return null;
  const won = (n: number | null) => (n == null ? "—" : `${Math.round(n).toLocaleString()}원`);
  // 설문과 같은 2칸 표로 맞춘다. 품목만 따로 아래에 둔다 (2026-12-28 사용자 요청).
  const facts: [string, string][] = [
    ["종류", BUILD_LABEL[quote.consultation_type ?? ""] ?? (quote.consultation_type || "—")],
    ["발행한 날", when(quote.created_at)],
  ];
  if (quote.paid_at) facts.push(["구매한 날", when(quote.paid_at)]);
  facts.push(["품목 수", `${quote.items.length}개`]);
  facts.push(["합계", won(quote.total_amount)]);
  return (
    <Fold
      title={quote.paid_at ? "구매한 견적서" : "발행한 견적서"}
      summary={`${won(quote.total_amount)} · ${quote.items.length}개 품목`}
    >
      <table className="fold-table">
        <tbody>
          {facts.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td className={k === "합계" ? "big" : undefined}>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <table className="fold-table parts">
        <thead>
          <tr>
            <th scope="col">품목</th>
            <th scope="col">수량</th>
            <th scope="col">금액</th>
          </tr>
        </thead>
        <tbody>
          {quote.items.map((it, i) => (
            <tr key={i}>
              <td>{it.name}</td>
              <td className="num">{it.quantity}</td>
              <td className="num">{won(it.unit_price * it.quantity)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Fold>
  );
}

/** 이 상담을 두고 AI 와 주고받는 칸 (2026-12-28).

    사용자 말 그대로: "메세지를 보내는게 버튼처럼 호출이다".
    보내기 한 번이 AI 호출 한 번이라 요금이 든다. 자동으로 부르지 않는다. */
const ASK_HINTS = [
  "이 고객이 왜 안 샀을까?",
  "견적을 이렇게만 한 까닭은?",
  "다음에 뭘 하면 좋을까?",
  "이 상담 요약해 줘",
];

function AiChat({
  rows,
  busy,
  error,
  onAsk,
}: {
  rows: ChatRow[];
  busy: boolean;
  error: string;
  onAsk: (body: string) => void;
}) {
  const [text, setText] = useState("");
  // 팝업으로 띄운다. 말을 보내면 열린 채로 둔다 (2026-12-28 사용자 요청).
  const [open, setOpen] = useState(false);
  const send = (body: string) => {
    const said = body.trim();
    if (!said || busy) return;
    setText("");
    onAsk(said);
  };
  if (!open) {
    // 평소에는 띠 한 줄만. 자리를 거의 안 먹는다 (2026-12-28 사용자 요청).
    return (
      <button type="button" className="box aibar" onClick={() => setOpen(true)}>
        <b>상담 관리 에이전트</b>
        <small>
          {rows.length ? `주고받은 말 ${rows.length / 2}번` : "이 상담을 보고 답해 줍니다"}
        </small>
        <span className="act">열기</span>
      </button>
    );
  }
  return (
    <div className="aiwrap" role="dialog" aria-label="상담 관리 에이전트">
      <button type="button" className="aiveil" aria-label="닫기" onClick={() => setOpen(false)} />
      <section className="box aichat">
        <h4>
          상담 관리 에이전트 <small>이 상담을 보고 답하고, 할 일을 알려 줍니다</small>
          <button type="button" className="aiclose" onClick={() => setOpen(false)}>
            닫기
          </button>
        </h4>
        {/* 나눈 말이 없으면 이 칸을 아예 그리지 않는다. 머리말과 입력칸만 남아 작다
          (2026-12-28 사용자 요청). */}
        {(rows.length > 0 || busy) && (
          <div className="aitalk">
            {rows.map((c) => (
              <p key={c.chat_id} className={c.role === "staff" ? "mine" : "theirs"}>
                <small>
                  {c.role === "staff" ? c.said_by || "직원" : "AI"} · {when(c.said_at)}
                </small>
                <span>{c.body}</span>
              </p>
            ))}
            {busy && <p className="theirs waiting">살펴보는 중…</p>}
          </div>
        )}
        {error && (
          <p className="pad">
            <small className="bad">{error}</small>
          </p>
        )}
        <div className="aihints">
          {ASK_HINTS.map((h) => (
            <button key={h} type="button" disabled={busy} onClick={() => send(h)}>
              {h}
            </button>
          ))}
        </div>
        <form
          className="aisend"
          onSubmit={(e) => {
            e.preventDefault();
            send(text);
          }}
        >
          <input
            value={text}
            disabled={busy}
            aria-label="AI 에게 물어보기"
            placeholder="이 상담에 대해 물어보세요 (예: 이 고객이 왜 안 샀을까?)"
            onChange={(e) => setText(e.target.value)}
          />
          <button type="submit" className="act" disabled={busy || !text.trim()}>
            {busy ? "…" : "보내기"}
          </button>
        </form>
      </section>
    </div>
  );
}

/** 접었다 펼치는 칸. 접힌 줄에도 요약이 보여 무엇이 들었는지 바로 안다. */
function Fold({
  title,
  summary,
  children,
}: {
  title: string;
  summary: string;
  children: React.ReactNode;
}) {
  // 접힌 채로 연다. 접힌 줄에 요약이 있어 무엇이 들었는지 이미 보인다 (2026-12-28).
  return (
    <details className="box fold">
      <summary>
        <b>{title}</b>
        <small>{summary}</small>
      </summary>
      {children}
    </details>
  );
}

/** 고객이 상담 첫머리에 채운 설문. 대화가 없는 상담에서는 이것이 유일한 단서다. */
function SurveyFold({ rows }: { rows: SurveyRow[] }) {
  const money = rows.find((r) => r.label === "예산");
  const use = rows.find((r) => r.label === "쓸 곳");
  const summary = rows.length
    ? [money?.value, use?.value].filter(Boolean).join(" · ") || `${rows.length}개 항목`
    : "낸 설문 없음";
  return (
    <Fold title="고객님이 낸 설문" summary={summary}>
      {rows.length ? (
        <table className="fold-table">
          <tbody>
            {rows.map((r) => (
              <tr key={r.label}>
                <th scope="row">{r.label}</th>
                <td>{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="pad">
          <small>이 상담에는 설문이 없습니다.</small>
        </p>
      )}
    </Fold>
  );
}

/** 언제 다시 연락할지. 날짜를 비우고 저장하면 지워진다. */
function FollowupFold({
  value,
  onSave,
  onDone,
}: {
  value: Followup | null;
  onSave: (due: string, reason: string) => void;
  onDone: () => void;
}) {
  const [due, setDue] = useState(value?.due_on ?? "");
  const [reason, setReason] = useState(value?.reason ?? "");
  useEffect(() => {
    setDue(value?.due_on ?? "");
    setReason(value?.reason ?? "");
  }, [value]);
  const waiting = Boolean(value && !value.done_at);
  const summary = !value
    ? "잡은 날 없음"
    : value.done_at
      ? `${value.due_on} · 연락 마침`
      : `${value.due_on} 예정`;
  return (
    <Fold title="다시 연락할 날" summary={summary}>
      <div className="pad">
        <label>
          날짜
          <input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
        <label>
          왜 연락하는지
          <input
            value={reason}
            placeholder="예: 견적 다시 보내기"
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <button type="button" className="act" onClick={() => onSave(due, reason)}>
          저장
        </button>
        {waiting && (
          <button type="button" className="act" onClick={onDone}>
            연락 마침
          </button>
        )}
      </div>
    </Fold>
  );
}

/** 메모를 덮어쓰지 않고 쌓는다. 누가 언제 적었는지 남는다. */
function NotesFold({ rows, onAdd }: { rows: NoteRow[]; onAdd: (body: string) => void }) {
  const [draft, setDraft] = useState("");
  const summary = rows.length
    ? `${rows.length}개 · 마지막 ${when(rows[0].written_at)}`
    : "아직 없음";
  return (
    <Fold title="메모" summary={summary}>
      <div className="pad">
        <textarea
          rows={2}
          value={draft}
          placeholder="확인한 것이나 안내한 내용"
          onChange={(e) => setDraft(e.target.value)}
        />
        <button
          type="button"
          className="act"
          onClick={() => {
            if (!draft.trim()) return;
            onAdd(draft.trim());
            setDraft("");
          }}
        >
          메모 남기기
        </button>
      </div>
      <ul className="pad plain notes">
        {rows.map((n) => (
          <li key={n.note_id}>
            <small>
              {n.written_by || "직원"} · {when(n.written_at)}
            </small>
            <p>{n.body}</p>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

/** 같은 고객님의 다른 상담. 대화 아래에 두고, 최근 3건만 먼저 보여 준다. */
function PastBar({ rows, onOpen }: { rows: PastRow[]; onOpen: (id: number) => void }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return null;
  const shown = all ? rows : rows.slice(0, 3);
  return (
    <section className="box past">
      <h4>
        이 고객님의 지난 상담 {rows.length}건
        {rows.length > 3 && (
          <button type="button" className="linklike more" onClick={() => setAll(!all)}>
            {all ? "접기" : "전체 보기"}
          </button>
        )}
      </h4>
      <ul className="plain">
        {shown.map((r) => (
          <li key={r.consultation_id}>
            <button type="button" className="linklike" onClick={() => onOpen(r.consultation_id)}>
              <Chip tone={STATE_TONE[r.state]}>{STATE_LABEL[r.state]}</Chip> {r.purpose}{" "}
              <small>
                {when(r.created_at)} · 대화 {r.messages}개
              </small>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * 이슈가 생기지 않은 보통 상담을 보여 준다. 팀 상담 대부분이 여기에 해당한다.
 * 처리할 것이 없으므로 대화와 고객님 정보만 보여 주고, 처리 버튼은 두지 않는다. (2026-12-24)
 */
function ConsultPane({
  row,
  onError,
  go,
  onOpen,
}: {
  row: ConsultRow;
  onError: PageProps["onError"];
  go: PageProps["go"];
  onOpen: (id: number) => void;
}) {
  const { data } = useData(
    () => api.get<Message[]>(`/api/admin/consultations/${row.consultation_id}/messages`),
    [row.consultation_id],
    onError,
  );
  const messages = data ?? [];
  // 대화가 길면 아래가 너무 멀어진다. 그때는 지난 상담을 오른쪽으로 보낸다 (2026-12-28).
  const longTalk = messages.length > 6;
  // 상담 하나를 깊게 보는 칸 (2026-12-28)
  const { data: more, reload } = useData(
    () => api.get<ConsultDetail>(`/api/admin/consultations/${row.consultation_id}/detail`),
    [row.consultation_id],
    onError,
  );
  const saveFollowup = async (due: string, reason: string) => {
    await api.put(`/api/admin/consultations/${row.consultation_id}/followup`, {
      due_on: due,
      reason,
    });
    reload();
  };
  const finishFollowup = async () => {
    await api.post(`/api/admin/consultations/${row.consultation_id}/followup/done`, {});
    reload();
  };
  const addNote = async (body: string) => {
    await api.post(`/api/admin/consultations/${row.consultation_id}/notes`, { body });
    reload();
  };
  // 보내기 한 번이 AI 호출 한 번이다. 요금이 들어 자동으로 부르지 않는다 (2026-12-28).
  const [busy, setBusy] = useState(false);
  const [aiError, setAiError] = useState("");
  const ask = async (body: string) => {
    setBusy(true);
    setAiError("");
    try {
      await api.post(`/api/admin/consultations/${row.consultation_id}/ask`, { body });
      reload();
    } catch (error) {
      setAiError(error instanceof Error ? error.message : "AI 를 부르지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className="csmid">
        <section className="box csmain">
          <div className="cstop">
            <b>{row.customer}</b> <Chip tone={STATE_TONE[row.state]}>{STATE_LABEL[row.state]}</Chip>{" "}
            <small>
              {row.purpose} · {when(row.created_at)}
            </small>
          </div>
          <ul className="talk">
            {messages.map((m) => (
              <li key={m.message_id} className={m.role === "user" ? "user" : "assistant"}>
                <small>
                  {m.role === "user" ? (row.customer ?? "고객님") : "AI 상담"} ·{" "}
                  {when(m.created_at)}
                </small>
                <p>{m.content}</p>
              </li>
            ))}
            {!messages.length && (
              <li className="user">
                <p>
                  {data
                    ? more?.survey?.length
                      ? "아직 오간 대화가 없습니다. 고객이 낸 설문은 오른쪽에 있습니다."
                      : "이 상담에는 설문도 대화도 없습니다."
                    : "불러오는 중…"}
                </p>
              </li>
            )}
          </ul>
        </section>
        <AiChat rows={more?.chat ?? []} busy={busy} error={aiError} onAsk={ask} />
        {/* 고객 대화가 길면 지난 상담이 화면 밖으로 밀린다. 그때는 오른쪽으로 보낸다
            (2026-12-28 사용자 선택). 기준은 주고받은 말 6줄. */}
        {!longTalk && <PastBar rows={more?.past ?? []} onOpen={onOpen} />}
      </div>
      <div className="csside">
        {longTalk && <PastFold rows={more?.past ?? []} onOpen={onOpen} />}
        <section className="box">
          <h2>고객님</h2>
          <dl className="pad">
            <dt>이름</dt>
            <dd>{row.customer}</dd>
            <dt>이 고객님의 견적</dt>
            <dd>{row.quotes}건</dd>
            <dt>이 상담의 대화</dt>
            <dd>{row.messages}개</dd>
          </dl>
          {/* 욕설이 나온 고객은 차단 검토 대상이다 (2026-12-28 사용자 지시).
              차단은 고객 정보 화면에서 한다. 여기서는 알리고 보내 준다. */}
          {row.abusive ? (
            <p className="pad warn">
              <b>차단 검토 대상</b>
              <small>이 고객님의 말에 욕설이 있습니다. 고객 정보에서 차단을 정해 주세요.</small>
            </p>
          ) : null}
          {row.user_id && (
            <div className="pad">
              <button
                type="button"
                className="act"
                onClick={() => go("customers", `?customer=${row.user_id}`)}
              >
                {row.abusive ? "차단 검토하러 가기" : "고객 정보 열기"}
              </button>
            </div>
          )}
        </section>
        <SurveyFold rows={more?.survey ?? []} />
        <QuoteFold quote={more?.quote ?? null} />
        <FollowupFold
          value={more?.followup ?? null}
          onSave={saveFollowup}
          onDone={finishFollowup}
        />
        <NotesFold rows={more?.notes ?? []} onAdd={addNote} />
      </div>
    </>
  );
}

/**
 * 고객 관리에서 여는 팝업. 센터장 팝업(TicketModal)과 달리 '이 고객'이 중심이다.
 * 이 상담 하나가 아니라 같은 고객의 다른 상담·이슈·발행 견적까지 한자리에서 본다.
 * (2026-12-24 사용자 결정: 센터장은 오늘 정할 것, 고객 관리는 고객 전체)
 */
function CaseModal({
  ticket,
  detail,
  customer,
  onClose,
  go,
}: {
  ticket: Ticket;
  detail: TicketDetail;
  customer: CustomerDetail | null;
  onClose: () => void;
  go: PageProps["go"];
}) {
  const others = (customer?.consultations ?? []).filter((c) => c.ticket_id !== ticket.ticket_id);
  const openFlags = (customer?.flags ?? []).filter((f) => f.status !== "DISMISSED");
  return (
    <Modal
      title={
        <>
          {ticket.customer} 고객님 <TypeBadge type={ticket.type} />{" "}
          <PriorityBadge priority={ticket.priority} />
        </>
      }
      onClose={onClose}
      wide
    >
      <div className="adm-ticket">
        <div className="adm-ticket-main">
          <h3>
            #{ticket.ticket_id} {ticket.title}
          </h3>
          <p className="adm-muted">
            접수 {when(ticket.created_at)} · 분류 {agentLabel(ticket.classified_by)}
          </p>
          {detail.handoff && (
            <section className="adm-doc">
              <h4>전달 요약</h4>
              <p>
                <b>고객님 요청</b> {detail.handoff.customer_request}
              </p>
              <p>{detail.handoff.summary}</p>
              {detail.handoff.check_points.length > 0 && (
                <ul className="adm-checks">
                  {detail.handoff.check_points.map((c) => (
                    <li key={c}>☐ {c}</li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <section className="adm-doc is-agent">
            <h4>처리 제안</h4>
            <Suggestion text={ticket.suggestion ?? "제안 없음"} />
            {ticket.evidence.length > 0 && (
              <ul className="adm-evidence">
                {ticket.evidence.map((e) => (
                  <li key={e.chunk_key}>
                    <b>[{e.chunk_key}]</b> {e.title}{" "}
                    <small className="adm-muted">· {e.publisher}</small>
                    <q>{e.quote}</q>
                    {e.url && (
                      <a href={e.url} target="_blank" rel="noreferrer">
                        원문
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section>
            <h4>이 상담의 대화</h4>
            <div className="adm-chat is-compact">
              {detail.messages.map((m) => (
                <div
                  key={m.message_id}
                  className={`adm-bubble is-${m.role} ${m.flag_status ? "is-flagged" : ""}`}
                >
                  <span>{m.content}</span>
                </div>
              ))}
            </div>
          </section>
        </div>

        <aside className="adm-ticket-side">
          <h4>이 손님</h4>
          <dl className="adm-dl">
            <dt>상담</dt>
            <dd>{customer ? `${customer.consultations.length}건` : "-"}</dd>
            <dt>발행 견적</dt>
            <dd>{customer ? `${customer.quotes.length}건` : "-"}</dd>
            <dt>비속어 기록</dt>
            <dd>{customer ? `${openFlags.length}건` : "-"}</dd>
            <dt>상태</dt>
            <dd>{ticket.customer_status === "BLOCKED" ? "차단됨" : "정상"}</dd>
          </dl>
          {ticket.user_id && (
            <button
              type="button"
              className="adm-btn"
              onClick={() => {
                onClose();
                go("customers", `?customer=${ticket.user_id}`);
              }}
            >
              고객 정보 열기
            </button>
          )}

          <h4>같은 손님의 다른 상담</h4>
          {others.length ? (
            <ul className="adm-mini">
              {others.slice(0, 6).map((c) => (
                <li key={c.consultation_id}>
                  <b>{c.purpose}</b>
                  <small className="adm-muted">
                    {when(c.started_at)}
                    {c.ticket_id ? ` · 이슈 #${c.ticket_id}` : " · 이슈 없음"}
                  </small>
                </li>
              ))}
            </ul>
          ) : (
            <p className="adm-muted">다른 상담이 없습니다.</p>
          )}

          <h4>발행된 견적</h4>
          {customer?.quotes.length ? (
            <ul className="adm-mini">
              {customer.quotes.slice(0, 6).map((q) => (
                <li key={String(q.quote_id)}>
                  <b>{won(q.total_amount)}</b>
                  <small className="adm-muted">
                    {q.payment_reference} · {when(q.paid_at)}
                  </small>
                </li>
              ))}
            </ul>
          ) : (
            <p className="adm-muted">발행된 견적이 없습니다.</p>
          )}

          <h4>이 이슈 처리 기록</h4>
          <ul className="adm-mini">
            {[...detail.logs].reverse().map((l) => (
              <li key={l.log_id}>
                <b>{l.memo ?? l.action}</b>
                <small className="adm-muted">
                  {when(l.created_at)} · {l.actor_name}
                </small>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </Modal>
  );
}

/**
 * 센터장이 여기서 하는 일은 둘뿐이다. 확인하고 닫거나, 조치할 팀에 넘기거나.
 * 메모를 적거나 근거를 보며 판단할 때는 '상세 처리'를 연다. (2026-12-24 사용자 결정)
 */
function WorkForm({
  ticket,
  onSave,
  onDetail,
}: {
  ticket: Ticket;
  onSave: (changes: Record<string, unknown>) => Promise<boolean>;
  onDetail: () => void;
}) {
  const [team, setTeam] = useState<TeamCode | "">(ticket.department_code ?? "");
  const [message, setMessage] = useState("");
  const done = ticket.status === "DONE";

  async function finish() {
    if (done) {
      setMessage("이미 끝난 이슈입니다.");
      return;
    }
    await onSave({ status: "DONE", memo: "확인 완료" });
  }
  async function handOver() {
    if (!team) {
      setMessage("넘길 팀을 고르세요.");
      return;
    }
    await onSave({
      status: "IN_PROGRESS",
      department: team,
      memo: `${DEPT_SHORT[team]}에 넘김`,
    });
  }
  return (
    <div className="work">
      <p className="noreply">
        <Say>
          확인만 하면 끝내고, 조치가 필요하면 그 팀에 넘깁니다. 메모와 근거는 상세 처리에서 봅니다.
        </Say>
      </p>
      <button type="button" className="act go" onClick={finish} disabled={done}>
        {done ? "완료됨" : "확인 완료"}
      </button>
      <label>
        넘길 팀
        <select value={team} onChange={(e) => setTeam(e.target.value as TeamCode)}>
          {!team && <option value="">고르세요</option>}
          {TEAMS.map((d) => (
            <option key={d} value={d}>
              {DEPT_SHORT[d]}
            </option>
          ))}
        </select>
      </label>
      <button type="button" className="act" onClick={handOver}>
        넘기기
      </button>
      <button type="button" className="act" onClick={onDetail}>
        상세 처리
      </button>
      <p className="msg" role="status">
        {message}
      </p>
    </div>
  );
}

function TicketPane({ id, go, toast, onError, onChanged }: PaneProps & { id: number }) {
  const { data, setData } = useData(
    () => api.get<TicketDetail>(`/api/admin/tickets/${id}`),
    [id],
    onError,
  );
  const [detail, setDetail] = useState(false);
  const userId = data?.ticket.user_id ?? null;
  const customer = useData(
    () =>
      userId ? api.get<CustomerDetail>(`/api/admin/customers/${userId}`) : Promise.resolve(null),
    [userId],
    onError,
  ).data;
  if (!data)
    return (
      <>
        <section className="box csmain">
          <p className="empty">불러오는 중…</p>
        </section>
        <div className="csside" />
      </>
    );
  const t = data.ticket;
  const quote = data.handoff?.result_snapshot?.quote ?? null;
  const pendingFlag = data.messages.some(
    (m) => m.flag_status === "OPEN" || m.flag_status === "REQUESTED",
  );
  const toCustomer = () => {
    if (t.user_id) go("customers", `?customer=${t.user_id}`);
  };

  async function save(changes: Record<string, unknown>) {
    try {
      setData(await api.patch<TicketDetail>(`/api/admin/tickets/${id}`, changes));
      toast("저장했습니다.");
      onChanged();
      return true;
    } catch (e) {
      onError(e);
      return false;
    }
  }
  return (
    <>
      <section className="box csmain">
        <div className="cstitle">
          <div>
            <h2>
              #{t.ticket_id} {t.title}
            </h2>
            <p>
              {t.customer} · 접수 {when(t.created_at)} · 우선순위 {PRIORITY_LABEL[t.priority]}
              {t.department_name ? ` · ${deptText(t.department_name)}로 넘김` : ""}
            </p>
          </div>
          <div>
            <Chip tone={TYPE_TONE[t.type]}>{TYPE_LABEL[t.type]}</Chip>{" "}
            <Chip tone={STATUS_TONE[t.status]}>{STATUS_LABEL[t.status]}</Chip>{" "}
            {/* 요약·확인할 점·처리 제안은 팝업에서 본다. 본문은 고객 대화가 먼저다 (2026-12-24) */}
            <button type="button" className="act" onClick={() => setDetail(true)}>
              상세 처리
            </button>
          </div>
        </div>
        {data.handoff && (
          <p className="csbrief">
            <b>{data.handoff.summary}</b>{" "}
            <small>
              {agentLabel(data.handoff.created_by_agent)} 요약 ·{" "}
              {data.handoff.check_points.length > 0
                ? `확인할 점 ${data.handoff.check_points.length}가지는 상세 처리에서`
                : "자세한 내용은 상세 처리에서"}
            </small>
          </p>
        )}
        <ol className="talk">
          {data.messages.map((m) => (
            <li key={m.message_id} className={`${m.role}${m.flag_status ? " flag" : ""}`}>
              <small>
                {m.role === "user" ? t.customer : "AI 상담"} · {when(m.created_at)}
                {m.flag_status ? " · 비속어 감지(가림)" : ""}
              </small>
              <p>{m.content}</p>
            </li>
          ))}
        </ol>
        {pendingFlag && t.user_id && (
          <div className="abuse">
            <p>
              <Say>
                <b>차단 여부는 사람이 정합니다.</b> 차단과 감지 해제는 고객 정보에서 합니다.
              </Say>
            </p>
            <button type="button" className="act danger" onClick={toCustomer}>
              고객 정보에서 결정하기
            </button>
          </div>
        )}
        <WorkForm
          key={`${t.ticket_id}:${t.status}:${t.department_code}`}
          ticket={t}
          onSave={save}
          onDetail={() => setDetail(true)}
        />
      </section>
      <div className="csside">
        <section className="box">
          <h2>
            고객 정보{" "}
            {t.user_id && (
              <button type="button" className="lnk" onClick={toCustomer}>
                자세히 ›
              </button>
            )}
          </h2>
          <dl className="info">
            <dt>이름</dt>
            <dd>
              {t.customer}
              {t.customer_status === "BLOCKED" ? " (차단됨)" : ""}
            </dd>
            <dt>상담</dt>
            <dd>{customer ? `${customer.consultations.length}건` : "-"}</dd>
            <dt>결제 견적</dt>
            <dd>{customer ? `${customer.quotes.length}건` : "-"}</dd>
            <dt>비속어 기록</dt>
            <dd>
              {customer
                ? `${customer.flags.filter((f) => f.status !== "DISMISSED").length}건`
                : "-"}
            </dd>
          </dl>
        </section>
        <section className="box">
          <h2>처리 이력</h2>
          {/* 이 상담에서 발행된 견적서를 이력과 함께 본다 (2026-12-24 사용자 요청) */}
          {quote && (
            <div className="pad histquote">
              <b>{won(quote.total_amount)}</b>
              <small>발행된 견적 · {quote.payment_reference}</small>
            </div>
          )}
          <ul className="hist">
            {[...data.logs].reverse().map((l) => (
              <li key={l.log_id}>
                <small>
                  {when(l.created_at)} · {l.actor_name}
                </small>
                {l.memo ?? l.action}
              </li>
            ))}
          </ul>
        </section>
      </div>
      {detail && (
        <CaseModal
          ticket={t}
          detail={data}
          customer={customer}
          onClose={() => setDetail(false)}
          go={go}
        />
      )}
    </>
  );
}

export function IssuesPage({ tick, go, toast, onError }: PageProps) {
  const [filter, setFilter] = useState<ConsultFilter>("live");
  // 고객 피드백에서 '이슈 보기'로 들어오면 /admin/issues?ticket=번호
  const [fromTicket] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("ticket")) || null,
  );
  const [selected, setSelected] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  // 상담이 들어온 날로 거르기. 처음에는 전체를 보여 준다 (2026-12-28).
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  // 차례. 기본은 최근 것부터 (2026-12-28).
  const [oldest, setOldest] = useState(false);
  // 'priority' 면 급한 것부터 (2026-12-28).
  const [order, setOrder] = useState("");
  // 어드민 고객 관리는 이슈가 아니라 상담 전체를 다룬다 (2026-12-24 사용자 결정)
  const { data, reload } = useData(
    () =>
      api.get<ConsultList>(
        `/api/admin/consultations?kind=${filter}&limit=200&since=${since}&until=${until}&oldest=${oldest}&order=${order}`,
      ),
    [tick, filter, since, until, oldest],
    onError,
  );
  const rows = data?.items ?? [];
  const counts = data?.counts;
  // DB 전체에서 욕설을 찾는다. 찾은 상담은 이슈로 올라간다 (2026-12-28).
  const [scanning, setScanning] = useState(false);
  // 처리할 일이 없는 탭은 접어 둔다 (2026-12-28).
  const [showMore, setShowMore] = useState(false);
  const scanAll = async () => {
    setScanning(true);
    try {
      const out = await api.post<{ checked: number; new_flags: number; new_tickets: number }>(
        "/api/admin/abuse/scan",
        {},
      );
      toast(
        out.new_flags
          ? `고객 말 ${out.checked}줄을 보고 ${out.new_flags}건을 찾았습니다. 이슈 ${out.new_tickets}건이 생겼습니다.`
          : `고객 말 ${out.checked}줄을 봤습니다. 새로 찾은 것은 없습니다.`,
      );
      reload();
    } catch (error) {
      onError(error instanceof Error ? error : new Error("찾지 못했습니다."));
    } finally {
      setScanning(false);
    }
  };
  const current = selected ?? rows[0]?.consultation_id ?? null;
  const picked = rows.find((r) => r.consultation_id === current) ?? null;

  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>상담</h1>
      </div>
      {/* 상담 전체 현황을 먼저 숫자로 보여 준다 (2026-12-24 사용자 요청).
          상담을 하나 고르면 접는다. 그래야 화면을 상담에 다 쓴다 (2026-12-28). */}
      {selected === null ? (
        <div className="slkpi">
          {[
            ["오늘 상담", counts?.today, "오늘 들어온 상담"],
            // 콜센터 용어로 맞추고, 탭과 같은 수를 쓴다 (2026-12-28).
            // 'quoted' 는 견적만 받고 구매 전인 상태라 늘 0 이었다. 탭처럼 'quote'(견적서가
            // 나온 상담 전부)를 보여 준다.
            ["구매 확정", counts?.purchased, "결제까지 끝난 상담"],
            ["견적 발행", counts?.quote, "견적서가 나간 상담"],
            // 기업 홈의 '미완료 이슈' 와 수가 달라 같은 것으로 오해를 샀다 (이슈 #167).
            // 여기는 이슈가 한 번이라도 생긴 상담 수(끝난 것 포함)이고,
            // 기업 홈은 아직 처리하지 않은 이슈 건수다. 무엇을 센 수인지 적어 둔다.
            ["이슈", counts?.issue, "이슈가 생긴 상담 (끝난 것 포함)"],
          ].map(([title, count, hint]) => (
            <section className="box" key={String(title)}>
              <h3>{title}</h3>
              <b>{count === undefined ? "–" : Number(count).toLocaleString() + "건"}</b>
              <small>{hint}</small>
            </section>
          ))}
        </div>
      ) : (
        <p className="kpiback">
          <button type="button" className="linklike" onClick={() => setSelected(null)}>
            ↑ 전체 숫자 다시 보기
          </button>
        </p>
      )}
      <div className="cshead csfilters">
        <RangeBar
          since={since}
          until={until}
          oldest={oldest}
          order={order}
          onPick={(a, b) => {
            setSince(a);
            setUntil(b);
            setSelected(null);
          }}
          onOrder={(how) => {
            setOrder(how === "priority" || how === "suggest" ? how : "");
            setOldest(how === "old");
            setSelected(null);
          }}
        />
        {filter.startsWith("quote") && (
          <div className="issuekinds">
            <b>견적 갈래</b>
            <button
              type="button"
              className={filter === "quote" ? "on" : ""}
              onClick={() => {
                setFilter("quote");
                setSelected(null);
              }}
            >
              전부 {counts ? counts.quote.toLocaleString() : ""}
            </button>
            {QUOTE_FILTERS.map(([k, name]) => (
              <button
                key={k}
                type="button"
                className={filter === k ? "on" : ""}
                onClick={() => {
                  setFilter(k);
                  setSelected(null);
                }}
              >
                {name} {counts ? counts[COUNT_KEY[k]].toLocaleString() : ""}
              </button>
            ))}
          </div>
        )}
        {filter.startsWith("issue") && (
          <div className="issuekinds">
            <b>이슈 갈래</b>
            <button
              type="button"
              className={filter === "issue" ? "on" : ""}
              onClick={() => {
                setFilter("issue");
                setSelected(null);
              }}
            >
              전부 {counts ? counts.issue.toLocaleString() : ""}
            </button>
            {ISSUE_FILTERS.map(([k, name]) => (
              <button
                key={k}
                type="button"
                className={filter === k ? "on" : ""}
                onClick={() => {
                  setFilter(k);
                  setSelected(null);
                }}
              >
                {name} {counts ? counts[k].toLocaleString() : ""}
              </button>
            ))}
            {/* 상담을 열어야만 검사가 돌면 안 본 상담은 영영 안 걸린다.
                이 단추는 DB 전체를 훑는다 (2026-12-28 사용자 지시). */}
            <button type="button" className="scanall" disabled={scanning} onClick={scanAll}>
              {scanning ? "찾는 중…" : "전체에서 다시 찾기"}
            </button>
          </div>
        )}
        <Seg
          label="상담 고르기"
          value={filter}
          onPick={(v) => {
            setFilter(v);
            setSelected(null);
          }}
          options={[
            ...CONSULT_FILTERS,
            // 접어 둔 탭을 고른 상태면 그 탭도 앞줄에 보여 준다. 아니면 어디 있는지 모른다.
            ...MORE_FILTERS.filter(([k]) => k === filter),
          ].map(([k, n]) => [k, counts ? `${n} ${counts[COUNT_KEY[k]].toLocaleString()}` : n])}
        />
        <button type="button" className="moretabs" onClick={() => setShowMore(!showMore)}>
          {showMore ? "접기 ▴" : "더 보기 ▾"}
        </button>
        {showMore && (
          <div className="issuekinds">
            <b>그 밖</b>
            {MORE_FILTERS.map(([k, n]) => (
              <button
                key={k}
                type="button"
                className={filter === k ? "on" : ""}
                onClick={() => {
                  setFilter(k);
                  setSelected(null);
                }}
              >
                {n} {counts ? counts[COUNT_KEY[k]].toLocaleString() : ""}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="cs">
        <section className="box cslist" aria-label="상담 목록">
          <div>
            {rows.map((c, i) => (
              <button
                key={c.consultation_id}
                type="button"
                className="csrow"
                aria-current={c.consultation_id === current}
                onClick={() => setSelected(c.consultation_id)}
              >
                <span className="l1">
                  {/* 긴급 차례일 때는 몇 번째로 급한지 번호를 보인다 (2026-12-28 사용자 지시). */}
                  {(order === "priority" || order === "suggest") && (
                    <span className="rank">{i + 1}</span>
                  )}
                  <Chip tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</Chip>
                  {/* 목록은 마지막 움직임 순이라, 보이는 시각도 그 시각으로 맞춘다 (2026-12-28).
                      대화가 없으면 들어온 날을 보인다. */}
                  <small>{when(c.last_at ?? c.created_at)}</small>
                </span>
                <b>{c.customer}</b>
                <span className="l2">
                  <small>
                    {c.purpose} · 대화 {c.messages}
                  </small>
                  {/* 종결은 상태가 아니라 표시다. 구매·견적 상태를 가리지 않는다 (2026-12-28). */}
                  {c.closed ? <Chip tone="gray">종결</Chip> : null}
                  {c.abusive ? <Chip tone="red">비속어 감지</Chip> : null}
                  {!c.abusive && c.rude ? <Chip tone="amber">말 검토</Chip> : null}
                  {c.issue_type ? (
                    <Chip tone={ISSUE_TYPE_TONE[c.issue_type]}>
                      {ISSUE_TYPE_LABEL[c.issue_type]}
                    </Chip>
                  ) : null}
                  {c.issue_step && c.issue_step !== "DONE" ? (
                    <Chip tone="gray">{ISSUE_STEP_LABEL[c.issue_step]}</Chip>
                  ) : null}
                  {c.issue_level === "URGENT" || c.issue_level === "HIGH" ? (
                    <Chip tone="red">{c.issue_level === "URGENT" ? "급함" : "높음"}</Chip>
                  ) : null}
                </span>
              </button>
            ))}
            {!rows.length && (
              <p className="empty">{data ? "여기에 해당하는 상담이 없습니다." : "불러오는 중…"}</p>
            )}
          </div>
        </section>
        {picked ? (
          picked.ticket_id ? (
            <TicketPane
              key={`${picked.ticket_id}:${version}`}
              id={picked.ticket_id}
              go={go}
              toast={toast}
              onError={onError}
              onChanged={() => {
                setVersion((v) => v + 1);
                reload();
              }}
            />
          ) : (
            <ConsultPane
              key={`${picked.consultation_id}:${version}`}
              row={picked}
              onError={onError}
              go={go}
              onOpen={setSelected}
            />
          )
        ) : (
          <section className="box csmain">
            <p className="empty">왼쪽에서 상담을 고르세요.</p>
          </section>
        )}
      </div>
      {fromTicket !== null && (
        <TicketModal
          id={fromTicket}
          onClose={() => window.history.back()}
          onError={onError}
          toast={toast}
          onChanged={reload}
        />
      )}
    </div>
  );
}
