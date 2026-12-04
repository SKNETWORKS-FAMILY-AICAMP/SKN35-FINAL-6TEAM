import { useState } from "react";
import type { components } from "../../api/pcSchema";
import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { sendAdmin } from "../api/transport";
import { useAdminResource } from "../api/useAdminResource";
import { useSubmit } from "../api/useSubmit";
import { ActorMark, Panel, ResourceView, StatusText, type Tone } from "../components/AdminParts";
import { ConfirmBox, Segmented, UnavailableNote } from "../components/Kit";
import type { StaffInvite, StaffMember } from "../contracts";
import { callsAi, teamInfo, type AdminDomainConfig } from "../domain/adminDomains";
import { formatCount, formatDateTime, josa, shortId } from "../format";

type RunRow = components["schemas"]["RunListRow"];
type TeamStats = components["schemas"]["TeamStatsOut"];

const RUN_TONE: Record<string, { text: string; tone: Tone }> = {
  running: { text: "처리 중", tone: "run" },
  needs_input: { text: "고객 입력 대기", tone: "idle" },
  needs_revision: { text: "수정 필요", tone: "attn" },
  completed: { text: "완료", tone: "ok" },
  failed: { text: "실패", tone: "fail" },
};

function seconds(ms: number | null) {
  if (ms === null) return "–";
  const value = ms / 1000;
  return `${value < 10 ? value.toFixed(1) : Math.round(value)}초`;
}

/* ── 실행 기록 ─────────────────────────────────────────────────────── */

export function RunsPage({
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
  const [status, setStatus] = useState("all");
  const query = new URLSearchParams({ include_test: String(includeTest), limit: "100" });
  if (status !== "all") query.set("status", status);
  const runs = useAdminResource<RunRow[]>(domain, `/runs?${query}`, {
    onAccessLost,
    pollMs: 15_000,
  });
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>실행 기록</h2>
        <p>
          업무팀이 처리한 일 하나하나입니다. 어느 팀이 AI 를 불렀는지, 규칙으로 처리했는지, 얼마나
          걸렸고 어디서 멈췄는지 봅니다. 줄을 누르면 그 상담의 처리 단계로 갑니다.
        </p>
      </header>
      <Panel
        title="최근 실행"
        meta={
          <Segmented
            label="상태"
            value={status}
            onChange={setStatus}
            options={[
              { value: "all", label: "전체" },
              { value: "failed", label: "실패" },
              { value: "running", label: "처리 중" },
              { value: "needs_input", label: "고객 대기" },
              { value: "completed", label: "완료" },
            ]}
          />
        }
      >
        <ResourceView
          state={runs.state}
          onRetry={runs.reload}
          unavailable={
            <UnavailableNote
              what="실행 기록을 읽는 서버 기능이 없습니다."
              hash={`#admin-${domain}/runs`}
            />
          }
        >
          {(rows) => {
            if (!rows.length) return <p className="adm-state">기록된 실행이 없습니다.</p>;
            const longest = Math.max(1, ...rows.map((row) => row.duration_ms ?? 0));
            return (
              <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="실행 목록">
                <table className="adm-table adm-table-runs" aria-label="실행 목록">
                  <thead>
                    <tr>
                      <th scope="col">시작</th>
                      <th scope="col">실행</th>
                      <th scope="col">처리 방식</th>
                      <th scope="col">걸린 시간</th>
                      <th scope="col">상태</th>
                      <th scope="col">상담</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => {
                      const team = teamInfo(config, row.team);
                      const tone = RUN_TONE[row.status] ?? {
                        text: row.status,
                        tone: "idle" as Tone,
                      };
                      return (
                        <tr key={row.run_id}>
                          <td className="adm-when">{formatDateTime(row.started_at)}</td>
                          <th scope="row">
                            {row.label}
                            {row.failure && (
                              <small className="adm-row-error">
                                {row.system_failure ? "서버 오류: " : "입력 문제: "}
                                {row.failure}
                              </small>
                            )}
                          </th>
                          <td>
                            {team ? (
                              <>
                                {team.label} <ActorMark actor={team.actor} />
                              </>
                            ) : (
                              "–"
                            )}
                          </td>
                          <td>
                            <span className="adm-inline-bar" aria-hidden="true">
                              <span
                                className={`adm-inline-bar-${tone.tone}`}
                                style={{
                                  width: `${row.duration_ms === null ? 3 : Math.max(3, (row.duration_ms / longest) * 100)}%`,
                                }}
                              />
                            </span>
                            <span className="adm-num">{seconds(row.duration_ms)}</span>
                          </td>
                          <td>
                            <StatusText tone={tone.tone}>{tone.text}</StatusText>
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
                      );
                    })}
                  </tbody>
                </table>
              </div>
            );
          }}
        </ResourceView>
      </Panel>
    </div>
  );
}

