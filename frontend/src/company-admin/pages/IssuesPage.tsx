// 상담·이슈(시안 v17): 목록 · 상담 내용과 처리 · 고객/처리 제안/이력. TicketModal은 기업 홈과 위쪽 검색에서 연다.
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg, type ChipTone } from "../components/v2";
import {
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
  StaffList,
  TeamCode,
  Ticket,
  TicketDetail,
  TicketStatus,
  TicketType,
} from "../types";
import { Modal, PriorityBadge, TypeBadge } from "../ui";
import { useData } from "../useData";

const COLUMNS: TicketStatus[] = ["NEW", "CLASSIFIED", "IN_PROGRESS", "DONE"];
const TEAMS: TeamCode[] = ["CONSULT", "SALES", "STOCK", "DOCS"];

export function TicketModal({
  id,
  staff,
  onClose,
  onError,
  toast,
  onChanged,
}: { id: number; onClose: () => void; onChanged: () => void } & Pick<
  PageProps,
  "staff" | "onError" | "toast"
>) {
  const { data, setData } = useData(
    () => api.get<TicketDetail>(`/api/admin/tickets/${id}`),
    [id],
    onError,
  );
  const members = useData(
    () => (staff.role === "ADMIN" ? api.get<StaffList>("/api/admin/staff") : Promise.resolve(null)),
    [staff.role],
    onError,
  ).data;
  const [memo, setMemo] = useState("");
  if (!data)
    return (
      <Modal title={`이슈 #${id}`} onClose={onClose}>
        <p className="adm-muted">불러오는 중…</p>
      </Modal>
    );
  const t = data.ticket;
  const isAdmin = staff.role === "ADMIN";
  const mine = t.assignee_id === staff.user_id;
  const canEdit = isAdmin || mine;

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
            손님 {t.customer}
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
                <b>손님 요청</b> {data.handoff.customer_request}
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
            <h4>🤖 상담·클레임 처리 제안</h4>
            <p className="adm-pre">{t.suggestion ?? "제안 없음"}</p>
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
            <dt>담당 부서</dt>
            <dd>{t.department_name ?? "-"}</dd>
            <dt>담당자</dt>
            <dd>{t.assignee_name ?? "미지정"}</dd>
          </dl>
          {!canEdit && t.assignee_id === null && (
            <button
              type="button"
              className="adm-btn is-primary is-block"
              onClick={() =>
                patch(
                  { assignee_id: staff.user_id, status: "IN_PROGRESS" },
                  "내 담당으로 가져왔습니다.",
                )
              }
            >
              내가 맡기
            </button>
          )}
          {!canEdit && t.assignee_id !== null && (
            <p className="adm-muted">
              다른 직원 담당 건입니다. 상담원은 자기 담당 이슈만 바꿀 수 있습니다.
            </p>
          )}
          {canEdit && (
            <>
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
              {isAdmin && (
                <>
                  <label className="adm-field">
                    부서 이관
                    <select
                      value={t.department_code ?? ""}
                      onChange={(e) => patch({ department: e.target.value }, "부서를 옮겼습니다.")}
                    >
                      {TEAMS.map((d) => (
                        <option key={d} value={d}>
                          {DEPT_SHORT[d]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="adm-field">
                    담당자
                    <select
                      value={t.assignee_id ?? ""}
                      onChange={(e) =>
                        patch(
                          { assignee_id: e.target.value ? Number(e.target.value) : null },
                          "담당자를 바꿨습니다.",
                        )
                      }
                    >
                      <option value="">미지정</option>
                      {(members?.members ?? [])
                        .filter((m) => m.status === "ACTIVE")
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.display_name}
                            {m.department_name ? ` · ${m.department_name}` : ""}
                          </option>
                        ))}
                    </select>
                  </label>
                </>
              )}
              <label className="adm-field">
                처리 메모
                <textarea
                  rows={3}
                  value={memo}
                  onChange={(e) => setMemo(e.target.value)}
                  placeholder="손님 안내 내용, 확인 결과"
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
            </>
          )}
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

type Filter = "OPEN" | TicketStatus | "ALL";
const FILTERS: [Filter, string][] = [
  ["OPEN", "미완료"],
  ["NEW", "새로 접수"],
  ["CLASSIFIED", "분류됨"],
  ["IN_PROGRESS", "처리 중"],
  ["DONE", "완료"],
  ["ALL", "전체"],
];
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
const matches = (t: Ticket, f: Filter) =>
  f === "ALL" || (f === "OPEN" ? t.status !== "DONE" : t.status === f);

type PaneProps = { onChanged: () => void } & Pick<PageProps, "staff" | "go" | "toast" | "onError">;

function WorkForm({
  ticket,
  staff,
  members,
  onSave,
}: {
  ticket: Ticket;
  staff: PageProps["staff"];
  members: StaffList["members"];
  onSave: (changes: Record<string, unknown>) => Promise<boolean>;
}) {
  const [status, setStatus] = useState(ticket.status);
  const [assignee, setAssignee] = useState(ticket.assignee_id ? String(ticket.assignee_id) : "");
  const [team, setTeam] = useState<string>(ticket.department_code ?? "");
  const [memo, setMemo] = useState("");
  const [message, setMessage] = useState("");
  const isAdmin = staff.role === "ADMIN";
  const canEdit = isAdmin || ticket.assignee_id === staff.user_id;

  if (!canEdit) {
    return (
      <div className="work">
        {ticket.assignee_id === null ? (
          <>
            <p className="noreply">담당자가 없는 이슈입니다.</p>
            <button
              type="button"
              className="act go"
              onClick={() => onSave({ assignee_id: staff.user_id, status: "IN_PROGRESS" })}
            >
              내가 맡기
            </button>
          </>
        ) : (
          <p className="noreply">
            다른 직원 담당 건입니다. 상담원은 자기 담당 이슈만 바꿀 수 있습니다.
          </p>
        )}
      </div>
    );
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    const changes: Record<string, unknown> = {};
    if (status !== ticket.status) changes.status = status;
    if (isAdmin && team && team !== (ticket.department_code ?? "")) changes.department = team;
    if (isAdmin && assignee !== (ticket.assignee_id ? String(ticket.assignee_id) : ""))
      changes.assignee_id = assignee ? Number(assignee) : null;
    if (memo.trim()) changes.memo = memo.trim();
    if (!Object.keys(changes).length) {
      setMessage("바꿀 내용이 없습니다.");
      return;
    }
    if (await onSave(changes)) setMemo("");
  }
  return (
    <form className="work" onSubmit={submit}>
      <p className="noreply">
        직원이 고객에게 답장하는 기능은 아직 없습니다. 상태·담당·메모만 남깁니다.
      </p>
      <label>
        상태
        <select value={status} onChange={(e) => setStatus(e.target.value as TicketStatus)}>
          {COLUMNS.map((s) => (
            <option key={s} value={s}>
              {STATUS_LABEL[s]}
            </option>
          ))}
        </select>
      </label>
      {isAdmin && (
        <>
          <label>
            담당 팀
            <select value={team} onChange={(e) => setTeam(e.target.value)}>
              {!team && <option value="">미지정</option>}
              {TEAMS.map((d) => (
                <option key={d} value={d}>
                  {DEPT_SHORT[d]}
                </option>
              ))}
            </select>
          </label>
          <label>
            담당
            <select value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">담당 없음</option>
              {members
                .filter((m) => m.status === "ACTIVE" || String(m.user_id) === assignee)
                .map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name}
                  </option>
                ))}
            </select>
          </label>
        </>
      )}
      <label className="memo">
        처리 메모
        <input
          value={memo}
          maxLength={500}
          onChange={(e) => setMemo(e.target.value)}
          placeholder="안내한 내용이나 확인한 것"
        />
      </label>
      <button type="submit" className="act go">
        저장
      </button>
      <p className="msg" role="status">
        {message}
      </p>
    </form>
  );
}

