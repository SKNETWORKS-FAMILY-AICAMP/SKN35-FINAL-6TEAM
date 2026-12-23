// AI 에이전트(5역할 실행기 연결): 승인 대기 · 역할별 질문 · 시연 사건 · 고객 정지 상태
// 서버: /api/admin/agent (backend/app/admin/agent_api.py). 외부 AI 호출은 없다.
import { useState, type FormEvent } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip } from "../components/v2";
import { when } from "../format";
import { useData } from "../useData";

interface Pending {
  approval_id: number;
  action: string;
  status: string;
  task_id: number;
  role: string;
  kind: string;
  created_at: string;
  payload: Record<string, unknown>;
}

interface Overview {
  storefront: string;
  company_id: number;
  backend: "sqlite" | "mysql";
  demo_allowed: boolean;
  can_approve: boolean;
  briefing: {
    text: string;
    pending_approvals: number;
    by_role: Record<string, Record<string, number>>;
  };
  pending: Pending[];
}

interface CustomerState {
  customer_ref: string;
  restriction: { level: string; blocked: boolean; until_at?: string | null };
  sanction: { warnings: number; temporary_count: number; current_level: string } | null;
  history: { action: string; actor: string; at: string }[];
}

const HISTORY_LABEL: Record<string, string> = {
  TEMPORARY_SUSPENSION_APPROVED: "일시 정지 승인",
  TEMPORARY_SUSPENSION_REJECTED: "정지 후보 반려",
  APPEAL_REVIEW_APPROVED: "재검토 승인(정지 해제)",
  APPEAL_REVIEW_REJECTED: "재검토 반려",
  REVERTED: "정지 되돌림",
};

const ACTION_LABEL: Record<string, string> = {
  TEMPORARY_SUSPENSION: "고객 일시 정지",
  APPEAL_REVIEW: "정지 재검토",
  PURCHASE_ORDER: "발주 초안",
  PAPER_VALUES: "서류 값 확인",
  DOCUMENT_REVIEW: "문서 승인",
  CLAIM_DECISION: "환불·반품 결정",
  NEW_PRODUCT_TARGET: "신상품 목표",
};

const ROLE_LABEL: Record<string, string> = {
  center: "센터장",
  consult: "상담·클레임",
  sales: "판매·고객관리",
  stock: "재고",
  docs: "서류·경영",
};

// 역할별로 지금 물을 수 있는 질문(bots.SellerBots.ask). 값은 한 칸만 받는다.
const QUESTIONS: { role: string; label: string; intent: string; arg?: [string, string] }[] = [
  { role: "center", label: "센터장 · 브리핑", intent: "briefing" },
  {
    role: "consult",
    label: "상담 · 고객 정지 상태",
    intent: "customer_status",
    arg: ["customer_ref", "고객 번호"],
  },
  { role: "sales", label: "판매 · 최근 7일 구매 요청", intent: "purchase_requests" },
  {
    role: "stock",
    label: "재고 · 팀 재고 수량",
    intent: "on_hand",
    arg: ["product_ref", "상품 번호"],
  },
  { role: "docs", label: "서류 · 근거 찾기", intent: "evidence", arg: ["query", "찾을 말"] },
];

function lastWeek(): Record<string, string> {
  const to = new Date();
  const from = new Date(to.getTime() - 7 * 24 * 3600 * 1000);
  return { from_at: from.toISOString(), to_at: to.toISOString() };
}

