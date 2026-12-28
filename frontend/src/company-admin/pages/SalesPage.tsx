// 판매 통계: 지표 카드 · 추이 그래프 · 판매 상위/품목군/수요 분석 표 · 구매 내역 탭
// 구매·견적은 독립 메뉴에서 빼 여기 탭으로 옮겼다 (2026-12-28 사용자 지시).
// 용어는 유통·MD 실무어를 쓴다 (R20 확장).
import { Say } from "../ui";
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { adminStorefront, api } from "../api";
import { BarCell, Chip, Seg } from "../components/v2";
import { AgentBar, More, type AskFn, type Topic } from "../components/AgentBar";
import { CATEGORY_LABEL, percent, shortWon, when, won } from "../format";
import type { SalesCalendar, SalesStats, TodayBoard } from "../types";
import { PurchasesPage } from "./PurchasesPage";
import { useData } from "../useData";

type Period = SalesStats["period"];
type Metric = "revenue" | "orders";
const PERIOD_WORD: Record<Period, string> = { day: "일일", week: "주간", month: "월간" };
// 같은 자리의 표라도 어드민마다 고객에게 묻는 것이 달라 말을 따로 쓴다
const WANTED =
  adminStorefront === "interior"
    ? {
        title: "수요 분석 — 공간·예산",
        use: "놓을 공간",
        note: "가구 상담에서 고객이 한 말로 셉니다. 공간이나 예산을 말하지 않은 상담은 빠집니다.",
      }
    : {
        title: "수요 분석 — 용도·예산",
        use: "용도",
        note: "상담 설문에서 고른 용도와 예산으로 셉니다. 설문이 없으면 고객이 한 말에서 찾고, 그래도 없으면 빠집니다.",
      };
const category = (key: string) => CATEGORY_LABEL[key] ?? key;
const maxOf = (values: number[]) => Math.max(1, ...values);
/** 결제로 이어지지 않은 상담 수. 전환율을 상담 수에 되곱해 센다(소수점은 반올림) */
const lostOf = (summary: SalesStats["summary"]) =>
  summary.consultations -
  Math.min(summary.consultations, Math.round(summary.conversion * summary.consultations));