function TicketPane({
  id,
  staff,
  go,
  toast,
  onError,
  onChanged,
  members,
}: PaneProps & { id: number; members: StaffList["members"] }) {
  const { data, setData } = useData(
    () => api.get<TicketDetail>(`/api/admin/tickets/${id}`),
    [id],
    onError,
  );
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
              {t.customer} · 접수 {when(t.created_at)} · 우선순위 {PRIORITY_LABEL[t.priority]} ·
              담당 {t.assignee_name ?? "없음"}
              {t.department_name ? ` (${t.department_name})` : ""}
            </p>
          </div>
          <div>
            <Chip tone={TYPE_TONE[t.type]}>{TYPE_LABEL[t.type]}</Chip>{" "}
            <Chip tone={STATUS_TONE[t.status]}>{STATUS_LABEL[t.status]}</Chip>
          </div>
        </div>
        {data.handoff && (
          <dl className="handoff">
            <dt>상담 요약</dt>
            <dd>
              {data.handoff.summary} <small>({agentLabel(data.handoff.created_by_agent)})</small>
            </dd>
            <dt>고객 요청</dt>
            <dd>{data.handoff.customer_request}</dd>
            {data.handoff.check_points.length > 0 && (
              <>
                <dt>확인할 점</dt>
                <dd>{data.handoff.check_points.join(" · ")}</dd>
              </>
            )}
          </dl>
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
              <b>차단 여부는 사람이 정합니다.</b> 차단과 감지 해제는 관리자만 할 수 있습니다. 승인함
              화면이 생기기 전까지는 고객 정보에서 처리합니다.
            </p>
            <button type="button" className="act danger" onClick={toCustomer}>
              고객 정보에서 결정하기
            </button>
          </div>
        )}
        <WorkForm
          key={`${t.ticket_id}:${t.status}:${t.assignee_id}:${t.department_code}`}
          ticket={t}
          staff={staff}
          members={members}
          onSave={save}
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
          <h2>처리 제안</h2>
          <p className="pad pre">{t.suggestion ?? "제안 없음"}</p>
          {t.evidence.length > 0 && (
            <ul className="hist">
              {t.evidence.map((e) => (
                <li key={e.chunk_key}>
                  <small>
                    [{e.chunk_key}] {e.title} · {e.publisher}
                  </small>
                  “{e.quote}”{" "}
                  {e.url && (
                    <a className="lnk" href={e.url} target="_blank" rel="noreferrer">
                      원문
                    </a>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="box">
          <h2>처리 이력</h2>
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
    </>
  );
}

export function IssuesPage({ staff, tick, go, toast, onError }: PageProps) {
  const [filter, setFilter] = useState<Filter>("OPEN");
  const [type, setType] = useState("");
  const [team, setTeam] = useState("");
  const [mine, setMine] = useState(false);
  // 고객 피드백에서 '이슈 보기'로 들어오면 /admin/issues?ticket=번호
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("ticket")) || null,
  );
  const [version, setVersion] = useState(0);
  const { data, reload } = useData(
    () => api.get<Ticket[]>(`/api/admin/tickets?department=${team}&mine=${mine}`),
    [tick, team, mine],
    onError,
  );
  const members =
    useData(
      () =>
        staff.role === "ADMIN" ? api.get<StaffList>("/api/admin/staff") : Promise.resolve(null),
      [staff.role, tick],
      onError,
    ).data?.members ?? [];
  const scope = (data ?? []).filter((t) => !type || t.type === type);
  const rows = scope.filter((t) => matches(t, filter));
  // 방금 완료 처리한 건은 '미완료' 목록에서 빠져도 계속 보여 준다
  const current =
    selected !== null && scope.some((t) => t.ticket_id === selected)
      ? selected
      : (rows[0]?.ticket_id ?? null);
  const pick =
    <T,>(set: (v: T) => void) =>
    (value: T) => {
      set(value);
      setSelected(null);
    };

  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>상담·이슈</h1>
        <Seg
          label="처리 상태"
          value={filter}
          onPick={pick(setFilter)}
          options={FILTERS.map(([k, n]) => [
            k,
            `${n} ${scope.filter((t) => matches(t, k)).length}`,
          ])}
        />
        <select value={type} onChange={(e) => pick(setType)(e.target.value)} aria-label="유형">
          <option value="">모든 유형</option>
          {(Object.keys(TYPE_LABEL) as TicketType[]).map((k) => (
            <option key={k} value={k}>
              {TYPE_LABEL[k]}
            </option>
          ))}
        </select>
        <select value={team} onChange={(e) => pick(setTeam)(e.target.value)} aria-label="담당 팀">
          <option value="">모든 팀</option>
          {TEAMS.map((d) => (
            <option key={d} value={d}>
              {DEPT_SHORT[d]}
            </option>
          ))}
        </select>
        <label>
          <input type="checkbox" checked={mine} onChange={(e) => pick(setMine)(e.target.checked)} />{" "}
          내 담당만
        </label>
      </div>
      <div className="cs">
        <section className="box cslist" aria-label="상담 목록">
          <div>
            {rows.map((t) => (
              <button
                key={t.ticket_id}
                type="button"
                className="csrow"
                aria-current={t.ticket_id === current}
                onClick={() => setSelected(t.ticket_id)}
              >
                <span className="l1">
                  <Chip tone={TYPE_TONE[t.type]}>{TYPE_LABEL[t.type]}</Chip>
                  <small>{when(t.created_at)}</small>
                </span>
                <b>{t.title}</b>
                <span className="l2">
                  <small>
                    {t.customer} · {t.assignee_name ?? "담당 없음"}
                  </small>
                  <Chip tone={STATUS_TONE[t.status]}>{STATUS_LABEL[t.status]}</Chip>
                </span>
              </button>
            ))}
            {!rows.length && (
              <p className="empty">{data ? "조건에 맞는 상담이 없습니다." : "불러오는 중…"}</p>
            )}
          </div>
        </section>
        {current !== null ? (
          <TicketPane
            key={`${current}:${version}`}
            id={current}
            staff={staff}
            go={go}
            toast={toast}
            onError={onError}
            members={members}
            onChanged={() => {
              setSelected(current);
              setVersion((v) => v + 1);
              reload();
            }}
          />
        ) : (
          <section className="box csmain">
            <p className="empty">왼쪽에서 상담을 고르세요.</p>
          </section>
        )}
      </div>
    </div>
  );
}
