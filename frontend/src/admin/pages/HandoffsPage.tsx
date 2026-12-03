import { useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { sendAdmin } from "../api/transport";
import { useAdminResource } from "../api/useAdminResource";
import { useSubmit } from "../api/useSubmit";
import { ActorMark, Panel, ResourceView, StatusText } from "../components/AdminParts";
import { ConfirmBox, Segmented, UnavailableNote } from "../components/Kit";
import { formatDateTime, josa, shortId } from "../format";
import { ISSUE_KIND, ISSUE_STATUS } from "./statusText";

type Summary = components["schemas"]["ConsultationSummaryOut"];
type Issue = components["schemas"]["IssueRow"];
type IssueUpdate = components["schemas"]["IssueUpdateIn"];

const NEXT: Partial<Record<Issue["status"], Issue["status"]>> = {
  received: "classified",
  classified: "working",
  working: "done",
};

/** 업무팀이 스스로 끝내지 못한 상담을 사람이 이어받는다. 담당 지정과 상태 변경은 바로 저장된다. */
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
  const [scope, setScope] = useState<"open" | "all">("open");
  const issues = useAdminResource<Issue[]>(
    domain,
    `/issues?include_test=${includeTest}&open_only=${scope === "open"}`,
    { onAccessLost, pollMs: 15_000 },
  );
  const summary = useAdminResource<Summary>(
    domain,
    `/consultations/summary?include_test=${includeTest}`,
    { onAccessLost, pollMs: 30_000 },
  );
  const [selected, setSelected] = useState<number | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);

  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>인계·이슈</h2>
        <p>
          업무팀이 스스로 끝내지 못한 상담입니다. 담당을 정하고, 처리 단계를 앞으로 옮기고, 상담을
          열어 고객이 한 말과 멈춘 단계를 봅니다.
        </p>
      </header>
      {notice && (
        <p
          className={notice.error ? "adm-banner adm-banner-error" : "adm-banner"}
          role={notice.error ? "alert" : "status"}
        >
          {notice.text}
        </p>
      )}
      <ResourceView
        state={issues.state}
        onRetry={issues.reload}
        unavailable={
          <UnavailableNote
            what="이슈를 읽는 서버 기능이 아직 연결되지 않았습니다."
            hash={`#admin-${domain}/handoffs`}
          />
        }
      >
        {(rows) => {
          const current = rows.find((issue) => issue.issue_id === selected) ?? rows[0];
          return (
            <div className="adm-desk2">
              <Panel title="이슈" className="adm-list-panel" meta={`${rows.length}건`}>
                <div className="adm-filters">
                  <Segmented
                    label="범위"
                    value={scope}
                    onChange={(value) => {
                      setScope(value);
                      setSelected(null);
                    }}
                    options={[
                      { value: "open", label: "처리할 이슈" },
                      { value: "all", label: "완료 포함" },
                    ]}
                  />
                </div>
                {rows.length === 0 ? (
                  <p className="adm-state">
                    {scope === "open" ? "지금 처리할 이슈가 없습니다." : "이슈가 없습니다."}
                  </p>
                ) : (
                  <ul className="adm-rows" aria-label="이슈 목록">
                    {rows.map((issue) => (
                      <li key={issue.issue_id}>
                        <button
                          type="button"
                          aria-current={issue === current ? "true" : undefined}
                          onClick={() => setSelected(issue.issue_id)}
                        >
                          <span className="adm-row-top">
                            <StatusText tone={issue.status === "done" ? "ok" : "attn"}>
                              {ISSUE_STATUS[issue.status]}
                            </StatusText>
                            <span className="adm-row-time">{formatDateTime(issue.created_at)}</span>
                          </span>
                          <span className="adm-row-main">{issue.reason}</span>
                          <span className="adm-row-sub">
                            {ISSUE_KIND[issue.kind] ?? issue.kind} ·{" "}
                            {issue.assignee_label ? `담당 ${issue.assignee_label}` : "담당 없음"}
                            {issue.traffic === "test" ? " · 시험" : ""}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
              {current ? (
                <IssueDetail
                  key={`${current.issue_id}-${current.status}-${current.assignee_id}`}
                  domain={domain}
                  issue={current}
                  onAccessLost={onAccessLost}
                  onOpenConsultation={onOpenConsultation}
                  onDone={(text, error) => {
                    setNotice({ text, error });
                    issues.reload();
                  }}
                />
              ) : (
                <section className="adm-panel adm-detail-empty" aria-label="이슈 내용">
                  <p className="adm-state">이슈를 고르면 처리 단추가 여기에 보입니다.</p>
                </section>
              )}
            </div>
          );
        }}
      </ResourceView>
      <ResourceView state={summary.state} onRetry={summary.reload} unavailable={null}>
        {(data) => (
          <div className="adm-two">
            <Panel
              title="오늘 서버 오류로 멈춘 실행"
              meta={`${data.failed_runs.filter((run) => run.system).length}건`}
            >
              <FailedList
                runs={data.failed_runs.filter((run) => run.system)}
                onOpen={onOpenConsultation}
              />
            </Panel>
            <Panel
              title="오늘 고객 입력 때문에 멈춘 실행"
              meta={`${data.failed_runs.filter((run) => !run.system).length}건`}
            >
              <FailedList
                runs={data.failed_runs.filter((run) => !run.system)}
                onOpen={onOpenConsultation}
              />
            </Panel>
          </div>
        )}
      </ResourceView>
    </div>
  );
}

function IssueDetail({
  domain,
  issue,
  onAccessLost,
  onOpenConsultation,
  onDone,
}: {
  domain: AdminDomain;
  issue: Issue;
  onAccessLost: (status: number) => void;
  onOpenConsultation: (sessionId: string) => void;
  onDone: (text: string, error: boolean) => void;
}) {
  const submit = useSubmit(onAccessLost);
  const [confirmDone, setConfirmDone] = useState(false);
  const next = NEXT[issue.status];

  async function change(update: Pick<IssueUpdate, "status" | "assign">, label: string) {
    const body: IssueUpdate = {
      expected_status: issue.status,
      expected_assignee_id: issue.assignee_id,
      ...update,
    };
    const result = await submit.run(
      () => sendAdmin<Issue>(domain, `/issues/${issue.issue_id}`, "PATCH", body),
      {
        409: "다른 관리자가 먼저 바꿨습니다. 최신 내용을 다시 읽었습니다.",
        404: "이 이슈를 찾지 못했습니다. 목록을 다시 읽었습니다.",
      },
    );
    setConfirmDone(false);
    if (result.ok) onDone(`이슈 #${issue.issue_id}: ${label}`, false);
    else if (result.message) onDone(result.message, true);
  }

  return (
    <section className="adm-panel adm-detail" aria-label="이슈 내용">
      <header className="adm-panel-head">
        <h3>이슈 #{issue.issue_id}</h3>
        <StatusText tone={issue.status === "done" ? "ok" : "attn"}>
          {ISSUE_STATUS[issue.status]}
        </StatusText>
      </header>
      <div className="adm-panel-body adm-detail-body">
        <p className="adm-detail-line">
          <span className="adm-tag">{ISSUE_KIND[issue.kind] ?? issue.kind}</span>
          <span>접수 {formatDateTime(issue.created_at)}</span>
          {issue.traffic === "test" && <span className="adm-tag">시험 상담</span>}
        </p>
        <h4>사유</h4>
        <p>{issue.reason}</p>
        <h4>담당</h4>
        <p>
          <ActorMark actor="human" /> {issue.assignee_label ?? "아직 담당자가 없습니다."}
        </p>
        <ol className="adm-steps" aria-label="처리 단계">
          {(["received", "classified", "working", "done"] as const).map((step) => (
            <li
              key={step}
              className={
                step === issue.status
                  ? "adm-step-now"
                  : ["received", "classified", "working", "done"].indexOf(step) <
                      ["received", "classified", "working", "done"].indexOf(issue.status)
                    ? "adm-step-past"
                    : ""
              }
              aria-current={step === issue.status ? "step" : undefined}
            >
              {ISSUE_STATUS[step]}
            </li>
          ))}
        </ol>
        <p className="adm-links">
          <button
            type="button"
            className="adm-link"
            onClick={() => onOpenConsultation(issue.session_id)}
          >
            상담 {shortId(issue.session_id)} 열기
          </button>
        </p>
        {issue.status !== "done" &&
          (confirmDone ? (
            <ConfirmBox
              title="완료 처리"
              confirmLabel="완료로 바꾸기"
              busy={submit.pending}
              onConfirm={() => void change({ status: "done" }, "완료로 바꿨습니다.")}
              onCancel={() => setConfirmDone(false)}
            >
              <p>완료한 이슈는 다시 열 수 없습니다. 고객에게 따로 연락해야 하면 먼저 연락하세요.</p>
            </ConfirmBox>
          ) : (
            <div className="adm-actions">
              {issue.assignee_id === null ? (
                <button
                  type="button"
                  className="adm-button adm-primary"
                  disabled={submit.pending}
                  onClick={() => void change({ assign: "self" }, "내게 배정했습니다.")}
                >
                  내게 배정
                </button>
              ) : (
                <button
                  type="button"
                  className="adm-button"
                  disabled={submit.pending}
                  onClick={() => void change({ assign: "release" }, "담당을 놓았습니다.")}
                >
                  담당 놓기
                </button>
              )}
              {next && next !== "done" && (
                <button
                  type="button"
                  className="adm-button"
                  disabled={submit.pending}
                  onClick={() =>
                    void change(
                      { status: next },
                      `${josa(ISSUE_STATUS[next], "으로", "로")} 옮겼습니다.`,
                    )
                  }
                >
                  {josa(ISSUE_STATUS[next], "으로", "로")}
                </button>
              )}
              <button
                type="button"
                className="adm-button"
                disabled={submit.pending}
                onClick={() => setConfirmDone(true)}
              >
                완료
              </button>
            </div>
          ))}
        <p className="adm-small">
          고객에게 답장하는 기능과 내부 메모 칸은 아직 없습니다. 메모는 서버 칸이 생기면 붙입니다.
        </p>
      </div>
    </section>
  );
}

function FailedList({
  runs,
  onOpen,
}: {
  runs: Summary["failed_runs"];
  onOpen: (sessionId: string) => void;
}) {
  if (!runs.length) return <p className="adm-state">없습니다.</p>;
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
