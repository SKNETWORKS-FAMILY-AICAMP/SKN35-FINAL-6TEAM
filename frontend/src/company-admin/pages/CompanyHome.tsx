// 기업 홈: 위에 센터장 칸(가로 전체), 그 아래 업무 박스 4개(고객 관리, 판매 관리, 재고, 운영 관리).
// 박스마다 현황 숫자와 최근 처리 내역을 보여 준다(2026-12-23 사용자 결정). 숫자는 서버 값만 쓴다.
import { Say } from "../ui";
import { useState, type ReactNode } from "react";
import { useAdminResource } from "../../admin/api/useAdminResource";
import type { CatalogHealth } from "../../admin/pages/catalogText";
import type { PageProps } from "../AdminApp";
import { briefs, briefTime, type Brief } from "../briefs";
import { BriefText, PastBriefs } from "../components/BriefText";
import { decideInCenter } from "../history";
import { adminMode, adminStorefront, api } from "../api";
import { kst, now } from "../clock";
import { Chip } from "../components/v2";
import { DEPT_SHORT, PART, STATUS_LABEL, won, josa } from "../format";
import { countRuns, kstDay, type WorkRun } from "../homeData";
import {
  ledger,
  PO_STATUS,
  QUOTE_STATE,
  quoteKey,
  stockState,
  type LedgerOrder,
  type LedgerQuote,
  type LedgerStock,
  type Payment,
} from "../ledger";
import { quoteNo, RUN_STATUS, runTitle, type Tone } from "../runData";
import type {
  CustomerCounts,
  Dashboard,
  DocumentRow,
  SalesStats,
  Ticket,
  TicketStatus,
} from "../types";
import { useData } from "../useData";
import { TicketModal } from "./IssuesPage";

// 좁은 칸에 맞춘 짧은 시각(시안 v17): 오늘이면 시:분, 지난 날은 월.일
// 날짜 판정과 표시 모두 한국 시간 기준이라 PC 시계·시간대를 바꿔도 같다 (이슈 #199)
const shortClock = kst({ hour: "2-digit", minute: "2-digit" });
function shortTime(iso: string): string {
  const day = kstDay(iso);
  if (day === kstDay(now())) return shortClock.format(new Date(iso));
  return `${Number(day.slice(5, 7))}.${Number(day.slice(8, 10))}`;
}

const ICONS = {
  center: ["#1d4ed8", "M5 4h14v16H5zM8.5 12l2.5 2.5 4.5-5"],
  talk: ["#6d3fc4", "M4 5h16v11H11l-5 4v-4H4zM8 10.5h8"],
  stock: ["#0c7a74", "M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8"],
  sales: ["#42526b", "M4 20h16M7 17v-5M12 17V6M17 17V10"],
  doc: ["#8a5a00", "M6 3h9l4 4v14H6zM15 3v4h4M9 12h7M9 16h7"],
} as const;

interface CenterBrief extends Brief {
  facts: Record<string, Record<string, unknown>>;
}

const METRICS = { orders: "결제 건수", revenue: "결제 금액" } as const;

