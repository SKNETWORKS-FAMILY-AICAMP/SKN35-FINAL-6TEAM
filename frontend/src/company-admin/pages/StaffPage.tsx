// AI·사람 직원(시안 v17, 관리자): AI 담당 설명 · 사람 직원(변경은 확인 후) · 기업 인증번호
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { AI_ROLES, WAY_LABEL } from "../aiRoles";
import { api } from "../api";
import { Chip, Seg } from "../components/v2";
import { DEPT_SHORT, when } from "../format";
import type { DeptCode, Role, StaffList } from "../types";
import { useData } from "../useData";

type Tab = "ai" | "people";
type Field = "role" | "department" | "status";
type Member = StaffList["members"][number];
const DEPTS: DeptCode[] = ["CENTER", "CONSULT", "SALES", "STOCK", "DOCS"];
const CURRENT_DEPTS = Object.fromEntries(DEPTS.map((code) => [code, DEPT_SHORT[code]]));
const ROLE_LABEL: Record<string, string> = { ADMIN: "관리자", AGENT: "상담원" };
const ACTIVE_LABEL: Record<string, string> = { ACTIVE: "활성", INACTIVE: "비활성" };
const OPTIONS: Record<Field, Record<string, string>> = {
  role: ROLE_LABEL,
  department: CURRENT_DEPTS,
  status: ACTIVE_LABEL,
};
const FIELD_LABEL: Record<Field, string> = { role: "역할", department: "부서", status: "상태" };
const valueOf = (m: Member, f: Field) => (f === "department" ? (m.department_code ?? "") : m[f]);

