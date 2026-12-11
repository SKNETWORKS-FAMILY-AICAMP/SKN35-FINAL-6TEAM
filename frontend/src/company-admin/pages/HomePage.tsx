// 홈: 확인이 필요한 일(목업의 "사람의 판단이 필요한 순간") · 숫자 카드 · 최근 전달 요약 · 실시간 활동 · 잘 팔리는 부품
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { agentLabel, CATEGORY_LABEL, DEPT_SHORT, when, won } from "../format";
import type { Dashboard } from "../types";
import { Badge, Empty, Kpi, Panel, PriorityBadge, TypeBadge } from "../ui";
import { useData } from "../useData";
import { TicketModal } from "./IssuesPage";

export function ActivityList({ events }: { events: Dashboard["events"] }) {
  if (!events.length) return <Empty>아직 활동이 없습니다.</Empty>;
  return (
    <ol className="adm-activity">
      {[...events].reverse().map((e) => (
        <li key={e.seq} className={`ev-${e.type.split(".")[0]}`}>
          <span className="adm-activity-dot" />
          <div>
            <p>{e.message}</p>
            <small>
              #{e.seq} · {e.actor}
              {e.department ? ` · ${DEPT_SHORT[e.department]}` : ""} · {when(e.occurred_at)}
            </small>
          </div>
        </li>
      ))}
    </ol>
  );
}

