import { useState } from "react";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { sendAdmin } from "../api/transport";
import { useAdminResource } from "../api/useAdminResource";
import { useSubmit } from "../api/useSubmit";
import { ActorMark, Panel, ResourceView, StatusText } from "../components/AdminParts";
import { ConfirmBox, History, Segmented, UnavailableNote } from "../components/Kit";
import type { ApprovalDecision, ApprovalDecisionIn, ApprovalItem } from "../contracts";
import { formatDateTime, josa, shortId } from "../format";
import type { AdminPage } from "./adminMenu";
import { APPROVAL_KIND, APPROVAL_STATUS, DECISION_DONE, DECISION_LABEL } from "./statusText";

type Navigate = (page: AdminPage, id?: string | null) => void;

export function ApprovalsPage({
  domain,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const { state, reload } = useAdminResource<{ items: ApprovalItem[] }>(domain, "/approvals", {
    onAccessLost,
    pollMs: 30_000,
  });
  const [tab, setTab] = useState<"todo" | "done">("todo");
  const [kind, setKind] = useState<string>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);

  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>승인함</h2>
        <p>
          업무팀이 스스로 확정하지 않고 사람에게 넘긴 결정입니다. 근거를 보고 승인하거나 반려합니다.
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
        state={state}
        onRetry={reload}
        unavailable={
          <UnavailableNote
            what="승인 요청을 만들고 저장하는 서버 기능이 아직 연결되지 않았습니다. 지금 상담은 발주나 고객 차단을 실행하지 않습니다."
            hash={`#admin-${domain}/approvals`}
          />
        }
      >
        {(data) => {
          const todo = data.items.filter((item) => item.status === "pending");
          const done = data.items.filter((item) => item.status !== "pending");
          const pool = (tab === "todo" ? todo : done).filter(
            (item) => kind === "all" || item.kind === kind,
          );
          const current = pool.find((item) => item.approval_id === selected) ?? pool[0];
          const kinds = [...new Set(data.items.map((item) => item.kind))];
          return (
            <div className="adm-desk2">
              <Panel title="결정할 일" className="adm-list-panel" meta={`${todo.length}건 대기`}>
                <div className="adm-filters">
                  <Segmented
                    label="처리 상태"
                    value={tab}
                    onChange={(value) => {
                      setTab(value);
                      setSelected(null);
                    }}
                    options={[
                      { value: "todo", label: "처리할 일", count: todo.length },
                      { value: "done", label: "처리한 일", count: done.length },
                    ]}
                  />
                  <Segmented
                    label="종류"
                    value={kind}
                    onChange={(value) => {
                      setKind(value);
                      setSelected(null);
                    }}
                    options={[
                      { value: "all", label: "전체" },
                      ...kinds.map((value) => ({ value, label: APPROVAL_KIND[value] ?? value })),
                    ]}
                  />
                </div>
                {pool.length === 0 ? (
                  <p className="adm-state">
                    {tab === "todo" ? "지금 결정할 일이 없습니다." : "처리한 일이 없습니다."}
                  </p>
                ) : (
                  <ul className="adm-rows" aria-label="승인 요청 목록">
                    {pool.map((item) => (
                      <li key={item.approval_id}>
                        <button
                          type="button"
                          aria-current={item === current ? "true" : undefined}
                          onClick={() => setSelected(item.approval_id)}
                        >
                          <span className="adm-row-top">
                            <StatusText tone={APPROVAL_STATUS[item.status].tone}>
                              {APPROVAL_KIND[item.kind] ?? item.kind}
                            </StatusText>
                            <span className="adm-row-time">{formatDateTime(item.created_at)}</span>
                          </span>
                          <span className="adm-row-main">{item.title}</span>
                          <span className="adm-row-sub">
                            <ActorMark actor={item.requested_by.actor} /> {item.requested_by.label}
                            {item.status !== "pending"
                              ? ` · ${APPROVAL_STATUS[item.status].text}`
                              : ""}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
              {current ? (
                <ApprovalDetail
                  key={`${current.approval_id}-${current.version}`}
                  domain={domain}
                  item={current}
                  onDone={(text, error) => {
                    setNotice({ text, error });
                    reload();
                  }}
                  onAccessLost={onAccessLost}
                  onNavigate={onNavigate}
                />
              ) : (
                <section className="adm-panel adm-detail-empty" aria-label="결정 내용">
                  <p className="adm-state">왼쪽에서 결정할 일을 고르면 근거가 여기에 보입니다.</p>
                </section>
              )}
            </div>
          );
        }}
      </ResourceView>
    </div>
  );
}

function ApprovalDetail({
  domain,
  item,
  onDone,
  onAccessLost,
  onNavigate,
}: {
  domain: AdminDomain;
  item: ApprovalItem;
  onDone: (text: string, error: boolean) => void;
  onAccessLost: (status: number) => void;
  onNavigate: Navigate;
}) {
  const [memo, setMemo] = useState("");
  const [asking, setAsking] = useState<ApprovalDecision | null>(null);
  const [missingReason, setMissingReason] = useState(false);
  const submit = useSubmit(onAccessLost);
  const status = APPROVAL_STATUS[item.status];

  function ask(decision: ApprovalDecision) {
    if (item.reason_required_for.includes(decision) && !memo.trim()) {
      setMissingReason(true);
      return;
    }
    setMissingReason(false);
    setAsking(decision);
  }

  async function decide(decision: ApprovalDecision) {
    const body: ApprovalDecisionIn = {
      decision,
      memo: memo.trim(),
      expected_version: item.version,
    };
    const result = await submit.run(
      () =>
        sendAdmin<ApprovalItem>(domain, `/approvals/${item.approval_id}/decision`, "POST", body),
      { 409: "다른 관리자가 먼저 처리했습니다. 최신 내용을 다시 읽었습니다." },
    );
    setAsking(null);
    if (result.ok) onDone(`${josa(item.title, "을", "를")} ${DECISION_DONE[decision]}`, false);
    else if (result.message) onDone(result.message, true);
  }

  return (
    <section className="adm-panel adm-detail" aria-label="결정 내용">
      <header className="adm-panel-head">
        <h3>{item.title}</h3>
        <StatusText tone={status.tone}>{status.text}</StatusText>
      </header>
      <div className="adm-panel-body adm-detail-body">
        <p className="adm-detail-line">
          <span className="adm-tag">{APPROVAL_KIND[item.kind] ?? item.kind}</span>
          <ActorMark actor={item.requested_by.actor} />
          <span>
            요청: {item.requested_by.label} · {formatDateTime(item.created_at)}
          </span>
        </p>
        <h4>왜 사람에게 왔나</h4>
        <p>{item.reason}</p>
        <h4>업무팀이 낸 결과</h4>
        <p>{item.system_result}</p>
        <h4>근거</h4>
        <table className="adm-table adm-table-compact" aria-label="근거">
          <tbody>
            {item.evidence.map((row) => (
              <tr key={row.label}>
                <th scope="row">{row.label}</th>
                <td>{row.value}</td>
                <td className="adm-muted">{row.source ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="adm-two-text">
          <div>
            <h4>승인하지 않고 두면</h4>
            <p>{item.if_waiting}</p>
          </div>
          <div>
            <h4>결정하면</h4>
            <ul className="adm-reasons">
              {item.actions.map((action) => (
                <li key={action}>
                  <strong>{DECISION_LABEL[action]}</strong> {item.outcomes[action] ?? ""}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <p className="adm-links">
          {item.related.session_id && (
            <button
              type="button"
              className="adm-link"
              onClick={() => onNavigate("consultations", item.related.session_id)}
            >
              상담 {shortId(item.related.session_id)} 열기
            </button>
          )}
          {item.related.quote_id && (
            <button type="button" className="adm-link" onClick={() => onNavigate("quotes")}>
              견적 보기
            </button>
          )}
          {item.kind === "purchase_order" && (
            <button type="button" className="adm-link" onClick={() => onNavigate("orders")}>
              발주서 보기
            </button>
          )}
          {item.related.customer && <span className="adm-tag">{item.related.customer}</span>}
        </p>
        <h4>처리 이력</h4>
        <History lines={item.history} />
        {item.status === "pending" ? (
          <div className="adm-decide">
            <label htmlFor={`memo-${item.approval_id}`}>
              결정 메모
              {item.reason_required_for.length
                ? ` (${item.reason_required_for.map((action) => DECISION_LABEL[action]).join("·")}할 때 필수)`
                : " (선택)"}
            </label>
            <textarea
              id={`memo-${item.approval_id}`}
              maxLength={300}
              value={memo}
              onChange={(event) => {
                setMemo(event.target.value);
                setMissingReason(false);
                setAsking(null);
              }}
              rows={2}
            />
            {missingReason && (
              <p className="adm-error" role="alert">
                이 결정에는 사유가 필요합니다.
              </p>
            )}
            {asking ? (
              <ConfirmBox
                title={`${DECISION_LABEL[asking]} 확정`}
                confirmLabel={`${DECISION_LABEL[asking]} 확정`}
                danger={asking === "reject" || item.kind === "customer_block"}
                busy={submit.pending}
                onConfirm={() => void decide(asking)}
                onCancel={() => setAsking(null)}
              >
                <p>{item.outcomes[asking]}</p>
              </ConfirmBox>
            ) : (
              <div className="adm-actions">
                {item.actions.map((action) => (
                  <button
                    key={action}
                    type="button"
                    className={action === "approve" ? "adm-button adm-primary" : "adm-button"}
                    onClick={() => ask(action)}
                  >
                    {DECISION_LABEL[action]}
                  </button>
                ))}
              </div>
            )}
          </div>
        ) : (
          <p className="adm-decided">
            <StatusText tone={status.tone}>{status.text}</StatusText>
            {item.decided_by} · {item.decided_at ? formatDateTime(item.decided_at) : ""}
            {item.memo ? ` · ${item.memo}` : ""}
          </p>
        )}
      </div>
    </section>
  );
}
