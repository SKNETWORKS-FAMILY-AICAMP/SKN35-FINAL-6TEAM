import { useEffect, useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain, AdminSession } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { ActorMark, Panel, ResourceView, StatusText } from "../components/AdminParts";
import { callsAi, type AdminDomainConfig } from "../domain/adminDomains";
import { formatClock, formatCount, formatDateTime, shortId } from "../format";
import type { AdminPage } from "./adminMenu";
import { APPROVAL_KIND, ISSUE_STATUS } from "./statusText";
import type { ApprovalItem } from "../contracts";
import { countOf, provenanceText, type CatalogHealth } from "./catalogText";

type Summary = components["schemas"]["ConsultationSummaryOut"];
type ServerHealth = { status: "ok" | "degraded"; database: string } | "unreachable" | null;

/** 로그인 없이 열리는 서버 상태 확인. 관리자 세션과 무관하다. */
function useServerHealth() {
  const [health, setHealth] = useState<{ value: ServerHealth; at: number }>({
    value: null,
    at: 0,
  });
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/health", { cache: "no-store", signal: controller.signal })
      .then((response) => (response.ok ? response.json() : "unreachable"))
      .then((value) => setHealth({ value, at: Date.now() }))
      .catch(() => {
        if (!controller.signal.aborted) setHealth({ value: "unreachable", at: Date.now() });
      });
    return () => controller.abort();
  }, []);
  return health;
}