function AiTab({ go }: Pick<PageProps, "go">) {
  const [id, setId] = useState(AI_ROLES[1].id);
  const role = AI_ROLES.find((r) => r.id === id) ?? AI_ROLES[0];
  return (
    <div className="emgrid">
      <section className="box slbox">
        <div className="slhead">
          <h2>담당 목록</h2>
        </div>
        <div className="slscroll">
          <table className="sltable emtable">
            <thead>
              <tr>
                <th>담당</th>
                <th>하는 일</th>
                <th>방식</th>
                <th>구현</th>
              </tr>
            </thead>
            <tbody>
              {AI_ROLES.map((r) => (
                <tr key={r.id} className={r.id === id ? "sel" : ""}>
                  <td>
                    <button
                      type="button"
                      className="lnk"
                      aria-pressed={r.id === id}
                      onClick={() => setId(r.id)}
                    >
                      {r.name}
                    </button>
                  </td>
                  <td className="wrap">{r.job}</td>
                  <td>
                    <Chip tone={WAY_LABEL[r.way][1]}>{WAY_LABEL[r.way][0]}</Chip>
                  </td>
                  <td>
                    {r.code ? (
                      <Chip tone="green">코드 있음</Chip>
                    ) : (
                      <Chip tone="amber">설계만</Chip>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="box slbox">
        <div className="slhead">
          <h2>{role.name}</h2>
          {role.link && (
            <button type="button" className="act" onClick={() => go(role.link![1])}>
              {role.link[0]}
            </button>
          )}
        </div>
        <dl className="emdl">
          {[
            ["받는 것", role.input],
            ["내놓는 것", role.output],
            ["사람이 확인하는 곳", role.human],
            ["실패하면", role.fail],
          ].map(([k, v]) => (
            <div key={k} style={{ display: "contents" }}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        {role.memo && <p className="slsub">{role.memo}</p>}
      </section>
    </div>
  );
}

function PeopleTab({
  staff,
  data,
  setData,
  go,
  toast,
  onError,
}: Pick<PageProps, "staff" | "go" | "toast" | "onError"> & {
  data: StaffList;
  setData: (d: StaffList) => void;
}) {
  const [ask, setAsk] = useState<{ member: Member; field: Field; value: string } | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [invite, setInvite] = useState<{ role: Role; department: DeptCode; days: number }>({
    role: "AGENT",
    department: "CONSULT",
    days: 7,
  });
  const name = (field: Field, value: string) => OPTIONS[field][value] ?? "-";

  async function confirm() {
    if (!ask) return;
    const { member, field, value } = ask;
    try {
      setData(await api.patch<StaffList>(`/api/admin/staff/${member.user_id}`, { [field]: value }));
      setLog((list) => [
        `${member.display_name} ${FIELD_LABEL[field]}: ${name(field, valueOf(member, field))} → ${name(field, value)}`,
        ...list,
      ]);
      toast("직원 정보를 바꿨습니다.");
    } catch (e) {
      onError(e);
    }
    setAsk(null);
  }
  async function issue(event: FormEvent) {
    event.preventDefault();
    try {
      const next = await api.post<StaffList>("/api/admin/invite-codes", invite);
      setData(next);
      if (next.reused_code) {
        toast(`아직 쓰지 않은 번호가 있습니다: ${next.reused_code}`);
        return;
      }
      setLog((list) => [
        `인증번호 발급: ${ROLE_LABEL[invite.role]} · ${DEPT_SHORT[invite.department]} · ${invite.days}일`,
        ...list,
      ]);
      toast("인증번호를 만들었습니다.");
    } catch (e) {
      onError(e);
    }
  }
  const select = (m: Member, field: Field, disabled = false) => (
    <select
      value={valueOf(m, field)}
      disabled={disabled}
      aria-label={`${m.display_name} ${FIELD_LABEL[field]}`}
      onChange={(e) => setAsk({ member: m, field, value: e.target.value })}
    >
      {field === "department" && !m.department_code && <option value="">-</option>}
      {Object.entries(OPTIONS[field]).map(([key, label]) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </select>
  );

  return (
    <>
      <section className="box slbox">
        <div className="slhead">
          <h2>직원 {data.members.length}명</h2>
        </div>
        {ask && (
          <div className="emask" role="alertdialog" aria-label="직원 정보 변경 확인">
            <b>
              {ask.member.display_name} · {FIELD_LABEL[ask.field]}:{" "}
              {name(ask.field, valueOf(ask.member, ask.field))} → {name(ask.field, ask.value)},
              바꿀까요?
            </b>
            {ask.field === "status" && ask.value === "INACTIVE" && (
              <p>
                이 직원의 로그인이 바로 끊깁니다.
                {ask.member.open_tickets
                  ? ` 맡은 열린 이슈 ${ask.member.open_tickets}건의 담당은 그대로 남으니 상담·이슈에서 다시 배정해 주세요.`
                  : ""}
              </p>
            )}
            <div>
              <button type="button" className="act go" onClick={confirm}>
                바꾸기
              </button>{" "}
              <button type="button" className="act" onClick={() => setAsk(null)}>
                취소
              </button>
            </div>
          </div>
        )}
        <div className="slscroll">
          <table className="sltable emtable">
            <thead>
              <tr>
                <th>이름</th>
                <th>아이디</th>
                <th>역할</th>
                <th>부서</th>
                <th>상태</th>
                <th className="r">맡은 이슈</th>
                <th className="r">완료</th>
                <th>가입</th>
              </tr>
            </thead>
            <tbody>
              {data.members.map((m) => {
                const self = m.user_id === staff.user_id;
                return (
                  <tr key={m.user_id}>
                    <td>
                      <b>{m.display_name}</b> {self && <Chip tone="blue">나</Chip>}
                    </td>
                    <td>{m.login_id}</td>
                    <td>{select(m, "role", self)}</td>
                    <td>{select(m, "department")}</td>
                    <td>{select(m, "status", self)}</td>
                    <td className="r">{m.open_tickets}</td>
                    <td className="r">{m.done_tickets}</td>
                    <td>{when(m.created_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="slsub">
          자기 자신의 관리자 권한과 활성 상태는 바꿀 수 없습니다. 직원 삭제 기능은 없습니다.{" "}
          <button type="button" className="lnk" onClick={() => go("issues")}>
            상담·이슈 보기
          </button>
        </p>
      </section>
      <div className="emgrid">
        <section className="box slbox">
          <div className="slhead">
            <h2>기업 인증번호 (직원 가입용)</h2>
          </div>
          <form className="work emform" onSubmit={issue}>
            <label>
              역할
              <select
                value={invite.role}
                onChange={(e) => setInvite({ ...invite, role: e.target.value as Role })}
              >
                {Object.entries(ROLE_LABEL).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              부서
              <select
                value={invite.department}
                onChange={(e) => setInvite({ ...invite, department: e.target.value as DeptCode })}
              >
                {DEPTS.map((d) => (
                  <option key={d} value={d}>
                    {DEPT_SHORT[d]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              유효 기간
              <select
                value={invite.days}
                onChange={(e) => setInvite({ ...invite, days: Number(e.target.value) })}
              >
                <option value={1}>1일</option>
                <option value={7}>7일</option>
                <option value={30}>30일</option>
              </select>
            </label>
            <button type="submit" className="act go">
              인증번호 만들기
            </button>
          </form>
          <div className="slscroll">
            <table className="sltable emtable">
              <thead>
                <tr>
                  <th>인증번호</th>
                  <th>역할</th>
                  <th>부서</th>
                  <th>만료</th>
                  <th>사용</th>
                </tr>
              </thead>
              <tbody>
                {data.invite_codes.map((c) => (
                  <tr key={c.code}>
                    <td>
                      <code>{c.code}</code>
                    </td>
                    <td>{ROLE_LABEL[c.role]}</td>
                    <td>{c.department_name ?? "-"}</td>
                    <td>{c.expires_at ? when(c.expires_at) : "없음(시연 고정값)"}</td>
                    <td>
                      {c.used_at ? (
                        `${c.used_by_name ?? ""} 사용`
                      ) : (
                        <Chip tone="green">사용 가능</Chip>
                      )}
                    </td>
                  </tr>
                ))}
                {!data.invite_codes.length && (
                  <tr>
                    <td colSpan={5}>발급한 인증번호가 없습니다.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
        <section className="box slbox">
          <div className="slhead">
            <h2>변경 기록 (이번에 연 화면)</h2>
          </div>
          {log.length ? (
            <ul className="hist">
              {log.map((text, i) => (
                <li key={`${i}-${text}`}>{text}</li>
              ))}
            </ul>
          ) : (
            <p className="slsub">아직 바꾼 것이 없습니다.</p>
          )}
        </section>
      </div>
    </>
  );
}

export function StaffPage({ staff, tick, go, toast, onError }: PageProps) {
  const [tab, setTab] = useState<Tab>("people");
  const { data, setData } = useData(() => api.get<StaffList>("/api/admin/staff"), [tick], onError);
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>AI·사람 직원</h1>
        <Seg<Tab>
          label="구분"
          value={tab}
          onPick={setTab}
          options={[
            ["ai", `AI 담당 ${AI_ROLES.length}`],
            ["people", `사람 직원 ${data?.members.length ?? ""}`],
          ]}
        />
      </div>
      <p className="stnote">
        {tab === "ai"
          ? "5역할별로 구현된 기능과 남은 기능을 정리했습니다. 현재 외부 AI는 기본으로 꺼져 있으며, 각 역할은 규칙 코드와 도구를 함께 사용합니다."
          : "직원 목록·변경·인증번호 발급은 관리자 전용입니다. 담당 부서는 확정된 5역할로 배정합니다."}
      </p>
      {tab === "ai" ? (
        <AiTab go={go} />
      ) : data ? (
        <PeopleTab
          staff={staff}
          data={data}
          setData={setData}
          go={go}
          toast={toast}
          onError={onError}
        />
      ) : (
        <p className="empty">불러오는 중…</p>
      )}
    </div>
  );
}
