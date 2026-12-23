// 기업 홈: 위에 센터장 브리핑 한 줄, 그 아래 부서별(상담·클레임·판매·재고·서류·경영) 현황.
// 원형 테이블은 센터장 화면으로 옮김(2026-12-03 사용자 결정). 숫자는 서버 값만 쓴다.
import { useState } from "react";
import { useAdminResource } from "../../admin/api/useAdminResource";
import type { CatalogHealth } from "../../admin/pages/catalogText";
import type { PageProps } from "../AdminApp";
import { adminMode, adminStorefront, api } from "../api";
import { won } from "../format";
import { countRuns, type WorkRun } from "../homeData";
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
  doc: ["#8a5a00", "M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7"],
} as const;

interface AgentPending {
  approval_id: number;
  action: string;
  created_at: string;
  payload: Record<string, unknown>;
}

interface StockRow {
  part_id: number;
  on_hand: number;
  safety_stock: number;
  po_status: string | null;
}
interface CenterBrief {
  title: string;
  facts: Record<string, Record<string, unknown>>;
}

function KpiBox({
  icon,
  title,
  rows,
  onOpen,
  example,
  pending,
}: {
  icon: keyof typeof ICONS;
  title: string;
  rows: [string, string][];
  onOpen: () => void;
  example?: boolean;
  pending?: boolean;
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
        {pending && <span className="chip gray">준비 중</span>}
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

function PcStockCard({ go, onAccessLost }: Pick<PageProps, "go" | "onAccessLost">) {
  const { state } = useAdminResource<CatalogHealth>("pc", "/catalog/health", { onAccessLost });
  const open = () => go("stock");
  if (state.status !== "ready") {
    const message = state.status === "loading" ? "조회 중…" : "조회 실패";
    return <KpiBox icon="stock" title="부품 재고" onOpen={open} rows={[["재고 집계", message]]} />;
  }
  const { total, categories } = state.data;
  const known = categories.reduce((sum, c) => sum + c.stock_known, 0);
  const available = categories.reduce((sum, c) => sum + c.in_stock, 0);
  return (
    <KpiBox
      icon="stock"
      title={`부품 재고 ${total.toLocaleString("ko-KR")}종`}
      onOpen={open}
      rows={[
        ["재고 있음", `${available.toLocaleString("ko-KR")}종`],
        ["품절", `${(known - available).toLocaleString("ko-KR")}종`],
        ["수량 미확인", `${(total - known).toLocaleString("ko-KR")}종`],
      ]}
    />
  );
}

export function CompanyHome({ staff, tick, go, toast, onError, onAccessLost }: PageProps) {
  const { data, reload } = useData(
    () => api.get<Dashboard>("/api/admin/dashboard"),
    [tick],
    onError,
  );
  const { data: runs } = useData(() => api.get<WorkRun[]>("/api/admin/work/runs"), [tick], onError);
  const { data: stock } = useData(
    () => api.get<StockRow[]>("/api/admin/work/stock"),
    [tick],
    onError,
  );
  const { data: brief } = useData(
    () => api.get<CenterBrief>("/api/admin/center/briefing"),
    [tick],
    onError,
  );
  // 에이전트 승인 대기(이용 정지 후보 등). 에이전트 표가 없으면 빈 목록으로 본다.
  const { data: agent } = useData(
    () =>
      api
        .get<{ pending: AgentPending[] }>("/api/admin/agent/overview")
        .catch(() => ({ pending: [] as AgentPending[] })),
    [tick],
    onError,
  );
  const [ticket, setTicket] = useState<number | null>(null);
  const isAdmin = staff.role === "ADMIN";
  const pcStock = isAdmin && adminMode === "team" && adminStorefront === "pc";
  if (!data || !runs || (!pcStock && !stock)) return <p className="v17 note">불러오는 중…</p>;

  const cards = data.cards;
  const counts = countRuns(runs);
  const agentPending = agent?.pending ?? [];
  const toDecide = counts.waiting + counts.escalated + cards.abuse_open + agentPending.length;
  const pendingRuns = runs
    .filter((r) => r.status === "WAITING_APPROVAL" || r.status === "ESCALATED")
    .slice(0, 4);
  const short = stock?.filter((s) => s.on_hand < s.safety_stock).length;
  const soldOut = stock?.filter((s) => s.on_hand <= 0).length;
  const poWaiting = stock?.filter((s) => s.po_status === "DRAFT").length;
  const docCount = brief?.facts["서류·경영"]?.["등록된 정책·규정 문서"];

  return (
    <div className="v17">
      <h1 className="sr">기업 홈</h1>
      <div className="notice">
        <span className="chip blue">센터장</span>
        <b>
          {brief ? `${brief.title}: ` : ""}
          {toDecide
            ? `승인할 발주 ${counts.waiting}건, 확인할 일 ${counts.escalated + cards.abuse_open}건`
            : "지금 승인하거나 확인할 일이 없습니다"}
          {` · 미완료 이슈 ${cards.open_tickets}건`}
          {stock &&
            (pcStock
              ? ` · 발주 기록 기준 부족 ${short}종 · 발주 승인 대기 ${poWaiting}종`
              : ` · 부족 재고 ${short}종`)}
        </b>
        <button type="button" className="textlink" onClick={() => go("center")}>
          센터장과 대화 ›
        </button>
        <button type="button" className="textlink" onClick={() => go("approve")}>
          처리하러 가기 ›
        </button>
      </div>

      <div className="kpis">
        <KpiBox
          icon="talk"
          title="상담·클레임"
          onOpen={() => go("issues")}
          rows={[
            ["끝나지 않은 상담", `${cards.consultations_live}건`],
            ["미완료 이슈", `${cards.open_tickets}건`],
            ["비속어 검토", `${cards.abuse_open}건`],
          ]}
        />
        <KpiBox
          icon="sales"
          title="판매·고객관리"
          onOpen={() => go(isAdmin ? "sales" : "quotes")}
          rows={[
            ["오늘 결제", `${cards.orders_today}건`],
            ["오늘 매출", won(cards.sales_today)],
            ["합계 불일치", `${counts.escalated}건`],
          ]}
        />
        {pcStock ? (
          <PcStockCard go={go} onAccessLost={onAccessLost} />
        ) : (
          <KpiBox
            icon="stock"
            title="재고"
            onOpen={() => go("stock")}
            rows={[
              ["부족 부품", `${short}종`],
              ["품절", `${soldOut}종`],
              ["발주 승인 대기", `${poWaiting}종`],
            ]}
          />
        )}
        <KpiBox
          icon="doc"
          title="서류·경영"
          pending
          onOpen={() => go(isAdmin ? "documents" : "center")}
          rows={[
            ["정책·규정 문서", docCount === undefined ? "-" : `${docCount}건`],
            ["법령 점검", "준비 중"],
            ["서류함", "준비 중"],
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
            {agentPending.slice(0, 4).map((p) => (
              <li key={`g${p.approval_id}`}>
                <span className="chip red">승인 대기</span>
                <span className="t">
                  <button
                    type="button"
                    className="textlink"
                    onClick={() => go("approve", `?key=agent:${p.approval_id}`)}
                  >
                    {p.action === "TEMPORARY_SUSPENSION"
                      ? `고객 ${String(p.payload.customer_ref ?? "?")} 이용 정지 여부`
                      : "AI 에이전트 승인 건"}
                  </button>
                </span>
                <small>{shortTime(p.created_at)}</small>
              </li>
            ))}
          </ul>
          {!toDecide && <p className="note">기다리는 항목이 없습니다.</p>}
          <p className="note">발주 확정과 고객 차단·이용 정지는 사람이 정합니다.</p>
        </section>
      </div>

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