export function TodayPage({
  domain,
  config,
  session,
  includeTest,
  onAccessLost,
  onOpen,
  onOpenConsultation,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  session: AdminSession;
  includeTest: boolean;
  onAccessLost: (status: number) => void;
  onOpen: (page: AdminPage) => void;
  onOpenConsultation: (sessionId: string) => void;
}) {
  const server = useServerHealth();
  const catalog = useAdminResource<CatalogHealth>(
    domain,
    config.connected.catalogHealth ? "/catalog/health" : null,
    { onAccessLost },
  );
  const summary = useAdminResource<Summary>(
    domain,
    config.connected.consultations ? `/consultations/summary?include_test=${includeTest}` : null,
    { onAccessLost, pollMs: 15_000 },
  );
  const today = new Date().toLocaleDateString("ko-KR", {
    month: "long",
    day: "numeric",
    weekday: "short",
  });
  const itemCount =
    "catalog_item_count" in session && typeof session.catalog_item_count === "number"
      ? session.catalog_item_count
      : null;
  const approvals = useAdminResource<{ items: ApprovalItem[] }>(domain, "/approvals", {
    onAccessLost,
    pollMs: 30_000,
  });
  const pendingApprovals =
    approvals.state.status === "ready"
      ? approvals.state.data.items.filter((item) => item.status === "pending")
      : [];
  const data = summary.state.status === "ready" ? summary.state.data : null;
  const queueCount =
    (data ? data.open_issues_total + systemFailures(data) : 0) + pendingApprovals.length;
  // 요약을 아직 못 읽었으면 승인 대기만으로 전체 건수를 말하지 않는다
  const queueKnown = data !== null || !config.connected.consultations;
  const recording = data?.recorder.enabled ?? false;

  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>오늘 처리할 일</h2>
        <p>
          {today} · {config.label}
          {includeTest ? " · 시험 상담 포함" : ""}
        </p>
      </header>
      {data?.recorder.enabled && data.recorder.traffic === "test" && !includeTest && (
        <div className="adm-callout" role="note">
          <StatusText tone="attn">이 서버는 상담을 시험 기록으로 저장하고 있습니다</StatusText>
          <p>
            기본 화면의 숫자에는 시험 기록이 들어가지 않습니다. 실제 운영이라면 서버 설정을 실제
            기록으로 바꿔야 합니다. 위의 '시험 기록 보기'를 켜면 시험 상담도 함께 봅니다.
          </p>
        </div>
      )}
      <div className="adm-desk">
        <div className="adm-desk-main">
          <Panel
            title="지금 사람이 처리할 일"
            className="adm-queue"
            meta={queueKnown && (data || pendingApprovals.length) ? `${queueCount}건` : undefined}
          >
            {pendingApprovals.length > 0 && (
              <ApprovalRows items={pendingApprovals} onOpen={() => onOpen("approvals")} />
            )}
            {!config.connected.consultations ? (
              <p className="adm-state adm-state-pending">
                이 업종의 상담은 아직 기록으로 저장하지 않아 사람에게 넘어온 일을 여기서 볼 수
                없습니다.
              </p>
            ) : (
              <ResourceView
                state={summary.state}
                onRetry={summary.reload}
                unavailable={<p>상담 기록을 읽는 기능이 이 서버에 없습니다.</p>}
              >
                {(summaryData) => (
                  <WorkQueue
                    data={summaryData}
                    includeTest={includeTest}
                    onOpen={onOpen}
                    onOpenConsultation={onOpenConsultation}
                  />
                )}
              </ResourceView>
            )}
          </Panel>
          <Panel
            title={callsAi(config) ? "AI 가 한 일" : "자동으로 처리한 일"}
            meta={data ? `오늘 0시부터 · ${formatClock(Date.now())} 기준` : undefined}
          >
            {!config.connected.consultations ? (
              <p className="adm-state adm-state-pending">
                이 업종의 상담은 아직 실행 기록을 저장하지 않습니다. 0건이 아니라 미측정입니다.
              </p>
            ) : (
              <ResourceView state={summary.state} onRetry={summary.reload} unavailable={null}>
                {(summaryData) => <AiWork data={summaryData} config={config} onOpen={onOpen} />}
              </ResourceView>
            )}
          </Panel>
        </div>
        <aside className="adm-desk-side" aria-label="서비스와 데이터 상태">
          <Panel title="서비스 상태">
            <ul className="adm-checks">
              <li>
                <span>상품 DB</span>
                {server.value === null ? (
                  <StatusText tone="run">확인 중</StatusText>
                ) : server.value === "unreachable" ? (
                  <StatusText tone="fail">서버 응답 없음</StatusText>
                ) : server.value.database === "ok" ? (
                  <StatusText tone="ok">연결됨</StatusText>
                ) : (
                  <StatusText tone="fail">연결 안 됨</StatusText>
                )}
                {server.at > 0 && <small>{formatClock(server.at)}</small>}
              </li>
              <li>
                <span>업무팀 이벤트 기록</span>
                {!config.connected.consultations ? (
                  <StatusText tone="idle">아직 저장하지 않음</StatusText>
                ) : !data ? (
                  <StatusText tone="run">확인 중</StatusText>
                ) : recording ? (
                  <StatusText
                    tone={data.recorder.dropped || data.recorder.dead_letters ? "attn" : "ok"}
                  >
                    {data.recorder.traffic === "test" ? "켜짐 · 시험 기록" : "켜짐"}
                  </StatusText>
                ) : (
                  <StatusText tone="idle">꺼짐</StatusText>
                )}
                {data &&
                  recording &&
                  (data.recorder.dropped > 0 || data.recorder.dead_letters > 0) && (
                    <small>
                      빠진 기록 {formatCount(data.recorder.dropped + data.recorder.dead_letters)}건
                    </small>
                  )}
              </li>
              <li>
                <span>승인 처리</span>
                {approvals.state.status === "ready" ? (
                  <StatusText tone={pendingApprovals.length ? "attn" : "ok"}>
                    {pendingApprovals.length
                      ? `대기 ${formatCount(pendingApprovals.length)}건`
                      : "연결됨"}
                  </StatusText>
                ) : approvals.state.status === "loading" ? (
                  <StatusText tone="run">확인 중</StatusText>
                ) : approvals.state.status === "unavailable" ? (
                  <StatusText tone="idle">연결 전</StatusText>
                ) : (
                  <StatusText tone="fail">읽지 못함</StatusText>
                )}
              </li>
            </ul>
          </Panel>
          <Panel
            title="상품 데이터"
            meta={
              <button type="button" className="adm-link" onClick={() => onOpen("catalog")}>
                자세히
              </button>
            }
          >
            {config.connected.catalogHealth ? (
              <ResourceView state={catalog.state} onRetry={catalog.reload} unavailable={null}>
                {(health) => (
                  <dl className="adm-mini">
                    <div>
                      <dt>{config.itemNoun}</dt>
                      <dd className="adm-num">{formatCount(health.total)}개</dd>
                    </div>
                    <div>
                      <dt>가격</dt>
                      <dd>
                        {(health.price_status.length ? health.price_status : health.price_basis)
                          .map((item) => `${provenanceText(item.value)} ${formatCount(item.count)}`)
                          .join(", ") || "기록 없음"}
                      </dd>
                    </div>
                    <div>
                      <dt>검증</dt>
                      <dd>
                        {countOf(health.data_status, "unverified") > 0
                          ? `미검증 ${formatCount(countOf(health.data_status, "unverified"))}`
                          : "미검증 없음"}
                      </dd>
                    </div>
                    <div>
                      <dt>환율 기준일</dt>
                      <dd>{health.fx_date_max ?? "기록 없음"}</dd>
                    </div>
                  </dl>
                )}
              </ResourceView>
            ) : (
              <dl className="adm-mini">
                <div>
                  <dt>등록 {config.itemNoun}</dt>
                  <dd className="adm-num">
                    {itemCount === null ? "미측정" : `${formatCount(itemCount)}개`}
                  </dd>
                </div>
              </dl>
            )}
          </Panel>
        </aside>
      </div>
    </div>
  );
}

