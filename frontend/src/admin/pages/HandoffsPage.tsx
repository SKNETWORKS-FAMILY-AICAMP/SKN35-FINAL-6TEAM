import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { formatDateTime, shortId } from "../format";
import { ISSUE_STATUS } from "./statusText";

type Summary = components["schemas"]["ConsultationSummaryOut"];

/** 사람이 이어받아야 할 상담. 지금은 읽기만 한다(담당 지정·상태 변경은 다음 단계). */
export function HandoffsPage({
  domain,
  includeTest,
  onOpenConsultation,
  onAccessLost,
}: {
  domain: AdminDomain;
  includeTest: boolean;
  onOpenConsultation: (sessionId: string) => void;
  onAccessLost: (status: number) => void;
}) {
  const summary = useAdminResource<Summary>(
    domain,
    `/consultations/summary?include_test=${includeTest}`,
    { onAccessLost, pollMs: 15_000 },
  );
  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>인계·이슈</h2>
        <p>
          AI 상담이 스스로 끝내지 못한 상담입니다. 상담을 열면 고객이 한 말과 멈춘 단계를 함께
          봅니다.
        </p>
      </header>
      <ResourceView
        state={summary.state}
        onRetry={summary.reload}
        unavailable={<p>상담 기록을 읽는 기능이 이 서버에 없습니다.</p>}
      >
        {(data) => {
          const system = data.failed_runs.filter((run) => run.system);
          const input = data.failed_runs.filter((run) => !run.system);
          return (
            <>
              {!data.recorder.enabled && (
                <div className="adm-callout" role="note">
                  <StatusText tone="attn">상담 기록 저장이 꺼져 있습니다</StatusText>
                  <p>새로 생기는 이슈가 저장되지 않습니다.</p>
                </div>
              )}
              <Panel title="열린 이슈" meta={`${data.open_issues.length}건`}>
                {data.open_issues.length === 0 ? (
                  <p className="adm-state">열린 이슈가 없습니다.</p>
                ) : (
                  <ul className="adm-rows" aria-label="열린 이슈">
                    {data.open_issues.map((issue) => (
                      <li key={issue.issue_id}>
                        <button type="button" onClick={() => onOpenConsultation(issue.session_id)}>
                          <span className="adm-row-top">
                            <StatusText tone="attn">{ISSUE_STATUS[issue.status]}</StatusText>
                            <span className="adm-row-time">{formatDateTime(issue.created_at)}</span>
                          </span>
                          <span className="adm-row-main">{issue.reason}</span>
                          <span className="adm-row-sub">
                            이슈 #{issue.issue_id} · 상담 {shortId(issue.session_id)}
                            {issue.kind === "system_failure" ? " · 서버 오류로 멈춤" : ""}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
              <div className="adm-two">
                <Panel title="오늘 서버 오류로 멈춘 실행" meta={`${system.length}건`}>
                  {system.length === 0 ? (
                    <p className="adm-state">없습니다.</p>
                  ) : (
                    <FailedList runs={system} onOpen={onOpenConsultation} />
                  )}
                </Panel>
                <Panel title="오늘 고객 입력 때문에 멈춘 실행" meta={`${input.length}건`}>
                  {input.length === 0 ? (
                    <p className="adm-state">없습니다.</p>
                  ) : (
                    <FailedList runs={input} onOpen={onOpenConsultation} />
                  )}
                </Panel>
              </div>
            </>
          );
        }}
      </ResourceView>
    </div>
  );
}

function FailedList({
  runs,
  onOpen,
}: {
  runs: Summary["failed_runs"];
  onOpen: (sessionId: string) => void;
}) {
  return (
    <ul className="adm-rows">
      {runs.map((run) => (
        <li key={run.run_id}>
          <button type="button" onClick={() => onOpen(run.session_id)}>
            <span className="adm-row-top">
              <StatusText tone={run.system ? "fail" : "idle"}>
                {run.system ? "서버 오류" : "입력 문제"}
              </StatusText>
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
