// 부서 구조 (2026-11-23 결정: 실제 고객센터 조직) — 조직도 + 부서별 업무량·인원·평균 처리 시간
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { DEPT_SHORT } from "../format";
import type { Department, DeptCode } from "../types";
import { Badge, Panel } from "../ui";
import { useData } from "../useData";

function DeptCard({ d, onOpen }: { d: Department; onOpen: () => void }) {
  const isTeam = d.parent_code === "SUPPORT";
  return (
    <button
      type="button"
      className={`adm-dept dept-${d.code.toLowerCase()} ${isTeam ? "is-team" : ""}`}
      onClick={onOpen}
    >
      <header>
        <b>{d.name}</b>
        {d.agent_name && <Badge tone="accent">🤖 {d.agent_name}</Badge>}
      </header>
      <p className="adm-muted">{d.description}</p>
      <div className="adm-dept-stats">
        {isTeam ? (
          <>
            <span>
              <b>{d.open}</b> 처리 대기
            </span>
            <span>
              <b>{d.in_progress}</b> 처리 중
            </span>
            <span>
              <b>{d.done}</b> 완료
            </span>
            {d.urgent > 0 && (
              <span className="is-bad">
                <b>{d.urgent}</b> 긴급·높음
              </span>
            )}
          </>
        ) : (
          <span>
            <b>{d.live ?? 0}</b>{" "}
            {d.code === "INTAKE"
              ? "진행 중 상담"
              : d.code === "HANDOFF"
                ? "오늘 전달 요약"
                : "오늘 분류"}
          </span>
        )}
      </div>
      <footer>
        <span>
          👥{" "}
          {d.members.length
            ? d.members.map((m) => m.display_name.split(" ")[0]).join(", ")
            : "배정 직원 없음"}
        </span>
        {d.avg_hours !== null && <span>평균 처리 {d.avg_hours}시간</span>}
      </footer>
    </button>
  );
}

export function DepartmentsPage({ tick, go, onError }: PageProps) {
  const { data } = useData(() => api.get<Department[]>("/api/admin/departments"), [tick], onError);
  if (!data) return <p className="adm-muted">불러오는 중…</p>;
  const by = Object.fromEntries(data.map((d) => [d.code, d])) as Record<DeptCode, Department>;
  const teams = data.filter((d) => d.parent_code === "SUPPORT");
  const open = () => go("issues");
  return (
    <div className="adm-stack">
      <Panel
        title="고객센터 조직도"
        action={
          <span className="adm-muted">손님 → 접수 → 전달 → 업무 보조가 분류해 4개 팀으로 배정</span>
        }
      >
        <div className="adm-org">
          <div className="adm-org-row">
            <div className="adm-org-customer">
              🧑 손님
              <br />
              <small>음성·채팅 상담</small>
            </div>
          </div>
          <div className="adm-org-arrow">↓</div>
          <div className="adm-org-row is-flow">
            {(["INTAKE", "HANDOFF", "SUPPORT"] as DeptCode[]).map((code, i) => (
              <div key={code} className="adm-org-step">
                {by[code] && <DeptCard d={by[code]} onOpen={open} />}
                {i < 2 && <span className="adm-org-next">→</span>}
              </div>
            ))}
          </div>
          <div className="adm-org-arrow">↓ 분류 · 부서 배정</div>
          <div className="adm-org-row is-teams">
            {teams.map((d) => (
              <DeptCard key={d.code} d={d} onOpen={open} />
            ))}
          </div>
        </div>
      </Panel>
      <Panel title="부서별 업무량">
        <table className="adm-table">
          <thead>
            <tr>
              <th>부서</th>
              <th>상위</th>
              <th>일하는 AI</th>
              <th className="num">인원</th>
              <th className="num">대기</th>
              <th className="num">처리 중</th>
              <th className="num">완료</th>
              <th className="num">긴급·높음</th>
              <th className="num">평균 처리(시간)</th>
            </tr>
          </thead>
          <tbody>
            {data.map((d) => (
              <tr key={d.code}>
                <td>
                  <b>{d.name}</b>
                </td>
                <td>{d.parent_code ? DEPT_SHORT[d.parent_code] : "-"}</td>
                <td>{d.agent_name ?? "-"}</td>
                <td className="num">{d.members.length}</td>
                <td className="num">{d.parent_code ? d.open : "-"}</td>
                <td className="num">{d.parent_code ? d.in_progress : "-"}</td>
                <td className="num">{d.parent_code ? d.done : "-"}</td>
                <td className="num">{d.parent_code ? d.urgent : "-"}</td>
                <td className="num">{d.avg_hours ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="adm-muted adm-note">
          직원 소속 부서는 직원 관리에서, 이슈의 부서 이관은 칸반 카드에서 관리자가 바꿉니다.
        </p>
      </Panel>
    </div>
  );
}