/* ── AI·사람 직원 ─────────────────────────────────────────────────── */

export function StaffPage({
  domain,
  config,
  includeTest,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  includeTest: boolean;
  onAccessLost: (status: number) => void;
}) {
  const [tab, setTab] = useState<"ai" | "people">("ai");
  return (
    <div className="adm-page adm-page-wide">
      <header className="adm-page-head">
        <h2>AI·사람 직원</h2>
        <p>
          {callsAi(config)
            ? "AI 업무팀과 사람 직원이 각각 맡은 일입니다. AI 를 부르는 일, 규칙으로 처리하는 일, 사람이 정하는 일을 나눠 봅니다."
            : "자동 업무팀과 사람 직원이 각각 맡은 일입니다. 자료를 찾는 일, 규칙으로 처리하는 일, 사람이 정하는 일을 나눠 봅니다."}
        </p>
      </header>
      <Segmented
        label="직원 구분"
        value={tab}
        onChange={setTab}
        options={[
          { value: "ai", label: callsAi(config) ? "AI 업무팀" : "자동 업무팀" },
          { value: "people", label: "사람 직원" },
        ]}
      />
      {tab === "ai" ? (
        <AiTeams
          domain={domain}
          config={config}
          includeTest={includeTest}
          onAccessLost={onAccessLost}
        />
      ) : (
        <People domain={domain} config={config} onAccessLost={onAccessLost} />
      )}
    </div>
  );
}

function AiTeams({
  domain,
  config,
  includeTest,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  includeTest: boolean;
  onAccessLost: (status: number) => void;
}) {
  const stats = useAdminResource<TeamStats>(
    domain,
    config.connected.consultations ? `/teams/stats?include_test=${includeTest}` : null,
    { onAccessLost },
  );
  const teams = Object.entries(config.teams);
  if (!teams.length)
    return (
      <Panel title="AI 업무팀">
        <p className="adm-state adm-state-pending">이 업종에는 아직 상담 업무팀이 없습니다.</p>
      </Panel>
    );
  const byTeam = stats.state.status === "ready" ? stats.state.data.teams : [];
  return (
    <>
      <Panel
        title="업무팀별 처리"
        meta={
          stats.state.status === "ready"
            ? `최근 7일 · ${formatDateTime(stats.state.data.since)}부터`
            : undefined
        }
      >
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="업무팀별 처리">
          <table className="adm-table" aria-label="업무팀별 처리">
            <thead>
              <tr>
                <th scope="col">팀</th>
                <th scope="col">처리 방식</th>
                <th scope="col">하는 일</th>
                <th scope="col" className="adm-num">
                  처리
                </th>
                <th scope="col" className="adm-num">
                  실패
                </th>
                <th scope="col" className="adm-num">
                  p50
                </th>
                <th scope="col" className="adm-num">
                  p95
                </th>
              </tr>
            </thead>
            <tbody>
              {teams.map(([code, team]) => {
                const row = byTeam.find((item) => item.team === code);
                return (
                  <tr key={code}>
                    <th scope="row">{team.label}</th>
                    <td>
                      <ActorMark actor={team.actor} />
                    </td>
                    <td className="adm-wrap">{team.does}</td>
                    <td className="adm-num">{row ? formatCount(row.tasks) : "미측정"}</td>
                    <td className="adm-num">{row ? formatCount(row.failed) : "–"}</td>
                    <td className="adm-num">{row ? seconds(row.p50_ms) : "–"}</td>
                    <td className="adm-num">{row ? seconds(row.p95_ms) : "–"}</td>
                  </tr>
                );
              })}
              <tr>
                <th scope="row">사람 담당</th>
                <td>
                  <ActorMark actor="human" />
                </td>
                <td className="adm-wrap">
                  업무팀이 넘긴 상담을 이어받고, 발주 확정·고객 차단처럼 되돌리기 어려운 일을
                  정합니다.
                </td>
                <td className="adm-num">–</td>
                <td className="adm-num">–</td>
                <td className="adm-num">–</td>
                <td className="adm-num">–</td>
              </tr>
            </tbody>
          </table>
        </div>
        {(stats.state.status === "unavailable" || !config.connected.consultations) && (
          <p className="adm-small">처리 건수는 상담 기록이 저장될 때부터 셉니다.</p>
        )}
        <p className="adm-small">
          {callsAi(config)
            ? "AI 호출 비용과 토큰 수는 아직 기록하지 않아 미측정입니다. 모델과 사용 여부는 서버 설정으로 정하고 이 화면에서는 바꾸지 않습니다."
            : "이 업종의 상담은 글을 만드는 AI 를 부르지 않습니다. 그래서 호출 비용과 토큰 수도 없습니다."}
        </p>
      </Panel>
    </>
  );
}