export function HomePage({ tick, go, toast, onError, staff }: PageProps) {
  const { data, reload } = useData(
    () => api.get<Dashboard>("/api/admin/dashboard"),
    [tick],
    onError,
  );
  const [ticket, setTicket] = useState<number | null>(null);
  if (!data) return <p className="adm-muted">불러오는 중…</p>;
  const c = data.cards;
  const name = staff.display_name.split(" ")[0];
  return (
    <div className="adm-stack">
      <section className="adm-hero">
        <div>
          <p className="adm-muted">
            {staff.company_name} ·{" "}
            {staff.role === "ADMIN"
              ? "관리자"
              : `상담원${staff.department_name ? ` · ${staff.department_name}` : ""}`}
          </p>
          <h1>
            {name}님, 오늘 확인할 일이 <b>{data.todo.length}건</b> 있어요.
          </h1>
          <p className="adm-muted">
            상담은 AI가 받고, 사람의 판단이 필요한 건만 여기로 올라옵니다. 오른쪽 아래{" "}
            <b>시연 패널</b>로 가상 손님을 흘려 보세요.
          </p>
        </div>
        <div className="adm-hero-actions">
          <button type="button" className="adm-btn is-primary" onClick={() => go("issues")}>
            칸반 열기
          </button>
          <button type="button" className="adm-btn" onClick={() => go("office")}>
            2D 오피스
          </button>
        </div>
      </section>

      <Panel
        title={
          <>
            사람의 판단이 필요한 순간 <span className="adm-count">{data.todo.length}</span>
          </>
        }
        action={
          <button type="button" className="adm-link" onClick={() => go("issues")}>
            상담 · 이슈 전체 →
          </button>
        }
      >
        {data.todo.length ? (
          <ol className="adm-todo">
            {data.todo.map((t, i) => (
              <li key={`${t.kind}-${t.ref_id}`}>
                <button
                  type="button"
                  onClick={() => (t.kind === "ticket" ? setTicket(t.ref_id) : go("customers"))}
                >
                  <span className="adm-todo-no">{String(i + 1).padStart(2, "0")}</span>
                  <span className="adm-todo-tags">
                    {t.kind === "abuse" ? (
                      <Badge tone="bad">욕설 검토</Badge>
                    ) : (
                      t.type && <TypeBadge type={t.type} />
                    )}
                    {t.kind === "ticket" && t.priority !== "NORMAL" && t.priority !== "LOW" && (
                      <PriorityBadge priority={t.priority} />
                    )}
                  </span>
                  <span className="adm-todo-title">{t.title}</span>
                  <span className="adm-todo-meta">
                    {t.customer}
                    {t.department ? ` · ${t.department}` : ""}
                    {t.kind === "ticket" && (t.assignee_id ? "" : " · 담당자 없음")} ·{" "}
                    {when(t.created_at)}
                  </span>
                  <span className="adm-todo-go" aria-hidden="true">
                    ›
                  </span>
                </button>
              </li>
            ))}
          </ol>
        ) : (
          <Empty>지금은 확인할 일이 없습니다. 시연 패널에서 가상 상담을 흘려 보세요.</Empty>
        )}
      </Panel>

      <div className="adm-kpis">
        <Kpi
          label="오늘 상담"
          value={c.consultations_today}
          hint={`지금 진행 중 ${c.consultations_live}건`}
          onClick={() => go("office")}
        />
        <Kpi
          label="처리 대기 이슈"
          value={c.open_tickets}
          hint={`담당자 없음 ${c.unassigned} · 긴급·높음 ${c.urgent_tickets}`}
          tone={c.urgent_tickets ? "warn" : undefined}
          onClick={() => go("issues")}
        />
        <Kpi
          label="오늘 판매"
          value={won(c.sales_today)}
          hint={`결제 ${c.orders_today}건`}
          tone="ok"
          onClick={staff.role === "ADMIN" ? () => go("sales") : undefined}
        />
        <Kpi
          label="욕설 감지"
          value={c.abuse_open}
          hint="검토 대기"
          tone={c.abuse_open ? "bad" : undefined}
          onClick={() => go("customers")}
        />
      </div>

      <div className="adm-grid-2">
        <Panel
          title="최근 전달 요약"
          action={
            <button type="button" className="adm-link" onClick={() => go("issues")}>
              칸반 보기 →
            </button>
          }
        >
          {data.handoffs.length ? (
            <ul className="adm-handoffs">
              {data.handoffs.slice(0, 3).map((h) => (
                <li key={h.handoff_id}>
                  <button
                    type="button"
                    className="adm-handoff-btn"
                    disabled={!h.ticket_id}
                    onClick={() => h.ticket_id && setTicket(h.ticket_id)}
                  >
                    <div className="adm-handoff-head">
                      <b>{h.customer}</b>
                      {h.type && <TypeBadge type={h.type} />}
                      {h.priority && <PriorityBadge priority={h.priority} />}
                      {h.department && <Badge tone="muted">{h.department}</Badge>}
                    </div>
                    <p className="adm-handoff-req">“{h.customer_request}”</p>
                    <small className="adm-muted">
                      전달 에이전트 · {agentLabel(h.created_by_agent)} · {when(h.created_at)}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>전달 요약이 아직 없습니다.</Empty>
          )}
        </Panel>
        <Panel title="실시간 활동">
          <div className="adm-scroll is-short">
            <ActivityList events={data.events.slice(-10)} />
          </div>
        </Panel>
      </div>

      <Panel title="최근 30일 잘 팔리는 부품 TOP 5">
        {data.top_parts.length ? (
          <table className="adm-table">
            <thead>
              <tr>
                <th>#</th>
                <th>부품</th>
                <th>분야</th>
                <th className="num">판매 수량</th>
              </tr>
            </thead>
            <tbody>
              {data.top_parts.map((p, i) => (
                <tr key={p.name}>
                  <td>{i + 1}</td>
                  <td>{p.name}</td>
                  <td>{CATEGORY_LABEL[p.category] ?? p.category}</td>
                  <td className="num">{p.sold}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty>판매 기록이 없습니다.</Empty>
        )}
      </Panel>
      {ticket && (
        <TicketModal
          id={ticket}
          staff={staff}
          onClose={() => setTicket(null)}
          onError={onError}
          toast={toast}
          onChanged={reload}
        />
      )}
    </div>
  );
}
