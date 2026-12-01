import { useEffect, useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain, AdminSession } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { ActorMark, Panel, ResourceView, StatusText } from "../components/AdminParts";
import type { AdminDomainConfig } from "../domain/adminDomains";
import { formatClock, formatCount, formatDateTime, shortId } from "../format";
import type { AdminPage } from "./adminMenu";
import { ISSUE_STATUS } from "./statusText";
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
  const data = summary.state.status === "ready" ? summary.state.data : null;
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
            meta={data ? `${data.open_issues.length + systemFailures(data)}건` : undefined}
          >
            {!config.connected.consultations ? (
              <p className="adm-state adm-state-pending">
                이 업종은 아직 AI 상담이 연결되지 않아 사람에게 넘어오는 일이 생기지 않습니다.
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
            title="AI 가 한 일"
            meta={data ? `오늘 0시부터 · ${formatClock(Date.now())} 기준` : undefined}
          >
            {!config.connected.consultations ? (
              <p className="adm-state adm-state-pending">
                이 업종에는 아직 AI 상담 실행이 없습니다.
              </p>
            ) : (
              <ResourceView state={summary.state} onRetry={summary.reload} unavailable={null}>
                {(summaryData) => <AiWork data={summaryData} config={config} />}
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
                <span>상담 기록 저장</span>
                {!config.connected.consultations ? (
                  <StatusText tone="idle">상담 연결 전</StatusText>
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
                <StatusText tone="idle">연결 전</StatusText>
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
                        {health.price_status
                          .map((item) => `${provenanceText(item.value)} ${formatCount(item.count)}`)
                          .join(", ")}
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
          상담 기록 저장이 꺼져 있어 처리할 일을 모을 수 없습니다. 지금 상담은 서버 메모리에만
          남습니다.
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
  return (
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
              <ActorMark actor="human" /> 담당자가 이어받아야 함 · 상담 {shortId(issue.session_id)}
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
  );
}

function AiWork({ data, config }: { data: Summary; config: AdminDomainConfig }) {
  const runs = Object.values(data.runs_today).reduce((sum, value) => sum + value, 0);
  const teams = Object.entries(config.teams);
  if (!data.recorder.enabled && data.sessions_total === 0)
    return (
      <p className="adm-state adm-state-pending">
        실행 기록이 저장되지 않아 오늘 처리한 상담·검증·견적 수를 셀 수 없습니다. 0건이 아니라
        미측정입니다.
      </p>
    );
  return (
    <>
      {!data.recorder.enabled && (
        <p className="adm-stale" role="status">
          상담 기록 저장이 꺼져 있어 지금 들어오는 상담은 세지 않습니다. 아래 숫자는 이미 저장된
          기록 기준입니다.
        </p>
      )}
      <dl className="adm-counters">
        <div>
          <dt>상담</dt>
          <dd className="adm-num">{formatCount(data.sessions_today)}</dd>
        </div>
        <div>
          <dt>처리한 실행</dt>
          <dd className="adm-num">{formatCount(runs)}</dd>
        </div>
        <div>
          <dt>견적 초안</dt>
          <dd className="adm-num">{formatCount(data.quotes_today.drafted)}</dd>
        </div>
        <div>
          <dt>견적 확정</dt>
          <dd className="adm-num">{formatCount(data.quotes_today.confirmed)}</dd>
        </div>
        <div>
          <dt>실패</dt>
          <dd className="adm-num">
            {formatCount(data.failed_runs_today)}
            <small>서버 {formatCount(data.system_failures_today)}</small>
          </dd>
        </div>
      </dl>
      {teams.length > 0 && (
        <ul className="adm-teams" aria-label="업무팀과 처리 방식">
          {teams.map(([code, team]) => (
            <li key={code}>
              <strong>{team.label}</strong>
              <ActorMark actor={team.actor} />
              <span>{team.does}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
