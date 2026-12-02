// 기업 홈(시안 v17 구성). 서버에 있는 값은 그대로 쓰고, API가 없는 재고만 '예시'로 표시한다.
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Briefing } from "../components/Briefing";
import { won } from "../format";
import { buildStory, countRuns, type WorkRun } from "../homeData";
import type { Dashboard, SalesStats } from "../types";
import { useData } from "../useData";
import { TicketModal } from "./IssuesPage";

// 좁은 칸에 맞춘 짧은 시각(시안 v17): 오늘이면 시:분, 지난 날은 월.일
function shortTime(iso: string): string {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })
    : `${d.getMonth() + 1}.${d.getDate()}`;
}

const ICONS = {
  approve: ["#1d4ed8", "M5 4h14v16H5zM8.5 12l2.5 2.5 4.5-5"],
  talk: ["#6d3fc4", "M4 5h16v11H11l-5 4v-4H4zM8 10.5h8"],
  stock: ["#0c7a74", "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8"],
  sales: ["#42526b", "M4 20h16M7 17v-5M12 17V6M17 17V10"],
} as const;

function KpiBox({
  icon,
  title,
  rows,
  onOpen,
  example,
}: {
  icon: keyof typeof ICONS;
  title: string;
  rows: [string, string][];
  onOpen: () => void;
  example?: boolean;
}) {
  const [color, path] = ICONS[icon];
  return (
    <div className="box kpi">
      <h3>
        <span className="ico" style={{ background: color }}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d={path} />
          </svg>
        </span>
        <button type="button" className="textlink" onClick={onOpen}>
          {title} ›
        </button>
        {example && <span className="chip gray">예시</span>}
      </h3>
      {rows.map(([label, value]) => (
        <p key={label}>
          {label}
          <b>{value}</b>
        </p>
      ))}
    </div>
  );
}

const METRICS = { orders: "결제 건수", revenue: "결제 금액" } as const;

function SalesChart({ tick, onError }: { tick: number; onError: (e: unknown) => void }) {
  const [metric, setMetric] = useState<keyof typeof METRICS>("orders");
  const { data } = useData(
    () => api.get<SalesStats>("/api/admin/stats/sales?period=day"),
    [tick],
    onError,
  );
  const days = data?.trend.slice(-7) ?? [];
  const max = Math.max(1, ...days.map((d) => d[metric]));
  const show = (v: number) =>
    metric === "orders" ? String(v) : `${Math.round(v / 10000).toLocaleString()}만`;
  return (
    <>
      <div className="ctabs">
        {(Object.keys(METRICS) as (keyof typeof METRICS)[]).map((k) => (
          <button key={k} type="button" aria-pressed={metric === k} onClick={() => setMetric(k)}>
            {METRICS[k]}
          </button>
        ))}
      </div>
      <div className="chart">
        {days.length ? (
          <svg
            viewBox="0 0 400 130"
            role="img"
            aria-label={`최근 ${days.length}일 ${METRICS[metric]}: ${days.map((d) => `${d.label} ${d[metric]}`).join(", ")}`}
          >
            {days.map((d, i) => {
              const x = 22 + i * 57,
                h = Math.round((d[metric] / max) * 82);
              return (
                <g key={d.label}>
                  <rect x={x} y={104 - h} width="28" height={h} fill="#1d4ed8" />
                  <text x={x + 14} y={98 - h} textAnchor="middle">
                    {show(d[metric])}
                  </text>
                  <text x={x + 14} y="124" textAnchor="middle">
                    {d.label}
                  </text>
                </g>
              );
            })}
            <path d="M8 104H392" stroke="#8892a4" />
          </svg>
        ) : (
          <p className="note">불러오는 중…</p>
        )}
      </div>
    </>
  );
}

const TICKET_TONE: Record<string, string> = { CLAIM: "amber", ERROR: "red", ISSUE: "blue" };
const TICKET_KIND: Record<string, string> = {
  CLAIM: "클레임",
  INQUIRY: "문의",
  ISSUE: "이슈",
  ERROR: "오류",
  SALES: "영업",
};

