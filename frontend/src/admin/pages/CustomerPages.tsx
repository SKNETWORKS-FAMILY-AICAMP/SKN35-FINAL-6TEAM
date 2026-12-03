import { useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { BarList, Segmented, UnavailableNote } from "../components/Kit";
import type { CustomerDetail, CustomerRow } from "../contracts";
import type { AdminDomainConfig } from "../domain/adminDomains";
import { formatCount, formatDateTime, formatWon } from "../format";
import type { AdminPage } from "./adminMenu";
import { CUSTOMER_STATUS, ISSUE_KIND } from "./statusText";

type Feedback = components["schemas"]["FeedbackSummaryOut"];
type Navigate = (page: AdminPage, id?: string | null) => void;

const OUTCOME: Record<string, string> = {
  confirmed: "견적 확정",
  handoff: "사람 인계",
  open: "진행 중",
  ended: "끝남",
};

/* ── 고객 ──────────────────────────────────────────────────────────── */

export function CustomersPage({
  domain,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const list = useAdminResource<CustomerRow[]>(domain, "/customers", { onAccessLost });
  const [status, setStatus] = useState("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>고객</h2>
        <p>
          고객별 상담 이력과 요청, 확정 견적, 인계와 차단 기록입니다. 연락처 같은 개인정보는 보이지
          않습니다.
        </p>
      </header>
      <ResourceView
        state={list.state}
        onRetry={list.reload}
        unavailable={
          <UnavailableNote
            what="지금 상담은 로그인 없는 손님 상담이라 고객 단위로 묶을 수 없습니다. 고객 계정이 생기면 연결됩니다."
            hash={`#admin-${domain}/customers`}
          />
        }
      >
        {(rows) => {
          const shown = rows.filter(
            (row) =>
              (status === "all" || row.status === status) && row.label.includes(query.trim()),
          );
          const currentId = selected ?? shown[0]?.customer_id ?? null;
          return (
            <div className="adm-desk2">
              <Panel title="고객" className="adm-list-panel" meta={`${shown.length}명`}>
                <div className="adm-filters">
                  <Segmented
                    label="고객 상태"
                    value={status}
                    onChange={setStatus}
                    options={[
                      { value: "all", label: "전체", count: rows.length },
                      {
                        value: "review",
                        label: "검토 대기",
                        count: rows.filter((row) => row.status === "review").length,
                      },
                      {
                        value: "blocked",
                        label: "차단",
                        count: rows.filter((row) => row.status === "blocked").length,
                      },
                    ]}
                  />
                  <label className="adm-search">
                    <span className="adm-sr">고객 찾기</span>
                    <input
                      value={query}
                      placeholder="고객 이름"
                      onChange={(event) => setQuery(event.target.value)}
                    />
                  </label>
                </div>
                <ul className="adm-rows" aria-label="고객 목록">
                  {shown.map((row) => (
                    <li key={row.customer_id}>
                      <button
                        type="button"
                        aria-current={row.customer_id === currentId ? "true" : undefined}
                        onClick={() => setSelected(row.customer_id)}
                      >
                        <span className="adm-row-top">
                          <StatusText tone={CUSTOMER_STATUS[row.status].tone}>
                            {CUSTOMER_STATUS[row.status].text}
                          </StatusText>
                          <span className="adm-row-time">{formatDateTime(row.last_at)}</span>
                        </span>
                        <span className="adm-row-main">{row.label}</span>
                        <span className="adm-row-sub">
                          상담 {row.consultations} · 확정 {row.confirmed_quotes} ·{" "}
                          {formatWon(row.confirmed_amount)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </Panel>
              {currentId ? (
                <CustomerView
                  key={currentId}
                  domain={domain}
                  customerId={currentId}
                  onAccessLost={onAccessLost}
                  onNavigate={onNavigate}
                />
              ) : (
                <section className="adm-panel adm-detail-empty" aria-label="고객 내용">
                  <p className="adm-state">조건에 맞는 고객이 없습니다.</p>
                </section>
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

function CustomerView({
  domain,
  customerId,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  customerId: string;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const detail = useAdminResource<CustomerDetail>(domain, `/customers/${customerId}`, {
    onAccessLost,
  });
  return (
    <section className="adm-panel adm-detail" aria-label="고객 내용">
      <ResourceView
        state={detail.state}
        onRetry={detail.reload}
        unavailable={<p className="adm-state">고객을 찾을 수 없습니다.</p>}
      >
        {(data) => (
          <>
            <header className="adm-panel-head">
              <h3>{data.label}</h3>
              <StatusText tone={CUSTOMER_STATUS[data.status].tone}>
                {CUSTOMER_STATUS[data.status].text}
              </StatusText>
            </header>
            <div className="adm-panel-body adm-detail-body">
              <dl className="adm-mini adm-mini-row">
                <div>
                  <dt>가입</dt>
                  <dd>{formatDateTime(data.joined_at)}</dd>
                </div>
                <div>
                  <dt>상담</dt>
                  <dd className="adm-num">{data.consultations}회</dd>
                </div>
                <div>
                  <dt>확정 견적</dt>
                  <dd className="adm-num">
                    {data.confirmed_quotes}건 · {formatWon(data.confirmed_amount)}
                  </dd>
                </div>
                <div>
                  <dt>사람 인계</dt>
                  <dd className="adm-num">{data.handoffs}회</dd>
                </div>
              </dl>
              <h4>선호와 조건</h4>
              <ul className="adm-reasons">
                {data.preferences.map((pref) => (
                  <li key={pref.label}>
                    <strong>{pref.label}</strong> {pref.value}{" "}
                    <span className="adm-tag">
                      {pref.source === "customer" ? "고객이 말함" : "AI 가 추정"}
                    </span>
                  </li>
                ))}
              </ul>
              <h4>상담 이력</h4>
              <ul className="adm-rows adm-rows-plain">
                {data.consult_history.map((item) => (
                  <li key={item.session_id}>
                    <button
                      type="button"
                      onClick={() => onNavigate("consultations", item.session_id)}
                    >
                      <span className="adm-row-top">
                        <span>{OUTCOME[item.outcome]}</span>
                        <span className="adm-row-time">{formatDateTime(item.at)}</span>
                      </span>
                      <span className="adm-row-main">{item.request}</span>
                      <span className="adm-row-sub">{item.purpose}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <h4>차단 기록</h4>
              {data.block_history.length === 0 ? (
                <p className="adm-state">차단 기록이 없습니다.</p>
              ) : (
                <ul className="adm-reasons">
                  {data.block_history.map((entry) => (
                    <li key={entry.at}>
                      <strong>{entry.action === "block" ? "차단" : "해제"}</strong> {entry.reason} ·{" "}
                      {entry.who} · {formatDateTime(entry.at)}
                    </li>
                  ))}
                </ul>
              )}
              <p className="adm-small">
                차단과 해제는 승인함에서 사유를 남기고 처리합니다.{" "}
                <button type="button" className="adm-link" onClick={() => onNavigate("approvals")}>
                  승인함으로
                </button>
              </p>
            </div>
          </>
        )}
      </ResourceView>
    </section>
  );
}

/* ── 고객 반응 ─────────────────────────────────────────────────────── */

export function FeedbackPage({
  domain,
  config,
  includeTest,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  includeTest: boolean;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const feedback = useAdminResource<Feedback>(
    domain,
    config.connected.consultations ? `/feedback/summary?include_test=${includeTest}` : null,
    { onAccessLost },
  );
  const label = (value: string | null) =>
    value ? (config.surveyLabels[value] ?? value) : "기록 없음";
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>고객 반응</h2>
        <p>
          저장된 상담에서 고객이 무엇을 원했고 어디서 멈췄는지 셉니다. 상품 구성, 판매 정책, 상담
          품질을 고칠 근거로 씁니다.
        </p>
      </header>
      {!config.connected.consultations ? (
        <Panel title="고객 반응">
          <p className="adm-state adm-state-pending">
            이 업종의 상담은 아직 기록으로 저장하지 않아 셀 수 없습니다. 0건이 아니라 미측정입니다.
          </p>
        </Panel>
      ) : (
        <ResourceView
          state={feedback.state}
          onRetry={feedback.reload}
          unavailable={
            <UnavailableNote
              what="고객 반응을 세는 서버 기능이 없습니다."
              hash={`#admin-${domain}/feedback`}
            />
          }
        >
          {(data) => (
            <>
              <dl className="adm-facts" aria-label="고객 반응 요약">
                <div>
                  <dt>상담</dt>
                  <dd className="adm-num">{formatCount(data.sessions)}건</dd>
                </div>
                <div>
                  <dt>견적 확정</dt>
                  <dd className="adm-num">{formatCount(data.confirmed)}건</dd>
                </div>
                <div>
                  <dt>견적 뒤 미확정</dt>
                  <dd className="adm-num">{formatCount(data.quoted_not_confirmed)}건</dd>
                </div>
                <div>
                  <dt>고객 만족도</dt>
                  <dd>{data.satisfaction === null ? "미수집" : data.satisfaction}</dd>
                </div>
                <div>
                  <dt>기록 시작</dt>
                  <dd>{data.recorded_since ? formatDateTime(data.recorded_since) : "기록 없음"}</dd>
                </div>
              </dl>
              {data.sessions === 0 && (
                <p className="adm-state">
                  아직 저장된 상담이 없습니다.
                  {includeTest ? "" : " 시험 상담은 '시험 기록 보기'를 켜면 함께 셉니다."}
                </p>
              )}
              <div className="adm-two">
                <Panel title={config.terms.purpose} meta={config.terms.purposeFrom}>
                  <BarList
                    label={config.terms.purpose}
                    rows={data.purposes.map((row) => ({
                      key: row.value ?? "-",
                      label: label(row.value),
                      value: row.count,
                      display: `${row.count}건`,
                    }))}
                  />
                </Panel>
                <Panel title="예산대" meta={config.terms.budgetFrom}>
                  <BarList
                    label="예산대"
                    rows={data.budget_bands.map((row) => ({
                      key: row.value ?? "-",
                      label: row.value ?? "기록 없음",
                      value: row.count,
                      display: `${row.count}건`,
                    }))}
                  />
                </Panel>
              </div>
              <div className="adm-two">
                <Panel title="확정하지 않은 상담이 멈춘 단계" meta="마지막 실행 기준">
                  <BarList
                    label="멈춘 단계"
                    rows={data.stopped_at.map((row) => ({
                      key: row.value ?? "-",
                      label: row.value ?? "기록 없음",
                      value: row.count,
                      display: `${row.count}건`,
                    }))}
                  />
                  <p className="adm-small">
                    결제로 이어지지 않은 상담을 불만족이나 구매 포기로 보지 않습니다. 단계만 셉니다.
                  </p>
                </Panel>
                <Panel title="사람에게 넘긴 이유" meta="이슈 종류">
                  <BarList
                    label="인계 이유"
                    rows={data.issue_kinds.map((row) => ({
                      key: row.value ?? "-",
                      label: ISSUE_KIND[row.value ?? ""] ?? row.value ?? "기록 없음",
                      value: row.count,
                      display: `${row.count}건`,
                    }))}
                  />
                  <button type="button" className="adm-link" onClick={() => onNavigate("handoffs")}>
                    인계·이슈 보기
                  </button>
                </Panel>
              </div>
              <Panel title="아직 모으지 않는 것">
                <ul className="adm-reasons">
                  {data.uncollected.map((item) => (
                    <li key={item}>{item}: 미수집</li>
                  ))}
                </ul>
                <p className="adm-small">
                  만족도와 거절 이유는 고객 화면에서 직접 받아야 합니다. 받기 시작하면 여기에 고객이
                  직접 남긴 값과 AI 가 추정한 값을 나눠 보입니다.
                </p>
              </Panel>
            </>
          )}
        </ResourceView>
      )}
    </div>
  );
}