function systemFailures(data: Summary) {
  return data.failed_runs.filter((run) => run.system).length;
}

function ApprovalRows({ items, onOpen }: { items: ApprovalItem[]; onOpen: () => void }) {
  return (
    <ul className="adm-rows" aria-label="승인 대기">
      {items.map((item) => (
        <li key={`approval-${item.approval_id}`}>
          <button type="button" onClick={onOpen}>
            <span className="adm-row-top">
              <StatusText tone="attn">
                승인 대기 · {APPROVAL_KIND[item.kind] ?? item.kind}
              </StatusText>
              <span className="adm-row-time">{formatDateTime(item.created_at)}</span>
            </span>
            <span className="adm-row-main">{item.title}</span>
            <span className="adm-row-sub">
              <ActorMark actor={item.requested_by.actor} /> {item.requested_by.label} 요청 ·{" "}
              {item.reason}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function WorkQueue({
  data,
  includeTest,
  onOpen,
  onOpenConsultation,
}: {
  data: Summary;
  includeTest: boolean;
  onOpen: (page: AdminPage) => void;
  onOpenConsultation: (sessionId: string) => void;
}) {
  const failures = data.failed_runs.filter((run) => run.system);
  if (!data.recorder.enabled && data.sessions_total === 0)
    return (
      <div className="adm-state adm-state-pending">
        <p>
          업무팀 이벤트 기록이 꺼져 있습니다. 로그인 고객의 대화와 구매 동의는 별도로 저장됩니다.
          시험 상담은 ‘시험 기록 보기’에서 확인하세요.
        </p>
        <p>
          발주 확정이나 고객 차단처럼 사람이 정해야 하는 일은 승인 기능이 연결되면 승인함에
          모입니다.
        </p>
      </div>
    );
  if (data.open_issues.length === 0 && failures.length === 0)
    return (
      <div className="adm-state adm-state-pending">
        <p>
          지금 사람이 이어받을 상담이 없습니다.
          {includeTest ? "" : " 시험 상담은 '시험 기록 보기'를 켜면 함께 셉니다."}
        </p>
        <div className="adm-actions">
          <button type="button" className="adm-button" onClick={() => onOpen("consultations")}>
            상담 기록 보기
          </button>
        </div>
      </div>
    );
  const hidden = data.open_issues_total - data.open_issues.length;
  return (
    <>
      <ul className="adm-rows" aria-label="처리할 일">
        {data.open_issues.map((issue) => (
          <li key={`issue-${issue.issue_id}`}>
            <button type="button" onClick={() => onOpenConsultation(issue.session_id)}>
              <span className="adm-row-top">
                <StatusText tone="attn">이슈 {ISSUE_STATUS[issue.status]}</StatusText>
                <span className="adm-row-time">{formatDateTime(issue.created_at)}</span>
              </span>
              <span className="adm-row-main">{issue.reason}</span>
              <span className="adm-row-sub">
                <ActorMark actor="human" /> 담당자가 이어받아야 함 · 상담{" "}
                {shortId(issue.session_id)}
              </span>
            </button>
          </li>
        ))}
        {failures.map((run) => (
          <li key={`run-${run.run_id}`}>
            <button type="button" onClick={() => onOpenConsultation(run.session_id)}>
              <span className="adm-row-top">
                <StatusText tone="fail">서버 오류로 멈춤</StatusText>
                <span className="adm-row-time">{formatDateTime(run.at)}</span>
              </span>
              <span className="adm-row-main">{run.message}</span>
              <span className="adm-row-sub">상담 {shortId(run.session_id)}</span>
            </button>
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <p className="adm-small">
          최근 이슈 {formatCount(data.open_issues.length)}건만 보입니다. 나머지{" "}
          {formatCount(hidden)}건은{" "}
          <button type="button" className="adm-link" onClick={() => onOpen("handoffs")}>
            인계·이슈
          </button>
          에서 봅니다.
        </p>
      )}
    </>
  );
}

function AiWork({
  data,
  config,
  onOpen,
}: {
  data: Summary;
  config: AdminDomainConfig;
  onOpen: (page: AdminPage) => void;
}) {
  const runs = Object.values(data.runs_today).reduce((sum, value) => sum + value, 0);
  const teams = Object.entries(config.teams);
  const handedOver = data.open_issues_total;
  if (!data.recorder.enabled && data.sessions_total === 0)
    return (
      <p className="adm-state adm-state-pending">
        업무팀 이벤트 기록이 꺼져 있어 처리한 작업 수를 확인할 수 없습니다. 0건이 아니라
        미측정입니다.
      </p>
    );
  return (
    <>
      {!data.recorder.enabled && (
        <p className="adm-stale" role="status">
          로그인 고객의 상담과 구매 동의는 집계됩니다. 업무팀 이벤트 기록이 꺼져 있어 실행 단계의
          집계에는 일부 작업이 빠질 수 있습니다.
        </p>
      )}
      <ol className="adm-flow" aria-label="오늘 상담이 지나간 단계">
        <li className="adm-flow-step adm-flow-edge">
          <span className="adm-flow-name">고객 상담</span>
          <strong className="adm-num">{formatCount(data.sessions_today)}건</strong>
          <small>오늘 시작</small>
        </li>
        {teams.map(([code, team], index) => (
          <li key={code} className="adm-flow-step">
            <span className="adm-flow-name">{team.label}</span>
            <ActorMark actor={team.actor} />
            {index === teams.length - 1 && (
              <small className="adm-num">초안 {formatCount(data.quotes_today.drafted)}건</small>
            )}
          </li>
        ))}
        <li className="adm-flow-step adm-flow-edge">
          <span className="adm-flow-name">고객 확정</span>
          <strong className="adm-num">{formatCount(data.quotes_today.confirmed)}건</strong>
          <small>결제 아님</small>
        </li>
      </ol>
      <ul className="adm-flow-exits" aria-label="흐름에서 빠진 일">
        <li>
          <StatusText tone={handedOver > 0 ? "attn" : "idle"}>
            처리 중인 이슈 {formatCount(handedOver)}건
          </StatusText>
          <span>오늘 이전에 열린 것도 포함합니다.</span>
        </li>
        <li>
          <StatusText tone={data.failed_runs_today > 0 ? "fail" : "idle"}>
            멈춘 실행 {formatCount(data.failed_runs_today)}건
          </StatusText>
          <span>서버 오류 {formatCount(data.system_failures_today)}건</span>
        </li>
        <li>
          <span>오늘 처리한 실행 {formatCount(runs)}건</span>
          <button type="button" className="adm-link" onClick={() => onOpen("runs")}>
            실행 기록
          </button>
        </li>
      </ul>
      {teams.length > 0 && (
        <details className="adm-flow-teams">
          <summary>업무팀이 하는 일</summary>
          <ul className="adm-teams" aria-label="업무팀과 처리 방식">
            {teams.map(([code, team]) => (
              <li key={code}>
                <strong>{team.label}</strong>
                <ActorMark actor={team.actor} />
                <span>{team.does}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
