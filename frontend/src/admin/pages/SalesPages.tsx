import { useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { BarList, Columns, History, Segmented, UnavailableNote } from "../components/Kit";
import type { PurchaseOrder, SalesSummary } from "../contracts";
import { callsAi, categoryLabel, type AdminDomainConfig } from "../domain/adminDomains";
import { formatCount, formatDateTime, formatWon, shortId } from "../format";
import type { AdminPage } from "./adminMenu";
import { PO_STATUS, VERDICT } from "./statusText";

type QuoteRow = components["schemas"]["QuoteRow"];
type Navigate = (page: AdminPage, id?: string | null) => void;

const rate = (value: number | null) => (value === null ? "미측정" : `${(value * 100).toFixed(1)}%`);

/* ── 견적 ──────────────────────────────────────────────────────────── */

export function QuotesPage({
  domain,
  config,
  includeTest,
  onAccessLost,
  onOpenConsultation,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  includeTest: boolean;
  onAccessLost: (status: number) => void;
  onOpenConsultation: (sessionId: string) => void;
}) {
  const [status, setStatus] = useState<"all" | "DRAFT" | "CONFIRMED">("all");
  const quotes = useAdminResource<QuoteRow[]>(domain, `/quotes?include_test=${includeTest}`, {
    onAccessLost,
    pollMs: 30_000,
  });
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>견적</h2>
        <p>
          상담에서 만든 견적입니다. 결제 기능이 없어 고객이 확정한 견적까지만 다룹니다. 금액에는
          배송비·{config.terms.assemblyFee}·할인이 들어가 있지 않습니다.
        </p>
      </header>
      <ResourceView
        state={quotes.state}
        onRetry={quotes.reload}
        unavailable={
          <UnavailableNote
            what="견적 목록을 읽는 서버 기능이 없습니다."
            hash={`#admin-${domain}/quotes`}
          />
        }
      >
        {(rows) => {
          const shown = rows.filter((row) => status === "all" || row.status === status);
          const confirmed = rows.filter((row) => row.status === "CONFIRMED");
          return (
            <>
              <dl className="adm-facts" aria-label="견적 요약">
                <div>
                  <dt>견적</dt>
                  <dd className="adm-num">{formatCount(rows.length)}건</dd>
                </div>
                <div>
                  <dt>확정</dt>
                  <dd className="adm-num">{formatCount(confirmed.length)}건</dd>
                </div>
                <div>
                  <dt>확정 금액</dt>
                  <dd className="adm-num">
                    {formatWon(confirmed.reduce((sum, row) => sum + row.total_amount, 0))}
                  </dd>
                </div>
                <div>
                  <dt>결제</dt>
                  <dd>기능 없음</dd>
                </div>
              </dl>
              <Panel
                title="견적 목록"
                meta={
                  <Segmented
                    label="견적 상태"
                    value={status}
                    onChange={setStatus}
                    options={[
                      { value: "all", label: "전체", count: rows.length },
                      { value: "DRAFT", label: "초안", count: rows.length - confirmed.length },
                      { value: "CONFIRMED", label: "확정", count: confirmed.length },
                    ]}
                  />
                }
              >
                {shown.length === 0 ? (
                  <p className="adm-state">
                    {rows.length
                      ? "이 상태의 견적이 없습니다."
                      : "저장된 견적이 없습니다. 상담이 견적 단계까지 가면 여기에 쌓입니다."}
                  </p>
                ) : (
                  <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="견적 목록">
                    <table className="adm-table" aria-label="견적 목록">
                      <thead>
                        <tr>
                          <th scope="col">만든 때</th>
                          <th scope="col">상태</th>
                          <th scope="col" className="adm-num">
                            금액
                          </th>
                          <th scope="col" className="adm-num">
                            항목
                          </th>
                          <th scope="col">검증</th>
                          <th scope="col">상담</th>
                        </tr>
                      </thead>
                      <tbody>
                        {shown.map((row) => (
                          <tr key={`${row.quote_id}-${row.recorded_at}`}>
                            <td className="adm-when">{formatDateTime(row.recorded_at)}</td>
                            <th scope="row">
                              <StatusText tone={row.status === "CONFIRMED" ? "ok" : "idle"}>
                                {row.status === "CONFIRMED" ? "확정" : "초안"} v{row.version}
                              </StatusText>
                            </th>
                            <td className="adm-num">{formatWon(row.total_amount)}</td>
                            <td className="adm-num">{row.items}</td>
                            <td>
                              {row.validation_status
                                ? (VERDICT[row.validation_status] ?? row.validation_status)
                                : "–"}
                            </td>
                            <td>
                              <button
                                type="button"
                                className="adm-link"
                                onClick={() => onOpenConsultation(row.session_id)}
                              >
                                {shortId(row.session_id)}
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Panel>
            </>
          );
        }}
      </ResourceView>
    </div>
  );
}

/* ── 판매 통계 ─────────────────────────────────────────────────────── */

export function SalesPage({
  domain,
  config,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const [period, setPeriod] = useState<SalesSummary["period"]>("day");
  const [metric, setMetric] = useState<"amount" | "count">("amount");
  const [asTable, setAsTable] = useState(false);
  const sales = useAdminResource<SalesSummary>(domain, `/sales/summary?period=${period}`, {
    onAccessLost,
  });
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>판매 통계</h2>
        <p>
          결제 기능이 없어 고객이 확정한 견적을 판매로 셉니다. 실제 매출이나 구매 전환율이라고
          부르지 않습니다.
        </p>
      </header>
      <Segmented
        label="기간"
        value={period}
        onChange={setPeriod}
        options={[
          { value: "day", label: "일 (14일)" },
          { value: "week", label: "주 (12주)" },
          { value: "month", label: "월 (6개월)" },
        ]}
      />
      <ResourceView
        state={sales.state}
        onRetry={sales.reload}
        unavailable={
          <UnavailableNote
            what="판매 통계를 계산하는 서버 기능이 아직 연결되지 않았습니다."
            hash={`#admin-${domain}/sales`}
          />
        }
      >
        {(data) => (
          <>
            <dl className="adm-facts" aria-label="판매 지표">
              <div>
                <dt>확정 견적 금액</dt>
                <dd className="adm-num">{formatWon(data.kpis.amount)}</dd>
              </div>
              <div>
                <dt>확정 견적</dt>
                <dd className="adm-num">{formatCount(data.kpis.quotes_confirmed)}건</dd>
              </div>
              <div>
                <dt>상담 → 견적</dt>
                <dd className="adm-num">{rate(data.kpis.consult_to_quote)}</dd>
              </div>
              <div>
                <dt>견적 → 확정</dt>
                <dd className="adm-num">{rate(data.kpis.quote_to_confirm)}</dd>
              </div>
              <div>
                <dt>사람 인계율</dt>
                <dd className="adm-num">{rate(data.kpis.handoff_rate)}</dd>
              </div>
              <div>
                <dt>상담당 AI 비용</dt>
                <dd className="adm-num">
                  {!callsAi(config)
                    ? "AI 를 부르지 않음"
                    : data.kpis.ai_cost_per_consult === null
                      ? "미측정"
                      : formatWon(data.kpis.ai_cost_per_consult)}
                </dd>
              </div>
            </dl>
            <Panel
              title={metric === "amount" ? "확정 견적 금액 추이" : "확정 견적 건수 추이"}
              meta={
                <span className="adm-head-tools">
                  <Segmented
                    label="지표"
                    value={metric}
                    onChange={setMetric}
                    options={[
                      { value: "amount", label: "금액" },
                      { value: "count", label: "건수" },
                    ]}
                  />
                  <button type="button" className="adm-link" onClick={() => setAsTable(!asTable)}>
                    {asTable ? "그래프로 보기" : "표로 보기"}
                  </button>
                </span>
              }
            >
              {asTable ? (
                <table className="adm-table adm-table-compact" aria-label="기간별 값">
                  <thead>
                    <tr>
                      <th scope="col">기간</th>
                      <th scope="col" className="adm-num">
                        건수
                      </th>
                      <th scope="col" className="adm-num">
                        금액
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.series.map((point) => (
                      <tr key={point.label}>
                        <th scope="row">
                          {point.label}
                          {point.partial ? " (집계 중)" : ""}
                        </th>
                        <td className="adm-num">{formatCount(point.count)}</td>
                        <td className="adm-num">{formatWon(point.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <Columns
                  label="기간별 확정 견적"
                  series={data.series.map((point) => ({
                    label: point.label,
                    value: metric === "amount" ? point.amount : point.count,
                    partial: point.partial,
                  }))}
                  format={(value) =>
                    metric === "amount" ? formatWon(value) : `${formatCount(value)}건`
                  }
                />
              )}
            </Panel>
            <div className="adm-two">
              <Panel title="많이 나간 상품" meta="수량 기준 상위">
                <BarList
                  label="많이 나간 상품"
                  rows={data.top_items.map((item) => ({
                    key: item.name,
                    label: `${item.name} · ${categoryLabel(config, item.category)}`,
                    value: item.quantity,
                    display: `${formatCount(item.quantity)}개`,
                  }))}
                />
                <button type="button" className="adm-link" onClick={() => onNavigate("stock")}>
                  재고 보기
                </button>
              </Panel>
              <Panel title="분류별: 상담에서 원한 수와 판매 수량">
                <table className="adm-table adm-table-compact" aria-label="분류별 수요와 판매">
                  <thead>
                    <tr>
                      <th scope="col">분류</th>
                      <th scope="col" className="adm-num">
                        상담에서 원함
                      </th>
                      <th scope="col" className="adm-num">
                        판매
                      </th>
                      <th scope="col" className="adm-num">
                        금액
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.by_category.map((row) => (
                      <tr key={row.category}>
                        <th scope="row">{categoryLabel(config, row.category)}</th>
                        <td className="adm-num">{formatCount(row.requested)}</td>
                        <td className="adm-num">{formatCount(row.quantity)}</td>
                        <td className="adm-num">{formatWon(row.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Panel>
            </div>
            <Panel title="지표 기준">
              <ul className="adm-reasons">
                <li>확정 견적: 고객이 승인한 견적. 결제는 아직 없습니다.</li>
                <li>상담 → 견적: 기간 안 상담 중 견적을 하나 이상 만든 비율.</li>
                <li>견적 → 확정: 기간 안 견적 중 고객이 확정한 비율.</li>
                <li>사람 인계율: 기간 안 상담 중 이슈가 생긴 비율.</li>
                <li>마지막 칸은 기간이 끝나지 않아 집계 중입니다.</li>
              </ul>
            </Panel>
          </>
        )}
      </ResourceView>
    </div>
  );
}

/* ── 발주서 ────────────────────────────────────────────────────────── */

export function OrdersPage({
  domain,
  config,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const orders = useAdminResource<PurchaseOrder[]>(domain, "/purchase-orders", {
    onAccessLost,
    pollMs: 30_000,
  });
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>발주서</h2>
        <p>
          재고가 안전재고보다 적으면 규칙이 발주서 초안을 만들고 승인함으로 보냅니다. 승인, 외부
          발송, 입고는 서로 다른 단계입니다.
        </p>
      </header>
      <ResourceView
        state={orders.state}
        onRetry={orders.reload}
        unavailable={
          <UnavailableNote
            what="발주서를 만드는 서버 기능이 아직 연결되지 않았습니다."
            hash={`#admin-${domain}/orders`}
          />
        }
      >
        {(rows) => {
          const current = rows.find((row) => row.po_id === selected) ?? rows[0];
          return (
            <div className="adm-desk2">
              <Panel title="발주서" className="adm-list-panel" meta={`${rows.length}건`}>
                {rows.length === 0 ? (
                  <p className="adm-state">발주서가 없습니다.</p>
                ) : (
                  <ul className="adm-rows" aria-label="발주서 목록">
                    {rows.map((row) => (
                      <li key={row.po_id}>
                        <button
                          type="button"
                          aria-current={row === current ? "true" : undefined}
                          onClick={() => setSelected(row.po_id)}
                        >
                          <span className="adm-row-top">
                            <StatusText tone={PO_STATUS[row.status].tone}>
                              {PO_STATUS[row.status].text}
                            </StatusText>
                            <span className="adm-row-time">{formatDateTime(row.created_at)}</span>
                          </span>
                          <span className="adm-row-main">
                            {row.item.name} {row.quantity}개
                          </span>
                          <span className="adm-row-sub">
                            {row.number} · v{row.version}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
              {current && (
                <section className="adm-panel adm-detail" aria-label="발주서 내용">
                  <header className="adm-panel-head">
                    <h3>
                      {current.number} · v{current.version}
                    </h3>
                    <StatusText tone={PO_STATUS[current.status].tone}>
                      {PO_STATUS[current.status].text}
                    </StatusText>
                  </header>
                  <div className="adm-panel-body adm-detail-body">
                    <ol className="adm-steps" aria-label="발주 단계">
                      <li className="adm-step-past">초안</li>
                      <li className={current.status === "draft" ? "adm-step-now" : "adm-step-past"}>
                        {current.status === "rejected" ? "반려" : "승인"}
                      </li>
                      <li className={current.sent ? "adm-step-past" : ""}>
                        외부 발송 {current.sent ? "" : "(기능 없음)"}
                      </li>
                      <li className={current.received ? "adm-step-past" : ""}>
                        입고 {current.received ? "" : "(기능 없음)"}
                      </li>
                    </ol>
                    <div
                      className="adm-table-wrap"
                      tabIndex={0}
                      role="region"
                      aria-label="발주 품목"
                    >
                      <table className="adm-table adm-table-compact" aria-label="발주 품목">
                        <thead>
                          <tr>
                            <th scope="col">품목</th>
                            <th scope="col" className="adm-num">
                              수량
                            </th>
                            <th scope="col" className="adm-num">
                              단가
                            </th>
                            <th scope="col" className="adm-num">
                              참고 판매가
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr>
                            <th scope="row">
                              {current.item.name}
                              <small className="adm-muted">
                                {" "}
                                {categoryLabel(config, current.item.category)}
                              </small>
                            </th>
                            <td className="adm-num">{current.quantity}</td>
                            <td className="adm-num">
                              {current.unit_cost === null
                                ? "원가 자료 없음"
                                : formatWon(current.unit_cost)}
                            </td>
                            <td className="adm-num">{formatWon(current.reference_price)}</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                    <p className="adm-small">
                      참고 판매가는 원가가 아닙니다. 원가 자료가 없어 합계를 비웁니다.
                    </p>
                    <h4>수량을 정한 방법</h4>
                    <p>
                      현재고 {current.stock.current}개 · 안전재고 {current.stock.safety}개 · 발주
                      단위 {current.stock.unit}개
                      <br />
                      {current.basis}
                    </p>
                    <p className="adm-links">
                      {current.approval_id && (
                        <button
                          type="button"
                          className="adm-link"
                          onClick={() => onNavigate("approvals")}
                        >
                          승인함에서 {current.status === "draft" ? "결정하기" : "보기"}
                        </button>
                      )}
                      <button
                        type="button"
                        className="adm-link"
                        onClick={() => onNavigate("stock")}
                      >
                        재고 보기
                      </button>
                      {current.quote_id && (
                        <button
                          type="button"
                          className="adm-link"
                          onClick={() => onNavigate("quotes")}
                        >
                          견적 보기
                        </button>
                      )}
                      <button
                        type="button"
                        className="adm-button"
                        disabled
                        title="내려받기 기능은 아직 없습니다."
                      >
                        파일 내려받기
                      </button>
                    </p>
                    <h4>처리 이력</h4>
                    <History lines={current.history} />
                  </div>
                </section>
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}