export function AgentPage({ staff, tick, toast, onError, refresh }: PageProps) {
  const [version, setVersion] = useState(0);
  const { data } = useData(
    () => api.get<Overview>("/api/admin/agent/overview"),
    [tick, version],
    onError,
  );
  const [minutes, setMinutes] = useState<Record<number, number>>({});
  const [askIndex, setAskIndex] = useState(0);
  const [askValue, setAskValue] = useState("demo-customer");
  const [answer, setAnswer] = useState<string>("");
  const [customerRef, setCustomerRef] = useState("demo-customer");
  const [customer, setCustomer] = useState<CustomerState | null>(null);
  const reload = () => {
    setVersion((v) => v + 1);
    refresh();
  };

  async function decide(item: Pending, approve: boolean) {
    const needsTime = approve && item.action === "TEMPORARY_SUSPENSION";
    const duration = minutes[item.approval_id];
    if (needsTime && !(duration > 0)) {
      toast("정지 시간을 분 단위로 입력해 주세요.", "warn");
      return;
    }
    try {
      await api.post(`/api/admin/agent/approvals/${item.approval_id}`, {
        approve,
        duration_minutes: needsTime ? duration : null,
      });
      toast(approve ? "승인했습니다." : "반려했습니다.");
      reload();
    } catch (e) {
      onError(e);
    }
  }

  async function ask(event: FormEvent) {
    event.preventDefault();
    const q = QUESTIONS[askIndex];
    const args: Record<string, string> = q.role === "sales" ? lastWeek() : {};
    if (q.arg) args[q.arg[0]] = askValue;
    try {
      const result = await api.post<unknown>("/api/admin/agent/ask", {
        role: q.role,
        intent: q.intent,
        arguments: args,
      });
      setAnswer(JSON.stringify(result, null, 2));
    } catch (e) {
      setAnswer("");
      onError(e);
    }
  }

  async function demo() {
    try {
      const result = await api.post<{ terminated_consultations: number }>(
        "/api/admin/agent/demo/profanity",
        { customer_ref: customerRef },
      );
      toast(`욕설 종료 상담 ${result.terminated_consultations}건째를 넣었습니다.`);
      reload();
    } catch (e) {
      onError(e);
    }
  }

  async function lookup(event?: FormEvent) {
    event?.preventDefault();
    try {
      setCustomer(
        await api.get<CustomerState>(
          `/api/admin/agent/customers/${encodeURIComponent(customerRef)}`,
        ),
      );
    } catch (e) {
      onError(e);
    }
  }

  async function revert() {
    try {
      await api.post(`/api/admin/agent/customers/${encodeURIComponent(customerRef)}/revert`);
      toast("정지를 되돌렸습니다.");
      await lookup();
    } catch (e) {
      onError(e);
    }
  }

  const q = QUESTIONS[askIndex];
  const admin = staff.role === "ADMIN";
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>AI 에이전트</h1>
        {data && (
          <Chip tone={data.backend === "mysql" ? "blue" : "gray"}>
            {data.backend === "mysql" ? "팀 DB" : "시연 DB"}
          </Chip>
        )}
      </div>
      <p className="stnote">
        5역할 실행기가 만든 승인 대기를 처리합니다. 이용 정지는 관리자가 시간을 정해 승인할 때만
        걸립니다(자동·영구 정지 없음). 외부 AI는 부르지 않습니다.
      </p>

      <section className="box slbox">
        <div className="slhead">
          <h2>승인 대기 {data?.pending.length ?? ""}건</h2>
        </div>
        {data ? (
          <div className="slscroll">
            <table className="sltable emtable">
              <thead>
                <tr>
                  <th>번호</th>
                  <th>할 일</th>
                  <th>역할</th>
                  <th>내용</th>
                  <th>생긴 때</th>
                  <th>처리</th>
                </tr>
              </thead>
              <tbody>
                {data.pending.map((item) => (
                  <tr key={item.approval_id}>
                    <td>{item.approval_id}</td>
                    <td>
                      <Chip tone={item.action === "TEMPORARY_SUSPENSION" ? "red" : "amber"}>
                        {ACTION_LABEL[item.action] ?? item.action}
                      </Chip>
                    </td>
                    <td>{ROLE_LABEL[item.role] ?? item.role}</td>
                    <td className="wrap">
                      {typeof item.payload.customer_ref === "string"
                        ? `고객 ${item.payload.customer_ref} · 욕설 종료 상담 ${String(item.payload.terminated_consultations ?? "-")}건`
                        : item.kind}
                    </td>
                    <td>{when(item.created_at)}</td>
                    <td>
                      {admin ? (
                        <>
                          {item.action === "TEMPORARY_SUSPENSION" && (
                            <input
                              type="number"
                              min={1}
                              placeholder="분"
                              aria-label={`${item.approval_id}번 정지 시간(분)`}
                              style={{ width: 72 }}
                              value={minutes[item.approval_id] ?? ""}
                              onChange={(e) =>
                                setMinutes({
                                  ...minutes,
                                  [item.approval_id]: Number(e.target.value),
                                })
                              }
                            />
                          )}{" "}
                          <button
                            type="button"
                            className="act go"
                            onClick={() => decide(item, true)}
                          >
                            승인
                          </button>{" "}
                          <button type="button" className="act" onClick={() => decide(item, false)}>
                            반려
                          </button>
                        </>
                      ) : (
                        "관리자만"
                      )}
                    </td>
                  </tr>
                ))}
                {!data.pending.length && (
                  <tr>
                    <td colSpan={6}>승인 대기가 없습니다.</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty">불러오는 중…</p>
        )}
        {data && <p className="slsub">{data.briefing.text}</p>}
      </section>

      {data && (
        <section className="box slbox">
          <div className="slhead">
            <h2>역할별 처리 건수</h2>
          </div>
          <div className="slscroll">
            <table className="sltable emtable">
              <thead>
                <tr>
                  <th>역할</th>
                  <th>끝남</th>
                  <th>승인 대기</th>
                  <th>그 밖</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.briefing.by_role).map(([role, counts]) => {
                  const done = counts.DONE ?? 0;
                  const waiting = counts.WAITING_APPROVAL ?? 0;
                  const total = Object.values(counts).reduce((a, b) => a + b, 0);
                  return (
                    <tr key={role}>
                      <td>{ROLE_LABEL[role] ?? role}</td>
                      <td>{done}</td>
                      <td>{waiting}</td>
                      <td>{total - done - waiting}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="slsub">
            어드민의 결제 견적과 끝난 상담을 1분에 한 번 읽어 역할에 넘깁니다(같은 건은 한 번만).
            재고는 바꾸지 않습니다.
          </p>
        </section>
      )}

      <div className="emgrid">
        <section className="box slbox">
          <div className="slhead">
            <h2>역할에 묻기</h2>
          </div>
          <form className="work emform" onSubmit={ask}>
            <label>
              질문
              <select value={askIndex} onChange={(e) => setAskIndex(Number(e.target.value))}>
                {QUESTIONS.map((item, i) => (
                  <option key={item.intent} value={i}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            {q.arg && (
              <label>
                {q.arg[1]}
                <input value={askValue} onChange={(e) => setAskValue(e.target.value)} />
              </label>
            )}
            <button type="submit" className="act go">
              묻기
            </button>
          </form>
          {answer ? (
            <pre className="slsub" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {answer}
            </pre>
          ) : (
            <p className="slsub">읽기 전용 답만 보여 줍니다. 실행하지 않습니다.</p>
          )}
        </section>

        <section className="box slbox">
          <div className="slhead">
            <h2>고객 정지 상태</h2>
          </div>
          <form className="work emform" onSubmit={lookup}>
            <label>
              고객 번호
              <input value={customerRef} onChange={(e) => setCustomerRef(e.target.value)} />
            </label>
            <button type="submit" className="act go">
              조회
            </button>
            {data?.demo_allowed && (
              <button type="button" className="act" onClick={demo}>
                시연: 욕설 종료 상담 1건 넣기
              </button>
            )}
          </form>
          {customer ? (
            <>
              <p className="slsub">
                {customer.restriction.blocked ? (
                  <Chip tone="red">정지 중</Chip>
                ) : (
                  <Chip tone="green">이용 가능</Chip>
                )}{" "}
                {customer.restriction.until_at &&
                  `${new Date(customer.restriction.until_at).toLocaleString("ko-KR")}까지 · `}
                이번 회차 욕설 종료 상담 {customer.sanction?.warnings ?? 0}건 · 정지{" "}
                {customer.sanction?.temporary_count ?? 0}회{" "}
                {admin && customer.restriction.blocked && (
                  <button type="button" className="lnk" onClick={revert}>
                    정지 되돌리기
                  </button>
                )}
              </p>
              {customer.history.length ? (
                <ul className="hist">
                  {customer.history.map((h, i) => (
                    <li key={`${i}-${h.at}`}>
                      {HISTORY_LABEL[h.action] ?? h.action} · {h.actor} <small>{when(h.at)}</small>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="slsub">이력이 없습니다.</p>
              )}
            </>
          ) : (
            <p className="slsub">
              {data && !data.demo_allowed
                ? "팀 모드에서는 시연 사건을 넣을 수 없습니다."
                : "시연 단추를 3번 누르면 정지 후보가 승인 대기에 뜹니다."}
            </p>
          )}
        </section>
      </div>
    </div>
  );
}