function SalesChart({ days }: { days: SalesStats["trend"] }) {
  const [metric, setMetric] = useState<keyof typeof METRICS>("orders");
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

const TICKET_TONE: Record<TicketStatus, Tone> = {
  NEW: "red",
  CLASSIFIED: "amber",
  IN_PROGRESS: "blue",
  DONE: "green",
};
const DOC_STATUS: Record<DocumentRow["status"], [string, Tone]> = {
  INDEXED: ["등록됨", "green"],
  UPLOADED: ["등록 중", "amber"],
  FAILED: ["실패", "red"],
};
const ROWS = 5;

/** 최근 내역 한 줄 */
interface Row {
  key: string;
  tone: Tone;
  chip: string;
  text: string;
  side?: string;
  open?: () => void;
}

function RowList({
  rows,
  empty,
  loading = true,
}: {
  rows: Row[] | null;
  empty: string;
  loading?: boolean;
}) {
  if (!rows)
    return (
      <p className="note">
        <Say>{loading ? "불러오는 중…" : "불러오지 못했습니다. 화면을 새로 고쳐 주세요."}</Say>
      </p>
    );
  if (!rows.length) return <p className="note">{empty}</p>;
  return (
    <ul className="rows">
      {rows.map((r) => (
        <li key={r.key}>
          <Chip tone={r.tone}>{r.chip}</Chip>
          <span className="t" title={r.text}>
            {r.open ? (
              <button type="button" className="textlink" onClick={r.open}>
                {r.text}
              </button>
            ) : (
              r.text
            )}
          </span>
          {r.side && <small>{r.side}</small>}
        </li>
      ))}
    </ul>
  );
}

/** 업무 박스: 제목 → 현황 숫자 → 최근 내역 */
function WorkBox({
  icon,
  title,
  figures,
  onOpen,
  children,
}: {
  icon: keyof typeof ICONS;
  title: string;
  figures: [string, string][];
  onOpen: () => void;
  children: ReactNode;
}) {
  const [color, path] = ICONS[icon];
  return (
    <section className="box">
      <h2>
        <span className="hname">
          <span className="ico" style={{ background: color }}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={path} />
            </svg>
          </span>
          {title}
        </span>
        <button
          type="button"
          className="textlink"
          onClick={onOpen}
          aria-label={`${title} 전체 보기`}
        >
          전체 ›
        </button>
      </h2>
      <div className="figs">
        {figures.map(([label, value]) => (
          <p key={label}>
            {label}
            <b>{value}</b>
          </p>
        ))}
      </div>
      {children}
    </section>
  );
}

const count = (n: number | undefined, unit: string) =>
  n === undefined ? "-" : `${n.toLocaleString("ko-KR")}${unit}`;
const byTime = (a: string, b: string) => b.localeCompare(a);

function StockBox({
  stock,
  orders,
  go,
}: {
  stock: LedgerStock[] | null;
  orders: LedgerOrder[] | null;
  go: PageProps["go"];
}) {
  return (
    <WorkBox
      icon="stock"
      title="재고 관리"
      onOpen={() => go("stock")}
      figures={[
        [`관리 ${PART}`, count(stock?.length, "종")],
        ["부족", count(stock?.filter((s) => s.on_hand < s.safety_stock).length, "종")],
        ["품절", count(stock?.filter((s) => s.on_hand <= 0).length, "종")],
        // 발주·입고로 바뀌며 '승인' 단계가 없어졌다. 아직 확정하지 않은 발주 초안 수다
        ["발주 초안", count(orders?.filter((o) => o.status === "DRAFT").length, "건")],
      ]}
    >
      <StockRows stock={stock} orders={orders} go={go} />
    </WorkBox>
  );
}

function PcStockBox({
  stock,
  orders,
  go,
  onAccessLost,
}: {
  stock: LedgerStock[] | null;
  orders: LedgerOrder[] | null;
} & Pick<PageProps, "go" | "onAccessLost">) {
  const { state } = useAdminResource<CatalogHealth>("pc", "/catalog/health", { onAccessLost });
  const text = (n: () => number) =>
    state.status === "ready"
      ? count(n(), "종")
      : state.status === "loading"
        ? "조회 중…"
        : "조회 실패";
  const categories = state.status === "ready" ? state.data.categories : [];
  const total = state.status === "ready" ? state.data.total : 0;
  const known = categories.reduce((sum, c) => sum + c.stock_known, 0);
  const available = categories.reduce((sum, c) => sum + c.in_stock, 0);
  return (
    <WorkBox
      icon="stock"
      title="재고 관리"
      onOpen={() => go("stock")}
      figures={[
        [`전체 ${PART}`, text(() => total)],
        ["재고 있음", text(() => available)],
        ["품절", text(() => known - available)],
        ["수량 미확인", text(() => total - known)],
      ]}
    >
      <StockRows stock={stock} orders={orders} go={go} />
    </WorkBox>
  );
}

// 부족한 부품을 먼저, 남는 줄에 최근 발주서
function StockRows({
  stock,
  orders,
  go,
}: {
  stock: LedgerStock[] | null;
  orders: LedgerOrder[] | null;
  go: PageProps["go"];
}) {
  if (!stock || !orders) return <RowList rows={null} empty="" />;
  const recent = orders.slice(0, 3).map<Row>((o) => {
    const [chip, tone] = PO_STATUS[o.status] ?? [o.status, "gray"];
    const more = o.lines.length > 1 ? ` 외 ${o.lines.length - 1}종` : "";
    return {
      key: `o${o.output_id}`,
      tone,
      chip: `발주 ${chip}`,
      text: `${o.lines[0]?.name ?? "발주서"}${more}`,
      side: shortTime(o.created_at),
      open: () => go("orders", `?run=${o.run_id}`),
    };
  });
  const short = stock
    .filter((s) => s.on_hand < s.safety_stock)
    .sort((a, b) => a.on_hand - b.on_hand)
    .slice(0, ROWS - recent.length)
    .map<Row>((s) => ({
      key: `s${s.part_id}`,
      tone: stockState(s).tone,
      chip: s.on_hand <= 0 ? "품절" : "부족",
      text: s.name,
      side: `${s.on_hand}개 / 안전 ${s.safety_stock}개`,
      open: () => go("stock", `?part=${s.part_id}`),
    }));
  return (
    <RowList
      rows={[...short, ...recent]}
      empty={`부족한 ${PART}${josa(PART, "과", "와")} 최근 발주서가 없습니다.`}
    />
  );
}

export function CompanyHome({ tick, go, toast, onError, onAccessLost }: PageProps) {
  const isTeam = adminMode === "team";
  const { data, reload } = useData(
    () => api.get<Dashboard>("/api/admin/dashboard"),
    [tick],
    onError,
  );
  const { data: runs } = useData(() => api.get<WorkRun[]>("/api/admin/work/runs"), [tick], onError);
  const { data: stock } = useData(ledger.stock, [tick], onError);
  const { data: orders } = useData(ledger.orders, [tick], onError);
  const {
    data: tickets,
    loading: ticketsLoading,
    reload: reloadTickets,
  } = useData(() => api.get<Ticket[]>("/api/admin/tickets"), [tick], onError);
  // 팀 로그인에서는 확정 견적, 시연에서는 처리 상태가 붙은 견적 목록을 쓴다(구매·견적 화면과 같은 값)
  const { data: payments, loading: paymentsLoading } = useData<Payment[] | null>(
    () =>
      isTeam ? ledger.payments("", false, 0, ROWS).then((p) => p.payments) : Promise.resolve(null),
    [tick],
    onError,
  );
  const { data: quotes, loading: quotesLoading } = useData<LedgerQuote[] | null>(
    () => (isTeam ? Promise.resolve(null) : ledger.quotes()),
    [tick],
    onError,
  );
  const { data: brief, setData: setBrief } = useData(
    () => briefs.now<CenterBrief>(),
    [tick],
    onError,
  );
  // 센터장 화면과 같은 목록(발주·보류·고객 확인·에이전트)
  const { data: approvals, loading: approvalsLoading } = useData(ledger.approvals, [tick], onError);
  const { data: stats } = useData<SalesStats | null>(
    () => api.get("/api/admin/stats/sales?period=day"),
    [tick],
    onError,
  );
  const { data: docs } = useData<DocumentRow[] | null>(
    () => api.get("/api/admin/documents"),
    [tick],
    onError,
  );
  // 신규 고객은 고객 관리 화면과 같은 정의(가입한 지 이레 안)를 쓴다 (2026-12-30)
  const { data: people } = useData<CustomerCounts | null>(
    () => api.get("/api/admin/customers/counts"),
    [tick],
    onError,
  );
  const [ticket, setTicket] = useState<number | null>(null);
  const [past, setPast] = useState(false);
  const [making, setMaking] = useState(false);
  async function makeBrief() {
    setMaking(true);
    try {
      setBrief(await briefs.make<CenterBrief>());
    } catch (error) {
      onError(error);
    } finally {
      setMaking(false);
    }
  }
  if (!data || !runs) return <p className="v17 note">불러오는 중…</p>;

  const cards = data.cards;
  const counts = countRuns(runs);
  // 서버가 실행 기록을 최근 50건까지만 주므로, 50건이 모두 오늘 것이면 '이상'으로 적는다
  const runsCut = runs.length >= 50 && kstDay(runs[runs.length - 1].created_at) === kstDay(now());
  // 재고는 조회 시점 기준이다. 자료가 아직 없으면 0 이 아니라 '조회 중' 으로 적어
  // 실제 0 종과 미집계를 구분한다 (2026-12-30 사용자 지시).
  const shortRows = stock?.filter((s) => s.on_hand < s.safety_stock);
  const shortCount = shortRows ? count(shortRows.length, "종") : "조회 중";
  const shortHint = shortRows
    ? `품절 ${stock?.filter((s) => s.on_hand <= 0).length ?? 0}종 · 조회 시점 기준`
    : "재고를 불러오는 중";

  const waiting = approvals?.filter((a) => a.open);

  // 센터장: 사람이 정할 일
  const decide =
    waiting?.slice(0, ROWS).map<Row>((a) => ({
      key: a.key,
      tone: a.kind === "po" ? "amber" : "red",
      chip: a.kind === "po" || a.kind === "agent" ? "승인 대기" : "확인",
      text: {
        po: `견적 ${a.quote_id ?? "-"}번 발주 승인`,
        hold: `견적 ${a.quote_id ?? "-"}번 처리 확인`,
        block: `${a.customer ?? "고객"} 비속어 감지 확인`,
        agent:
          a.action === "TEMPORARY_SUSPENSION"
            ? `고객 ${a.customer ?? "?"} 이용 정지 여부`
            : "자동 점검 승인 건",
      }[a.kind],
      side: shortTime(a.at),
      open: () => decideInCenter(go, a.key),
    })) ?? null;
  // 센터장: 부서에서 방금 일어난 일
  const news = [...data.events]
    .reverse()
    .slice(0, ROWS)
    .map<Row>((e) => ({
      key: `e${e.event_id}`,
      tone: "gray",
      chip: e.department ? DEPT_SHORT[e.department] : "공통",
      // 이슈 기록에는 상태가 코드(DONE 등)로 남아 있어 우리말로 바꿔 보여 준다
      text: e.message.replace(
        /\b(NEW|CLASSIFIED|IN_PROGRESS|DONE)\b/g,
        (code) => STATUS_LABEL[code as TicketStatus],
      ),
      side: shortTime(e.occurred_at),
    }));

  // 고객 관리: 최근에 들어왔거나 끝난 이슈
  const lastAt = (t: Ticket) => t.closed_at ?? t.created_at;
  const issueRows =
    tickets &&
    [...tickets]
      .sort((a, b) => byTime(lastAt(a), lastAt(b)))
      .slice(0, ROWS)
      .map<Row>((t) => ({
        key: `t${t.ticket_id}`,
        tone: TICKET_TONE[t.status],
        chip: STATUS_LABEL[t.status],
        text: t.title,
        side: shortTime(lastAt(t)),
        open: () => setTicket(t.ticket_id),
      }));

  // 판매 관리: 최근 결제 견적
  const saleRows: Row[] | null = isTeam
    ? (payments?.map((p) => ({
        key: `p${p.quote_id}`,
        tone: "green",
        chip: "결제",
        text: `${p.items[0]?.name ?? "견적"}${p.items.length > 1 ? ` 외 ${p.items.length - 1}개` : ""}`,
        side: `${won(p.total_amount)}, ${shortTime(p.paid_at)}`,
        open: () => go("quotes"),
      })) ?? null)
    : (quotes?.slice(0, ROWS).map((q) => {
        const [chip, tone] = QUOTE_STATE[quoteKey(q.run)];
        return {
          key: `q${q.quote_id}`,
          tone,
          chip,
          text: `견적 ${q.quote_id}번 ${q.customer}`,
          side: `${won(q.total_amount)}, ${shortTime(q.paid_at)}`,
          open: () => go("quotes", `?quote=${q.quote_id}`),
        };
      }) ?? null);
  const week = stats?.trend.slice(-7);

  // 운영 관리: 최근 고친 문서를 먼저, 남는 줄에 최근 업무 실행 기록
  const docRows = [...(docs ?? [])]
    .sort((a, b) => byTime(a.updated_at, b.updated_at))
    .slice(0, 2)
    .map<Row>((d) => {
      const [chip, tone] = DOC_STATUS[d.status];
      return {
        key: `d${d.doc_id}`,
        tone,
        chip: `문서 ${chip}`,
        text: d.title,
        side: shortTime(d.updated_at),
        open: () => go("documents"),
      };
    });
  const runRows = runs.slice(0, ROWS - docRows.length).map<Row>((r) => {
    const [chip, tone] = RUN_STATUS[r.status];
    const quote = quoteNo(r.source_ref);
    return {
      key: `w${r.run_id}`,
      tone,
      chip: `실행 ${chip}`,
      text: `${runTitle(r.procedure)}${quote ? ` (견적 ${quote}번)` : ""}`,
      side: shortTime(r.updated_at),
      open: () => go("runs", quote ? `?quote=${quote}` : ""),
    };
  });
  const officeRows = [...docRows, ...runRows];

  return (
    <div className="v17 home">
      <h1 className="sr">기업 홈</h1>
      <section className="box">
        <h2>
          <span className="hname">
            <span className="ico" style={{ background: ICONS.center[0] }}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d={ICONS.center[1]} />
              </svg>
            </span>
            센터장{brief && ` ${brief.title}`}
            {brief && (
              <small>
                {shortTime(brief.at) === briefTime(brief.at) ? "" : `${shortTime(brief.at)} `}
                {briefTime(brief.at)} 기준
              </small>
            )}
          </span>
          <span className="hlinks">
            <button type="button" className="textlink" onClick={makeBrief} disabled={making}>
              {making ? "브리핑 만드는 중…" : "브리핑 하기"}
            </button>
            <button type="button" className="textlink" onClick={() => setPast(true)}>
              지난 브리핑
            </button>
            <button type="button" className="textlink" onClick={() => go("center")}>
              센터장에게 묻기 ›
            </button>
            <button type="button" className="textlink" onClick={() => go("approve")}>
              처리 이력 ›
            </button>
          </span>
        </h2>
        {brief && (
          <div className="brieftext">
            {/* 센터장의 말과 부서 줄만 보여 준다. 정할 일 건수는 바로 아래 숫자 칸에 있다 */}
            <BriefText text={brief.text} deptOnly />
          </div>
        )}
        {/* 홈 요약은 상담·판매·신규 고객·재고 네 가지다 (2026-12-30 사용자 지시).
            앞서 있던 발주 승인·보류 견적·비속어·이용 정지 건수는 아래 '이슈' 목록과
            처리 이력에서 보므로 여기서 뺐다. 오늘 수치는 KST 오늘, 재고는 조회 시점. */}
        <div className="figs">
          {(
            [
              ["오늘 상담", count(cards.consultations_today, "건"), "오늘(KST) 시작한 상담"],
              ["오늘 판매", won(cards.sales_today), `결제 ${count(cards.orders_today, "건")}`],
              [
                "신규 고객",
                count(people?.fresh, "명"),
                people ? "가입한 지 이레 안" : "불러오는 중",
              ],
              ["재고 부족", shortCount, shortHint],
            ] as const
          ).map(([label, value, hint]) => (
            <p key={label} title={hint}>
              {label}
              <b>{value}</b>
            </p>
          ))}
        </div>
        <div className="cols">
          <div>
            <h3>이슈</h3>
            <RowList
              loading={approvalsLoading}
              rows={decide}
              empty="지금 승인하거나 확인할 일이 없습니다."
            />
          </div>
          <div>
            <h3>부서 최근 소식</h3>
            <RowList rows={news} empty="아직 들어온 소식이 없습니다." />
          </div>
        </div>
      </section>

      <div className="works">
        <WorkBox
          icon="talk"
          title="상담·고객관리"
          onOpen={() => go("issues")}
          figures={[
            ["오늘 상담", count(cards.consultations_today, "건")],
            ["끝나지 않은 상담", count(cards.consultations_live, "건")],
            ["미완료 이슈", count(cards.open_tickets, "건")],
            // '신규 가입' 은 고객 관리 화면 위 숫자와 같은 값이다
            ["신규 가입", count(people?.fresh, "명")],
          ]}
        >
          <RowList loading={ticketsLoading} rows={issueRows} empty="아직 접수된 이슈가 없습니다." />
        </WorkBox>

        <WorkBox
          icon="sales"
          title="판매 관리"
          onOpen={() => go("sales")}
          figures={[
            ["오늘 결제", count(cards.orders_today, "건")],
            ["오늘 매출", won(cards.sales_today)],
            [
              "최근 7일 결제",
              count(
                week?.reduce((sum, d) => sum + d.orders, 0),
                "건",
              ),
            ],
            // 판매 통계와 같은 기준(오늘)으로만 둔다. 보류 견적은 견적 화면 몫이라 뺐다
            ["건당 평균", stats ? won(stats.summary.average_order) : "집계 중"],
          ]}
        >
          <RowList
            loading={isTeam ? paymentsLoading : quotesLoading}
            rows={saleRows}
            empty="아직 결제된 견적이 없습니다."
          />
        </WorkBox>

        {isTeam && adminStorefront === "pc" ? (
          <PcStockBox stock={stock} orders={orders} go={go} onAccessLost={onAccessLost} />
        ) : (
          <StockBox stock={stock} orders={orders} go={go} />
        )}

        <WorkBox
          icon="doc"
          title="운영 관리"
          onOpen={() => go("documents")}
          figures={[
            ["정책 문서", count(docs?.length, "건")],
            ["오늘 작업", `${count(counts.today, "건")}${runsCut ? " 이상" : ""}`],
            ["오늘 실패", count(counts.failed, "건")],
          ]}
        >
          <RowList rows={officeRows} empty="최근에 고친 정책 문서나 작업 기록이 없습니다." />
        </WorkBox>
      </div>

      <section className="box">
        <h2>
          최근 7일 판매
          <button type="button" className="textlink" onClick={() => go("sales")}>
            판매 통계 ›
          </button>
        </h2>
        <SalesChart days={week ?? []} />
      </section>

      {past && <PastBriefs onClose={() => setPast(false)} onError={onError} />}
      {ticket && (
        <TicketModal
          id={ticket}
          onClose={() => setTicket(null)}
          onError={onError}
          toast={toast}
          onChanged={() => {
            void reload();
            void reloadTickets();
          }}
        />
      )}
    </div>
  );
}
