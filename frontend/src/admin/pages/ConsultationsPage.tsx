import { useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { MessageThread, RunTimeline } from "../components/Conversation";
import {
  categoryLabel,
  surveyText,
  teamInfo,
  type AdminDomainConfig,
} from "../domain/adminDomains";
import { formatCount, formatDateTime, formatWon, shortId } from "../format";
import { ACTIVITY, ISSUE_STATUS, VERDICT } from "./statusText";

type Summary = components["schemas"]["ConsultationSummaryOut"];
type Page = components["schemas"]["ConsultationPage"];
type Detail = components["schemas"]["ConsultationDetailOut"];
type Quote = components["schemas"]["QuoteSnapshot"];

export function ConsultationsPage({
  domain,
  config,
  includeTest,
  selectedId,
  onSelect,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  includeTest: boolean;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onAccessLost: (status: number) => void;
}) {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const before = cursors.at(-1);
  const query = new URLSearchParams({ include_test: String(includeTest), limit: "25" });
  if (before) query.set("before", before);
  const list = useAdminResource<Page>(domain, `/consultations?${query}`, {
    onAccessLost,
    pollMs: before ? 0 : 15_000,
  });
  const summary = useAdminResource<Summary>(
    domain,
    `/consultations/summary?include_test=${includeTest}`,
    { onAccessLost, pollMs: 30_000 },
  );
  const recorderOff = summary.state.status === "ready" && !summary.state.data.recorder.enabled;

  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>상담 기록</h2>
        <p>
          고객이 한 말, {config.terms.answeredBy}, 각 업무팀이 처리한 단계와 견적을 상담 하나씩
          봅니다.
          {includeTest ? " 시험 상담을 포함해 보고 있습니다." : ""}
        </p>
      </header>
      {recorderOff && (
        <div className="adm-callout" role="note">
          <StatusText tone="attn">업무팀 이벤트 기록이 꺼져 있습니다</StatusText>
          <p>
            로그인 고객의 대화와 구매 동의는 저장됩니다. 시험 상담은 ‘시험 기록 보기’를 켜서
            확인하세요.
          </p>
        </div>
      )}
      <div className="adm-desk3">
        <Panel
          title="상담 목록"
          className="adm-list-panel"
          meta={
            list.state.status === "ready"
              ? `${formatCount(list.state.data.items.length)}건 표시`
              : undefined
          }
        >
          <ResourceView
            state={list.state}
            onRetry={list.reload}
            unavailable={<p>상담 기록을 읽는 기능이 이 서버에 없습니다.</p>}
          >
            {(page) =>
              page.items.length === 0 ? (
                <p className="adm-state">
                  {includeTest
                    ? "저장된 상담이 없습니다."
                    : "저장된 실제 상담이 없습니다. 시험 상담은 위의 '시험 기록 보기'를 켜면 보입니다."}
                </p>
              ) : (
                <>
                  <ul className="adm-rows" aria-label="상담 목록">
                    {page.items.map((row) => (
                      <li key={row.session_id}>
                        <button
                          type="button"
                          aria-current={row.session_id === selectedId ? "true" : undefined}
                          onClick={() => onSelect(row.session_id)}
                        >
                          <span className="adm-row-top">
                            <StatusText tone={ACTIVITY[row.activity].tone}>
                              {ACTIVITY[row.activity].text}
                            </StatusText>
                            <span className="adm-row-time">{formatDateTime(row.created_at)}</span>
                          </span>
                          <span className="adm-row-main">{surveyText(config, row.survey)}</span>
                          <span className="adm-row-sub">
                            메시지 {row.messages} ·{" "}
                            {row.last_quote
                              ? `견적 ${formatWon(row.last_quote.total_amount)}`
                              : "견적 전"}
                            {row.open_issues > 0 ? ` · 이슈 ${row.open_issues}` : ""}
                            {row.traffic === "test" ? " · 시험" : ""}
                            {row.missing_events > 0 ? ` · 누락 ${row.missing_events}` : ""}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {(cursors.length > 1 || page.next_before) && (
                    <nav className="adm-pager" aria-label="상담 목록 페이지">
                      <button
                        type="button"
                        className="adm-button"
                        disabled={cursors.length === 1}
                        onClick={() => setCursors(cursors.slice(0, -1))}
                      >
                        최근 쪽
                      </button>
                      <button
                        type="button"
                        className="adm-button"
                        disabled={!page.next_before}
                        onClick={() =>
                          page.next_before && setCursors([...cursors, page.next_before])
                        }
                      >
                        이전 상담
                      </button>
                    </nav>
                  )}
                </>
              )
            }
          </ResourceView>
        </Panel>
        {selectedId ? (
          <ConsultationDetail
            key={selectedId}
            domain={domain}
            config={config}
            sessionId={selectedId}
            onAccessLost={onAccessLost}
            onClose={() => onSelect(null)}
          />
        ) : (
          <section className="adm-panel adm-detail-empty" aria-label="상담 내용">
            <p className="adm-state">
              왼쪽 목록에서 상담을 고르면 대화와 처리 단계가 여기에 보입니다.
            </p>
          </section>
        )}
      </div>
    </div>
  );
}

function ConsultationDetail({
  domain,
  config,
  sessionId,
  onAccessLost,
  onClose,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  sessionId: string;
  onAccessLost: (status: number) => void;
  onClose: () => void;
}) {
  const detail = useAdminResource<Detail>(domain, `/consultations/${sessionId}`, {
    onAccessLost,
    pollMs: 10_000,
  });
  const team = (code: string | null) => teamInfo(config, code);
  return (
    <>
      <section className="adm-panel adm-detail" aria-label="상담 내용">
        <header className="adm-panel-head">
          <h3>상담 {shortId(sessionId)}</h3>
          <button type="button" className="adm-link" onClick={onClose}>
            닫기
          </button>
        </header>
        <div className="adm-panel-body">
          <ResourceView
            state={detail.state}
            onRetry={detail.reload}
            unavailable={
              <p>기록된 상담을 찾을 수 없습니다. 저장되기 전이거나 다른 기업의 상담입니다.</p>
            }
          >
            {(data) => (
              <div className="adm-detail-body">
                <p className="adm-detail-line">
                  <StatusText tone={ACTIVITY[data.activity].tone}>
                    {ACTIVITY[data.activity].text}
                  </StatusText>
                  <span>
                    시작 {formatDateTime(data.created_at)} · 마지막 활동{" "}
                    {formatDateTime(data.last_activity_at)}
                  </span>
                  {data.traffic === "test" && <span className="adm-tag">시험 상담</span>}
                </p>
                {(data.missing_events > 0 || data.recorder_gap) && (
                  <p className="adm-stale" role="status">
                    이 상담은 기록 일부가 빠졌습니다. 아래 단계가 전부가 아닐 수 있습니다.
                  </p>
                )}
                <h4>대화</h4>
                <MessageThread answeredBy={config.terms.answeredBy} messages={data.messages_list} />
                <h4>처리 단계</h4>
                <RunTimeline runs={data.runs} events={data.events} team={team} />
              </div>
            )}
          </ResourceView>
        </div>
      </section>
      <aside className="adm-evidence" aria-label="판단 근거">
        {detail.state.status === "ready" && <Evidence data={detail.state.data} config={config} />}
      </aside>
    </>
  );
}

function Evidence({ data, config }: { data: Detail; config: AdminDomainConfig }) {
  const quote = data.quotes.at(-1);
  const verdicts = data.validations.reduce<Record<string, number>>((acc, row) => {
    acc[row.verdict] = (acc[row.verdict] ?? 0) + 1;
    return acc;
  }, {});
  const notable = data.validations.filter((row) => row.verdict !== "PASS").slice(0, 6);
  const note =
    data.survey_detail && typeof data.survey_detail.problemNote === "string"
      ? data.survey_detail.problemNote
      : "";
  return (
    <>
      <Panel title="고객 요구">
        <p>{surveyText(config, data.survey)}</p>
        {note && (
          <p className="adm-note">
            <span>고객 메모</span>
            {note}
          </p>
        )}
      </Panel>
      <Panel
        title="견적"
        meta={
          quote
            ? `v${quote.version} · ${quote.status === "CONFIRMED" ? "확정" : "초안"}`
            : undefined
        }
      >
        {quote ? (
          <QuoteView quote={quote} config={config} />
        ) : (
          <p className="adm-state">아직 견적이 없습니다.</p>
        )}
      </Panel>
      <Panel
        title="검증"
        meta={data.validations.length ? `${data.validations.length}건` : undefined}
      >
        {data.validations.length === 0 ? (
          <p className="adm-state">저장된 검증 결과가 없습니다.</p>
        ) : (
          <>
            <p className="adm-verdicts">
              {(["PASS", "CONDITIONAL", "UNKNOWN", "FAIL"] as const)
                .filter((verdict) => verdicts[verdict])
                .map((verdict) => (
                  <StatusText
                    key={verdict}
                    tone={verdict === "PASS" ? "ok" : verdict === "FAIL" ? "fail" : "attn"}
                  >
                    {VERDICT[verdict]} {verdicts[verdict]}
                  </StatusText>
                ))}
            </p>
            {notable.length > 0 && (
              <ul className="adm-reasons">
                {notable.map((row, index) => (
                  <li key={`${row.run_id}-${row.check_type}-${index}`}>
                    <strong>{VERDICT[row.verdict] ?? row.verdict}</strong> {row.reason}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Panel>
      <Panel title="이슈" meta={data.issues.length ? `${data.issues.length}건` : undefined}>
        {data.issues.length === 0 ? (
          <p className="adm-state">이 상담에서 생긴 이슈가 없습니다.</p>
        ) : (
          <ul className="adm-reasons">
            {data.issues.map((issue) => (
              <li key={issue.issue_id}>
                <strong>{ISSUE_STATUS[issue.status]}</strong> {issue.reason}
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}

function QuoteView({ quote, config }: { quote: Quote; config: AdminDomainConfig }) {
  const changed = quote.items.filter(
    (item) => item.current_price !== null && item.current_price !== item.unit_price,
  );
  return (
    <>
      <p>
        견적 번호 {quote.quote_id} · 기록 시각 {formatDateTime(quote.recorded_at)}
      </p>
      <table className="adm-table adm-table-compact" aria-label="견적 항목">
        <thead>
          <tr>
            <th scope="col">분류</th>
            <th scope="col" className="adm-num">
              견적가
            </th>
            <th scope="col" className="adm-num">
              지금
            </th>
          </tr>
        </thead>
        <tbody>
          {quote.items.map((item) => (
            <tr key={item.part_id}>
              <th scope="row" title={item.part_name_snapshot ?? ""}>
                {categoryLabel(config, item.category ?? "")} · {item.part_name_snapshot}
                {item.quantity && item.quantity > 1 ? ` ×${item.quantity}` : ""}
              </th>
              <td className="adm-num">{formatWon(item.unit_price)}</td>
              <td className="adm-num">
                {item.current_price === null
                  ? "없음"
                  : item.current_price === item.unit_price
                    ? "같음"
                    : formatWon(item.current_price)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="adm-total">
        합계 <strong className="adm-num">{formatWon(quote.total_amount)}</strong>
      </p>
      <p className="adm-small">
        {changed.length
          ? `견적 뒤 가격이 바뀐 항목 ${changed.length}개. 승인된 견적은 견적 때 가격을 따릅니다.`
          : "견적 뒤 가격 변동 없음."}{" "}
        {quote.fees_applied
          ? ""
          : `배송비·${config.terms.assemblyFee}·할인은 적용되지 않은 금액입니다.`}
      </p>
    </>
  );
}