function Trend({
  trend,
  metric,
  asTable,
}: {
  trend: SalesStats["trend"];
  metric: Metric;
  asTable: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const tip = (t: SalesStats["trend"][number]) =>
    `${t.label} · 매출 ${won(t.revenue)} · 결제 ${t.orders}건`;
  if (asTable) {
    return (
      <div className="sltablewrap">
        <table className="sltable">
          <thead>
            <tr>
              <th>기간</th>
              <th className="r">매출</th>
              <th className="r">결제 건수</th>
            </tr>
          </thead>
          <tbody>
            {[...trend].reverse().map((t) => (
              <tr key={t.label}>
                <td>{t.label}</td>
                <td className="r">{won(t.revenue)}</td>
                <td className="r">{t.orders}건</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  const max = maxOf(trend.map((t) => t[metric]));
  const format = (v: number) => (metric === "revenue" ? shortWon(v) : `${v}건`);
  return (
    <>
      <div className="scroll slscroll">
        <div
          className="slchart"
          /* 달력과 한 줄에 서면서 칸이 좁아졌다. 칸이 많으면 최소 너비를 줄여
             가로 스크롤 없이 한눈에 들어오게 한다 (2026-12-28). */
          style={{
            gridTemplateColumns: `repeat(${trend.length},minmax(${trend.length > 8 ? 30 : 46}px,1fr))`,
          }}
        >
          {trend.map((t, i) => (
            <button
              key={t.label}
              type="button"
              className="slcol"
              aria-label={tip(t)}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(i)}
              onClick={() => setHover(i)}
            >
              <span className="slplot">
                <span className="slfill" style={{ height: `${(t[metric] / max) * 100}%` }}>
                  {t[metric] > 0 ? <em>{format(t[metric])}</em> : null}
                </span>
              </span>
              <span className="slx">{t.label}</span>
            </button>
          ))}
        </div>
      </div>
      <p className="slread" aria-live="polite">
        {hover !== null && trend[hover]
          ? tip(trend[hover])
          : "막대에 마우스를 올리면 자세한 값이 나옵니다."}
      </p>
    </>
  );
}

/** 일별 구매 현황 달력 (2026-12-28 사용자 지시: 쇼핑몰 어드민의 '일별 주문 현황').
 *
 * 왼쪽 추이 그래프 옆에 나란히 둔다. 구매가 있는 날에 점이 찍히고, 날짜를 누르면
 * 그날 구매가 오른쪽에 뜬다.
 */
function Calendar({ tick, onError, ask }: Pick<PageProps, "tick" | "onError"> & { ask: AskFn }) {
  const [month, setMonth] = useState("");
  const [date, setDate] = useState("");
  const { data } = useData(
    () =>
      api.get<SalesCalendar>(
        `/api/admin/stats/calendar?month=${encodeURIComponent(month)}&date=${encodeURIComponent(date)}`,
      ),
    [tick, month, date],
    onError,
  );
  if (!data) return <p className="empty">불러오는 중…</p>;

  const [year, mon] = [Number(data.month.slice(0, 4)), Number(data.month.slice(5, 7))];
  const shift = (by: number) => {
    const moved = new Date(Date.UTC(year, mon - 1 + by, 1));
    setMonth(`${moved.getUTCFullYear()}-${String(moved.getUTCMonth() + 1).padStart(2, "0")}`);
    setDate("");
  };
  const found = new Map(data.days.map((d) => [d.date, d]));
  const blanks = new Date(Date.UTC(year, mon - 1, 1)).getUTCDay();
  const length = new Date(Date.UTC(year, mon, 0)).getUTCDate();
  const picked = data.date || "";
  const sum = data.rows.reduce((total, r) => total + r.amount, 0);

  return (
    <div className={`sl2cal${picked ? " on" : ""}`}>
      <section className="box slbox">
        <div className="slhead">
          <h2>일별 구매 현황</h2>
          <span className="slcalnav">
            <button type="button" className="lnk" aria-label="앞 달" onClick={() => shift(-1)}>
              ‹
            </button>
            <b>
              {year}년 {mon}월
            </b>
            <button type="button" className="lnk" aria-label="다음 달" onClick={() => shift(1)}>
              ›
            </button>
          </span>
        </div>
        <div className="slcal" role="grid" aria-label={`${year}년 ${mon}월 구매 현황`}>
          {["일", "월", "화", "수", "목", "금", "토"].map((name) => (
            <span key={name} className="slcalhead">
              {name}
            </span>
          ))}
          {Array.from({ length: blanks }, (_, i) => (
            <span key={`blank${i}`} />
          ))}
          {Array.from({ length }, (_, i) => {
            const day = `${data.month}-${String(i + 1).padStart(2, "0")}`;
            const got = found.get(day);
            const on = picked === day;
            return (
              <button
                key={day}
                type="button"
                className={`slcalday${on ? " on" : ""}${day === data.today ? " today" : ""}`}
                aria-pressed={on}
                aria-label={`${i + 1}일${got ? ` 구매 ${got.orders}건` : " 구매 없음"}`}
                onClick={() => setDate(on ? "" : day)}
              >
                {i + 1}
                {got ? <i aria-hidden="true" /> : null}
              </button>
            );
          })}
        </div>
        <p className="slsub">
          이 달 구매 {data.month_total.orders.toLocaleString()}건 ·{" "}
          {shortWon(data.month_total.revenue)}원. 점이 찍힌 날에 구매가 있습니다.
        </p>
      </section>
      {/* 날짜를 고르기 전에는 이 칸을 그리지 않는다. 빈 안내만 든 칸이
          줄을 어긋나게 했다 (2026-12-28 사용자 지적). */}
      {picked && (
        <section className="box slbox">
          <div className="slhead">
            <h2>{picked.replace(/-/g, ".")}</h2>
            <button type="button" className="lnk" onClick={() => setDate("")}>
              닫기
            </button>
            {data.rows.length > 0 && (
              <More
                ask={ask}
                label={`${picked} 구매`}
                question={`${picked} 하루 구매 ${data.rows.length}건, 합계 ${sum.toLocaleString()}원입니다. 이 날이 다른 날과 견줘 어떤지 설명해 주세요.`}
              />
            )}
          </div>
          {data.rows.length ? (
            <>
              <p className="slsub">
                구매 {data.rows.length.toLocaleString()}건 · {won(sum)}
              </p>
              <ul className="sldaylist">
                {data.rows.map((r) => (
                  <li key={r.quote_id}>
                    <span className="sldaytop">
                      <Chip tone="green">구매 확정</Chip>
                      <b>{r.summary}</b>
                    </span>
                    <small>
                      {r.customer} · {when(r.paid_at)}
                    </small>
                    <em>{won(r.amount)}</em>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="slsub">이 날은 구매가 없습니다.</p>
          )}
        </section>
      )}
    </div>
  );
}

function Ranking({
  head,
  rows,
  unit,
}: {
  head: [string, string];
  rows: { label: string; value: number }[];
  unit: string;
}) {
  if (!rows.length) return <p className="slsub">기록이 없습니다.</p>;
  const max = maxOf(rows.map((r) => r.value));
  return (
    <table className="sltable">
      <thead>
        <tr>
          <th>{head[0]}</th>
          <th>{head[1]}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.label}>
            <td>{r.label}</td>
            <BarCell value={r.value} max={max} text={`${r.value.toLocaleString()}${unit}`} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** 표 하나를 통째로 에이전트에게 넘길 때 쓰는 줄 (2026-12-28 사용자 지시:
 *  줄마다 화살표를 달지 말고 표마다 하나로 일괄해서 묻는다). */
function askList(rows: { label: string; value: string }[]) {
  return rows.map((r) => `${r.label} ${r.value}`).join(", ");
}

/** 오늘 현황 띠 (2026-12-28 사용자 지시).
 *
 * 기간을 어떻게 고르든 맨 위는 늘 오늘 치다. 탭 밖에 둬서 구매 이력에서도 보인다.
 * 쇼핑몰 어드민의 '오늘 주문 처리 현황' 자리인데, 우리 자료에 없는 반품 확정·
 * 관리자 주문·탈퇴자는 만들지 않고 실제로 세는 값만 올린다.
 */
function Today({ tick, onError }: Pick<PageProps, "tick" | "onError">) {
  const { data } = useData(() => api.get<TodayBoard>("/api/admin/stats/today"), [tick], onError);
  if (!data) return null;
  const gap = data.revenue - data.revenue_before;
  const day = data.date.slice(5).replace("-", "월 ") + "일";
  return (
    // 꾸밈은 .bw .v2 아래에만 걸려 있어 이 띠도 v2 안에 있어야 한다
    <div className="v17 v2">
      <div className="tdrow">
        <section className="box tdbar" aria-label="오늘 판매 현황">
          <h3>
            오늘 판매 <small>{day} 기준</small>
          </h3>
          <dl>
            <div>
              <dt>매출</dt>
              <dd>
                {won(data.revenue)}
                {data.revenue_before > 0 && (
                  <em>
                    {" "}
                    어제보다 {gap >= 0 ? "+" : "−"}
                    {shortWon(Math.abs(gap))}
                  </em>
                )}
              </dd>
            </div>
            <div>
              <dt>구매 확정</dt>
              <dd>
                {data.orders.toLocaleString()}건
                <em> 어제 {data.orders_before.toLocaleString()}건</em>
              </dd>
            </div>
            <div>
              <dt>새 상담</dt>
              <dd>{data.consultations.toLocaleString()}건</dd>
            </div>
            <div>
              <dt>교환·환불 문의</dt>
              <dd className={data.issues > 0 ? "warn" : ""}>{data.issues.toLocaleString()}건</dd>
            </div>
            <div>
              <dt>넘어온 고객</dt>
              <dd className={data.handoffs > 0 ? "warn" : ""}>
                {data.handoffs.toLocaleString()}건{data.handoffs > 0 && <em> 아직 처리 전</em>}
              </dd>
            </div>
          </dl>
        </section>
        <section className="box tdbar" aria-label="오늘 고객 현황">
          <h3>오늘 고객</h3>
          <dl>
            <div>
              <dt>새로 가입</dt>
              <dd>{data.joined.toLocaleString()}명</dd>
            </div>
            <div>
              <dt>전체 고객</dt>
              <dd>{data.customers.toLocaleString()}명</dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  );
}

// 판매 통계 안의 큰 탭 (2026-12-28 사용자 지시).
type Tab = "stats" | "orders";

export function SalesPage(props: PageProps) {
  // 다른 화면에서 ?quote=번호 로 들어오면 구매 이력을 먼저 보인다.
  const [tab, setTab] = useState<Tab>(() =>
    new URLSearchParams(window.location.search).get("quote") ? "orders" : "stats",
  );
  // 기간은 에이전트도 알아야 해서 여기서 쥔다 (2026-12-28).
  const [period, setPeriod] = useState<Period>("day");
  const [topic, setTopic] = useState<Topic | null>(null);
  return (
    <>
      <div className="cshead">
        <h1>판매 통계</h1>
      </div>
      {/* 기간 고르개와 생김새가 같아 헷갈리던 것을 밑줄 탭으로 (2026-12-28 사용자 지적).
          이름도 '실적/이력'처럼 막연한 말 대신 무엇이 들었는지로 바꿨다. */}
      <div className="v17 v2">
        <div className="bigtabs" role="tablist" aria-label="판매 통계 보는 곳">
          {(
            [
              ["stats", "매출 현황"],
              ["orders", "구매 내역"],
            ] as [Tab, string][]
          ).map(([key, name]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
            >
              {name}
            </button>
          ))}
        </div>
      </div>
      <Today tick={props.tick} onError={props.onError} />
      {tab === "stats" ? (
        <StatsBoard {...props} period={period} setPeriod={setPeriod} ask={setTopic} />
      ) : (
        <PurchasesPage {...props} />
      )}
      {/* 에이전트 칸은 늘 맨 아래 하나다. 화면 아래에 붙여 두려면 스크롤 칸의
          바로 아래 자식이 sticky 여야 해서 감싸는 칸에 건다 (2026-12-28) */}
      <div className="v17 v2 slchatwrap">
        <AgentBar
          title="판매 통계 에이전트"
          path="/api/admin/sales"
          period={period}
          intro="이 화면의 매출·구매·상담 숫자를 함께 보고 있습니다. 표나 카드 끝의 › 를 누르면 그 항목만 풀어 드립니다. 광고비·경쟁사 자료는 없습니다."
          hints={(t) =>
            t
              ? [
                  `${t.label}은(는) 지난 기간과 견줘 어떤가요?`,
                  `${t.label}을(를) 두고 먼저 손볼 것은 무엇인가요?`,
                ]
              : [
                  "이 기간 숫자에서 가장 눈에 띄는 것은 무엇인가요?",
                  "상담은 많은데 구매로 안 간 까닭을 자료에서 짚어 주세요.",
                  "지금 밀어 볼 만한 품목군은 어디인가요?",
                ]
          }
          onError={props.onError}
          toast={props.toast}
          tick={props.tick}
          topic={topic}
          onClearTopic={() => setTopic(null)}
        />
      </div>
    </>
  );
}

function StatsBoard({
  tick,
  onError,
  period,
  setPeriod,
  ask,
}: PageProps & { period: Period; setPeriod: (p: Period) => void; ask: AskFn }) {
  const [metric, setMetric] = useState<Metric>("revenue");
  const [asTable, setAsTable] = useState(false);
  const { data } = useData(
    () => api.get<SalesStats>(`/api/admin/stats/sales?period=${period}`),
    [tick, period],
    onError,
  );
  const shareSum = data?.category_share.reduce((sum, c) => sum + c.revenue, 0) ?? 0;
  const diff = data ? data.summary.revenue - shareSum : 0;
  const demand = data?.demand_vs_sales ?? [];

  return (
    <div className="v17 v2">
      <div className="cshead">
        <Seg<Period>
          label="기간"
          value={period}
          onPick={setPeriod}
          options={[
            // 묶는 단위를 이름으로 쓴다 (2026-12-28 사용자 지시).
            ["day", "일일"],
            ["week", "주간"],
            ["month", "월간"],
          ]}
        />
      </div>
      {!data ? (
        <p className="empty">불러오는 중…</p>
      ) : (
        <>
          {/* 설명은 '무엇을 센 값인지'만 짧게 (2026-12-28 사용자 지시: 모르는 것을
              굳이 쓰지 않는다). 더 알고 싶으면 제목 옆 › 로 에이전트에게 묻는다. */}
          <div className="slkpi">
            {[
              [
                "매출",
                won(data.summary.revenue),
                "구매 확정 금액",
                `이 기간 매출은 ${won(data.summary.revenue)}입니다. 어느 날·어느 품목군에서 나왔는지, 흐름이 어떤지 설명해 주세요.`,
              ],
              [
                "구매 건수",
                `${data.summary.orders.toLocaleString()}건`,
                `평균 ${won(data.summary.average_order)}`,
                `구매 ${data.summary.orders}건, 평균 ${won(data.summary.average_order)}입니다. 건수와 평균 구매액이 어떤 수준인지 설명해 주세요.`,
              ],
              [
                "상담 건수",
                `${data.summary.consultations.toLocaleString()}건`,
                "새로 시작한 상담",
                `이 기간 상담은 ${data.summary.consultations}건입니다. 상담이 어떤 용도·예산으로 들어왔는지 설명해 주세요.`,
              ],
              [
                "구매 전환율",
                percent(data.summary.conversion),
                "상담 중 구매로 간 비율",
                `구매 전환율이 ${percent(data.summary.conversion)}입니다. 어디서 막히는지 자료에서 짚어 주세요.`,
              ],
              // 고객 피드백 화면에 있던 값을 여기로 옮겼다(2026-12-24)
              [
                "구매로 이어지지 않은 상담",
                `${lostOf(data.summary).toLocaleString()}건`,
                data.summary.consultations
                  ? `상담의 ${percent(1 - data.summary.conversion)}`
                  : "이 기간 상담 없음",
                `구매로 이어지지 않은 상담이 ${lostOf(data.summary)}건입니다. 이 상담들이 무엇을 원했는지, 판 것과 어떻게 다른지 설명해 주세요.`,
              ],
            ].map(([title, value, hint, question]) => (
              <div key={title} className="box">
                <h3>
                  {title}
                  <More ask={ask} label={title} question={question} />
                </h3>
                <b>{value}</b>
                <small>{hint}</small>
              </div>
            ))}
          </div>
          {/* 추이 그래프와 달력을 한 줄에 나란히 둔다 (2026-12-28 사용자 지시:
              그래프가 혼자 너무 컸다). 그래프 높이는 .slchart 에서 줄였다. */}
          <div className="slrow3">
            <section className="box slbox">
              <div className="slhead">
                <h2>{metric === "revenue" ? "매출 추이" : "구매 건수 추이"}</h2>
                <Seg<Metric>
                  label="그래프 값"
                  value={metric}
                  onPick={setMetric}
                  options={[
                    ["revenue", "매출"],
                    ["orders", "구매 건수"],
                  ]}
                />
                <button
                  type="button"
                  className="act"
                  aria-pressed={asTable}
                  onClick={() => setAsTable(!asTable)}
                >
                  {asTable ? "그래프" : "표"}
                </button>
                <More
                  ask={ask}
                  label={metric === "revenue" ? "매출 추이" : "구매 건수 추이"}
                  question={`${PERIOD_WORD[period]} 추이입니다: ${data.trend
                    .map((t) => `${t.label} 매출 ${t.revenue}원·${t.orders}건`)
                    .join(", ")}. 어느 칸이 튀는지, 왜 그런지 설명해 주세요.`}
                />
              </div>
              <Trend key={period} trend={data.trend} metric={metric} asTable={asTable} />
            </section>
            <Calendar tick={tick} onError={onError} ask={ask} />
          </div>
          <div className="sl2">
            <section className="box slbox">
              <div className="slhead">
                <h2>판매 상위 품목 10</h2>
                <More
                  ask={ask}
                  label="판매 상위 품목"
                  question={`많이 나간 품목은 ${askList(
                    data.top10.map((t) => ({
                      label: `${t.name}(${category(t.category)})`,
                      value: `${t.sold}개·${won(t.revenue)}`,
                    })),
                  )} 입니다. 어떤 품목이 왜 많이 나갔는지, 품목군이 쏠려 있는지 설명해 주세요.`}
                />
              </div>
              {data.top10.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>품목</th>
                      <th>판매 수량</th>
                      <th className="r">품목 금액</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.top10.map((t) => (
                      <tr key={`${t.category}:${t.name}`}>
                        {/* 이름만으로는 무슨 부품인지 모른다 (2026-12-28 사용자 지적) */}
                        <td className="slname">
                          <Chip tone="gray">{category(t.category)}</Chip>
                          <span>{t.name}</span>
                        </td>
                        <BarCell
                          value={t.sold}
                          max={maxOf(data.top10.map((x) => x.sold))}
                          text={`${t.sold}개`}
                        />
                        <td className="r">{shortWon(t.revenue)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="slsub">판매 기록이 없습니다.</p>
              )}
            </section>
            <section className="box slbox">
              <div className="slhead">
                <h2>품목군별 매출</h2>
                <More
                  ask={ask}
                  label="품목군별 매출"
                  question={`품목군별 매출은 ${askList(
                    data.category_share.map((c) => ({
                      label: category(c.category),
                      value: `${won(c.revenue)}·${percent(c.ratio)}`,
                    })),
                  )} 입니다. 어디에 쏠려 있는지, 상담 수요와 견줘 어떤지 설명해 주세요.`}
                />
              </div>
              {data.category_share.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>품목군</th>
                      <th>품목 금액</th>
                      <th className="r">비중</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.category_share.map((c) => (
                      <tr key={c.category}>
                        <td>{category(c.category)}</td>
                        <BarCell
                          value={c.revenue}
                          max={maxOf(data.category_share.map((x) => x.revenue))}
                          text={shortWon(c.revenue)}
                        />
                        <td className="r">{percent(c.ratio)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="slsub">판매 기록이 없습니다.</p>
              )}
              {diff !== 0 && data.category_share.length > 0 && (
                <p className="slsub">
                  {/* 숫자 두 개의 기준이 다르다는 것을 경고가 아니라 설명으로 적는다 (2026-12-28). */}
                  품목군 합계가 매출과 <b>{won(Math.abs(diff))} 다릅니다</b>. 매출은 견적서에 적힌
                  총액이고, 품목군은 품목 단가 × 수량의 합입니다. 견적 총액에는 조립비처럼 품목이
                  아닌 금액이 들어가므로 두 값은 원래 다릅니다.
                </p>
              )}
            </section>
            <section className="box slbox">
              <div className="slhead">
                <h2>수요 분석 — 품목군별</h2>
                {demand.length > 0 && (
                  <More
                    ask={ask}
                    label="수요 분석"
                    question={`상담에서 원한 것과 실제 판매는 ${askList(
                      demand.map((d) => ({
                        label: category(d.category),
                        value: `수요 ${d.demand}건·판매 ${d.sold}개`,
                      })),
                    )} 입니다. 수요와 판매가 어긋나는 품목군과 그 까닭을 설명해 주세요.`}
                  />
                )}
              </div>
              {demand.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>품목군</th>
                      <th>상담 수요</th>
                      <th>실제 판매</th>
                    </tr>
                  </thead>
                  <tbody>
                    {demand.map((d) => (
                      <tr key={d.category}>
                        <td>{category(d.category)}</td>
                        <BarCell
                          value={d.demand}
                          max={maxOf(demand.map((x) => x.demand))}
                          text={`${d.demand}건`}
                        />
                        <BarCell
                          value={d.sold}
                          max={maxOf(demand.map((x) => x.sold))}
                          text={`${d.sold}개`}
                        />
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="slsub">기록이 없습니다.</p>
              )}
              <p className="slsub">
                <Say>
                  단위가 달라(상담 건 / 판매 개) 막대 길이는 열마다 따로 잽니다. 상담 수요는
                  상담에서 고객이 말한 품목과 보유 부품 설문으로 셉니다.
                </Say>
              </p>
            </section>
            <section className="box slbox">
              <div className="slhead">
                <h2>{WANTED.title}</h2>
                <More
                  ask={ask}
                  label={WANTED.title}
                  question={`상담에서 고른 ${WANTED.use}는 ${askList(
                    data.uses.map((u) => ({ label: u.label, value: `${u.count}건` })),
                  )}, 예산은 ${askList(
                    data.budgets.map((b) => ({ label: b.label, value: `${b.count}건` })),
                  )} 입니다. 고객이 무엇을 원하는지, 실제 판매와 어떻게 다른지 설명해 주세요.`}
                />
              </div>
              <Ranking
                head={[WANTED.use, "상담 건수"]}
                unit="건"
                rows={data.uses.map((u) => ({ label: u.label, value: u.count }))}
              />
              <Ranking
                head={["예산", "상담 건수"]}
                unit="건"
                rows={data.budgets.map((b) => ({ label: b.label, value: b.count }))}
              />
              <p className="slsub">
                <Say>{WANTED.note}</Say>
              </p>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