export function CompanyHome({ staff, tick, go, toast, onError }: PageProps) {
  const { data, reload } = useData(
    () => api.get<Dashboard>("/api/admin/dashboard"),
    [tick],
    onError,
  );
  const { data: runs } = useData(() => api.get<WorkRun[]>("/api/admin/work/runs"), [tick], onError);
  const [ticket, setTicket] = useState<number | null>(null);
  if (!data || !runs) return <p className="v17 note">불러오는 중…</p>;

  const isAdmin = staff.role === "ADMIN";
  const cards = data.cards;
  const counts = countRuns(runs);
  const toDecide = counts.waiting + counts.escalated + cards.abuse_open;
  const pendingRuns = runs
    .filter((r) => r.status === "WAITING_APPROVAL" || r.status === "ESCALATED")
    .slice(0, 4);
  const steps = buildStory(counts, cards.abuse_open);
  const stamp = new Date().toLocaleString("ko-KR", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  return (
    <div className="v17">
      <h1 className="sr">기업 홈</h1>
      <div className="notice">
        <span className="chip blue">알림</span>
        <b>
          {toDecide
            ? `승인할 발주 ${counts.waiting}건, 확인할 일 ${counts.escalated + cards.abuse_open}건`
            : "지금 승인하거나 확인할 일이 없습니다"}
        </b>
        <button
          type="button"
          className="textlink"
          onClick={() => document.getElementById("brief")?.scrollIntoView({ block: "nearest" })}
        >
          처리 브리핑 보기 ↓
        </button>
        <button type="button" className="textlink" onClick={() => go("approve")}>
          처리하러 가기 ›
        </button>
      </div>

      <div className="kpis">
        <KpiBox
          icon="approve"
          title="승인"
          onOpen={() => go("approve")}
          rows={[
            ["승인 대기", `${counts.waiting}건`],
            ["사람 확인", `${counts.escalated}건`],
            ["오늘 완료", `${counts.completed}건`],
          ]}
        />
        <KpiBox
          icon="talk"
          title="상담"
          onOpen={() => go("issues")}
          rows={[
            ["진행 중", `${cards.consultations_live}건`],
            ["처리 전 이슈", `${cards.open_tickets}건`],
            ["비속어 검토", `${cards.abuse_open}건`],
          ]}
        />
        <KpiBox
          icon="stock"
          title="재고"
          example
          onOpen={() => go("stock")}
          rows={[
            ["부족 부품", "1종"],
            ["발주 대기", "1건"],
            ["재고 미등록", "0종"],
          ]}
        />
        <KpiBox
          icon="sales"
          title="판매"
          onOpen={() => go("sales")}
          rows={[
            ["오늘 결제", `${cards.orders_today}건`],
            ["오늘 매출", won(cards.sales_today)],
            ["담당 없는 이슈", `${cards.unassigned}건`],
          ]}
        />
      </div>

      <div className="mid">
        <section className="box">
          <h2>
            판매 통계{" "}
            {isAdmin && (
              <button type="button" className="textlink" onClick={() => go("sales")}>
                자세히 ›
              </button>
            )}
          </h2>
          {isAdmin ? (
            <SalesChart tick={tick} onError={onError} />
          ) : (
            <p className="note">판매 통계는 관리자만 볼 수 있습니다.</p>
          )}
        </section>
        <section className="box">
          <h2>
            처리할 상담·이슈{" "}
            <button type="button" className="textlink" onClick={() => go("issues")}>
              전체 ›
            </button>
          </h2>
          <ul className="rows">
            {data.todo
              .filter((t) => t.kind === "ticket")
              .slice(0, 5)
              .map((t) => (
                <li key={t.ref_id}>
                  <span className={`chip ${TICKET_TONE[t.type ?? ""] ?? "gray"}`}>
                    {TICKET_KIND[t.type ?? ""] ?? "이슈"}
                  </span>
                  <span className="t">
                    <button type="button" className="textlink" onClick={() => setTicket(t.ref_id)}>
                      {t.title}
                    </button>
                  </span>
                  <small>{shortTime(t.created_at)}</small>
                </li>
              ))}
          </ul>
          {!data.todo.some((t) => t.kind === "ticket") && (
            <p className="note">담당이 없거나 급한 이슈가 없습니다.</p>
          )}
        </section>
        <section className="box">
          <h2>
            승인함{" "}
            <button type="button" className="textlink" onClick={() => go("approve")}>
              전체 ›
            </button>
          </h2>
          <ul className="rows">
            {pendingRuns.map((r) => (
              <li key={r.run_id}>
                <span className={`chip ${r.status === "ESCALATED" ? "red" : "amber"}`}>
                  {r.status === "ESCALATED" ? "확인" : "승인 대기"}
                </span>
                <span className="t">
                  <button
                    type="button"
                    className="textlink"
                    onClick={() => go("runs", r.source_ref.replace("quote:", "?quote="))}
                  >
                    {r.source_ref.replace("quote:", "견적 ")}번{" "}
                    {r.status === "ESCALATED" ? "처리 확인" : "발주 승인"}
                  </button>
                </span>
                <small>{shortTime(r.updated_at)}</small>
              </li>
            ))}
            {data.todo
              .filter((t) => t.kind === "abuse")
              .map((t) => (
                <li key={`a${t.ref_id}`}>
                  <span className="chip red">확인</span>
                  <span className="t">
                    <button
                      type="button"
                      className="textlink"
                      onClick={() => go("customers", t.user_id ? `?customer=${t.user_id}` : "")}
                    >
                      {t.customer} 비속어 감지 확인
                    </button>
                  </span>
                  <small>{shortTime(t.created_at)}</small>
                </li>
              ))}
          </ul>
          {!toDecide && <p className="note">기다리는 항목이 없습니다.</p>}
          <p className="note">발주 확정과 고객 차단은 사람이 정합니다.</p>
        </section>
      </div>

      <section id="brief" aria-labelledby="bTitle">
        <div className="bhead">
          <div>
            <h2 id="bTitle">{staff.display_name}님, 지금까지 이렇게 처리했습니다</h2>
            <p>
              {stamp} 기준 · 오늘 결제 견적 처리 {counts.today}건 (최근 실행 50건 안에서 셈)
            </p>
          </div>
        </div>
        <Briefing key={steps.map((s) => s.result).join("|")} steps={steps}>
          <div className="todo">
            <p>
              지금 하실 일 <b>{toDecide}건</b>
            </p>
            <small>
              발주 승인 {counts.waiting} · 견적 확인 {counts.escalated} · 비속어 확인{" "}
              {cards.abuse_open}
            </small>
            <button type="button" className="bgo" onClick={() => go("approve")}>
              승인함 열기
            </button>
          </div>
        </Briefing>
        <p className="bfoot">
          로컬 시연 DB(가상 고객)의 값입니다. 상담·클레임 흐름은 실행 엔진에 아직 없어 비속어 감지
          건수만 표시합니다.
        </p>
      </section>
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
