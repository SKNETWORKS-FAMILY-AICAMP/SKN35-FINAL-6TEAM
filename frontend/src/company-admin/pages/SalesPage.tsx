// 판매 통계(시안 v17, 관리자): 요약 4칸 · 추이 그래프/표 · 순위와 분야 표 4개
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { BarCell, Seg } from "../components/v2";
import { CATEGORY_LABEL, percent, shortWon, won } from "../format";
import type { SalesStats } from "../types";
import { useData } from "../useData";

type Period = SalesStats["period"];
type Metric = "revenue" | "orders";
const category = (key: string) => CATEGORY_LABEL[key] ?? key;
const maxOf = (values: number[]) => Math.max(1, ...values);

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
          style={{ gridTemplateColumns: `repeat(${trend.length},minmax(46px,1fr))` }}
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
                  {t[metric] > 0 && (t[metric] === max || i === trend.length - 1) ? (
                    <em>{format(t[metric])}</em>
                  ) : null}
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
          : "막대에 마우스를 올리면 값이 나옵니다."}
      </p>
    </>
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

export function SalesPage({ tick, onError }: PageProps) {
  const [period, setPeriod] = useState<Period>("day");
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
        <h1>판매 통계</h1>
        <Seg<Period>
          label="기간"
          value={period}
          onPick={setPeriod}
          options={[
            ["day", "최근 14일"],
            ["week", "최근 12주"],
            ["month", "최근 6개월"],
          ]}
        />
      </div>
      {!data ? (
        <p className="empty">불러오는 중…</p>
      ) : (
        <>
          <div className="slkpi">
            {[
              ["매출", won(data.summary.revenue), "결제 견적 금액의 합"],
              [
                "결제 건수",
                `${data.summary.orders.toLocaleString()}건`,
                `평균 ${won(data.summary.average_order)}`,
              ],
              [
                "상담 건수",
                `${data.summary.consultations.toLocaleString()}건`,
                "같은 기간에 시작한 상담",
              ],
              [
                "상담 → 결제 전환율",
                percent(data.summary.conversion),
                "결제 견적이 붙은 상담 비율",
              ],
            ].map(([title, value, hint]) => (
              <div key={title} className="box">
                <h3>{title}</h3>
                <b>{value}</b>
                <small>{hint}</small>
              </div>
            ))}
          </div>
          <section className="box slbox">
            <div className="slhead">
              <h2>{metric === "revenue" ? "매출 추이" : "결제 건수 추이"}</h2>
              <Seg<Metric>
                label="그래프 값"
                value={metric}
                onPick={setMetric}
                options={[
                  ["revenue", "매출"],
                  ["orders", "결제 건수"],
                ]}
              />
              <button
                type="button"
                className="act"
                aria-pressed={asTable}
                onClick={() => setAsTable(!asTable)}
              >
                {asTable ? "그래프로 보기" : "표로 보기"}
              </button>
            </div>
            <Trend key={period} trend={data.trend} metric={metric} asTable={asTable} />
          </section>
          <div className="sl2">
            <section className="box slbox">
              <div className="slhead">
                <h2>부품 판매 순위 (수량, 상위 10)</h2>
              </div>
              {data.top10.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>부품</th>
                      <th>판매 수량</th>
                      <th className="r">품목 금액</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.top10.map((t) => (
                      <tr key={`${t.category}:${t.name}`}>
                        <td>{t.name}</td>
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
                <h2>분야별 매출</h2>
              </div>
              {data.category_share.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>분야</th>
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
                <p className="slwarn">
                  분야 합계가 매출보다{" "}
                  <b>
                    {won(Math.abs(diff))} {diff > 0 ? "적습니다" : "많습니다"}
                  </b>
                  . 매출은 견적 금액, 분야는 품목 금액으로 계산합니다.
                </p>
              )}
            </section>
            <section className="box slbox">
              <div className="slhead">
                <h2>상담에서 원한 분야 · 판매 수량</h2>
              </div>
              {demand.length ? (
                <table className="sltable">
                  <thead>
                    <tr>
                      <th>분야</th>
                      <th>원한 상담</th>
                      <th>판매 수량</th>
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
                단위가 달라(상담 건 / 판매 개) 막대 길이는 열마다 따로 잽니다. 원한 분야는 상담
                설문에서 고른 분야를 셉니다.
              </p>
            </section>
            <section className="box slbox">
              <div className="slhead">
                <h2>상담 목적</h2>
              </div>
              <Ranking
                head={["목적", "상담 건수"]}
                unit="건"
                rows={data.purposes.slice(0, 8).map((p) => ({ label: p.purpose, value: p.count }))}
              />
            </section>
          </div>
        </>
      )}
    </div>
  );
}