function People({
  domain,
  config,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  onAccessLost: (status: number) => void;
}) {
  const staff = useAdminResource<StaffMember[]>(domain, "/staff", { onAccessLost });
  const invites = useAdminResource<StaffInvite[]>(domain, "/invites", { onAccessLost });
  const submit = useSubmit(onAccessLost);
  const [pending, setPending] = useState<{
    member: StaffMember;
    change: Partial<StaffMember>;
    text: string;
  } | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const [inviteRole, setInviteRole] = useState<"staff" | "admin">("staff");
  const [inviteDept, setInviteDept] = useState(config.departments[1]);
  const [inviteDays, setInviteDays] = useState(7);

  async function apply() {
    if (!pending) return;
    const result = await submit.run(() =>
      sendAdmin<StaffMember>(domain, `/staff/${pending.member.account_id}`, "PATCH", {
        ...pending.change,
        expected_version: pending.member.version,
      }),
    );
    setPending(null);
    setNotice(
      result.ok
        ? { text: `${pending.member.name}: ${pending.text}`, error: false }
        : { text: result.message, error: true },
    );
    staff.reload();
  }

  async function invite() {
    const result = await submit.run(() =>
      sendAdmin<StaffInvite>(domain, "/invites", "POST", {
        role: inviteRole,
        department: inviteDept,
        days: inviteDays,
      }),
    );
    setNotice(
      result.ok
        ? { text: `인증번호 ${result.data.code} 를 만들었습니다.`, error: false }
        : { text: result.message, error: true },
    );
    invites.reload();
  }

  return (
    <>
      {notice && (
        <p className={notice.error ? "adm-banner adm-banner-error" : "adm-banner"} role="status">
          {notice.text}
        </p>
      )}
      <Panel title="사람 직원">
        <ResourceView
          state={staff.state}
          onRetry={staff.reload}
          unavailable={
            <UnavailableNote
              what="직원 목록과 권한을 바꾸는 서버 기능이 아직 연결되지 않았습니다."
              hash={`#admin-${domain}/staff`}
            />
          }
        >
          {(rows) => (
            <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="사람 직원">
              <table className="adm-table" aria-label="사람 직원">
                <thead>
                  <tr>
                    <th scope="col">이름</th>
                    <th scope="col">역할</th>
                    <th scope="col">부서</th>
                    <th scope="col">상태</th>
                    <th scope="col" className="adm-num">
                      맡은 이슈
                    </th>
                    <th scope="col" className="adm-num">
                      완료
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((member) => (
                    <tr key={member.account_id}>
                      <th scope="row">
                        {member.name}
                        <small className="adm-muted">
                          {" "}
                          {member.login_id}
                          {member.me ? " · 나" : ""}
                        </small>
                      </th>
                      <td>
                        <select
                          aria-label={`${member.name} 역할`}
                          value={member.role}
                          disabled={member.me || submit.pending}
                          onChange={(event) =>
                            setPending({
                              member,
                              change: { role: event.target.value as StaffMember["role"] },
                              text: `역할을 ${event.target.value === "admin" ? "관리자로" : "상담원으로"} 바꿨습니다.`,
                            })
                          }
                        >
                          <option value="admin">관리자</option>
                          <option value="staff">상담원</option>
                        </select>
                      </td>
                      <td>
                        <select
                          aria-label={`${member.name} 부서`}
                          value={member.department}
                          disabled={submit.pending}
                          onChange={(event) =>
                            setPending({
                              member,
                              change: { department: event.target.value },
                              text: `부서를 ${josa(event.target.value, "으로", "로")} 바꿨습니다.`,
                            })
                          }
                        >
                          {config.departments.map((dept) => (
                            <option key={dept}>{dept}</option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <select
                          aria-label={`${member.name} 상태`}
                          value={member.active ? "on" : "off"}
                          disabled={member.me || submit.pending}
                          onChange={(event) =>
                            setPending({
                              member,
                              change: { active: event.target.value === "on" },
                              text:
                                event.target.value === "on"
                                  ? "활성으로 바꿨습니다."
                                  : "비활성으로 바꿨습니다.",
                            })
                          }
                        >
                          <option value="on">활성</option>
                          <option value="off">비활성</option>
                        </select>
                      </td>
                      <td className="adm-num">{member.open_issues}</td>
                      <td className="adm-num">{member.done_issues}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </ResourceView>
        {pending && (
          <ConfirmBox
            title="직원 정보 바꾸기"
            confirmLabel="바꾸기"
            danger={pending.change.active === false}
            busy={submit.pending}
            onConfirm={() => void apply()}
            onCancel={() => {
              setPending(null);
              staff.reload();
            }}
          >
            <p>
              {pending.member.name}: {pending.text.replace("바꿨습니다.", "바꿀까요?")}
              {pending.change.active === false && pending.member.open_issues > 0
                ? ` 맡은 이슈 ${pending.member.open_issues}건은 다른 직원에게 다시 배정해야 합니다.`
                : ""}
              {pending.change.active === false ? " 로그인이 바로 끊깁니다." : ""}
            </p>
          </ConfirmBox>
        )}
        <p className="adm-small">자기 자신의 관리자 권한과 활성 상태는 바꿀 수 없습니다.</p>
      </Panel>
      <Panel title="직원 가입 인증번호">
        <ResourceView
          state={invites.state}
          onRetry={invites.reload}
          unavailable={<p className="adm-state">인증번호 발급 기능이 아직 없습니다.</p>}
        >
          {(rows) => (
            <>
              <div className="adm-inline-form">
                <label>
                  역할
                  <select
                    value={inviteRole}
                    onChange={(event) => setInviteRole(event.target.value as "staff" | "admin")}
                  >
                    <option value="staff">상담원</option>
                    <option value="admin">관리자</option>
                  </select>
                </label>
                <label>
                  부서
                  <select
                    value={inviteDept}
                    onChange={(event) => setInviteDept(event.target.value)}
                  >
                    {config.departments.map((dept) => (
                      <option key={dept}>{dept}</option>
                    ))}
                  </select>
                </label>
                <label>
                  유효기간
                  <select
                    value={inviteDays}
                    onChange={(event) => setInviteDays(Number(event.target.value))}
                  >
                    <option value={1}>1일</option>
                    <option value={7}>7일</option>
                    <option value={30}>30일</option>
                  </select>
                </label>
                <button
                  type="button"
                  className="adm-button adm-primary"
                  disabled={submit.pending}
                  onClick={() => void invite()}
                >
                  인증번호 만들기
                </button>
              </div>
              <table className="adm-table adm-table-compact" aria-label="인증번호">
                <thead>
                  <tr>
                    <th scope="col">번호</th>
                    <th scope="col">역할</th>
                    <th scope="col">부서</th>
                    <th scope="col">만료</th>
                    <th scope="col">사용</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.code}>
                      <th scope="row">
                        <code>{row.code}</code>
                      </th>
                      <td>{row.role === "admin" ? "관리자" : "상담원"}</td>
                      <td>{row.department}</td>
                      <td>{formatDateTime(row.expires_at)}</td>
                      <td>{row.used ? "사용함" : "사용 가능"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </ResourceView>
      </Panel>
    </>
  );
}
