// 고객 정보(시안 v17): 고객 목록 · 상세(차단 처리, 비속어·차단 기록, 결제 견적, 상담 이력)
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { api } from "../api";
import { Chip, Seg, type ChipTone } from "../components/v2";
import { CATEGORY_LABEL, when, won } from "../format";
import type { CustomerDetail, CustomerRow, FlagRow, Message } from "../types";
import { useData } from "../useData";

const FLAG_STATUS: Record<FlagRow["status"], [string, ChipTone]> = {
  OPEN: ["검토 대기", "red"],
  REQUESTED: ["차단 요청됨", "amber"],
  BLOCKED: ["차단 처리", "gray"],
  DISMISSED: ["해제", "green"],
};
type State = "ALL" | CustomerRow["status"];

function rowBadge(c: CustomerRow) {
  if (c.status === "BLOCKED") return <Chip tone="red">차단</Chip>;
  return c.flags ? <Chip tone="amber">감지 {c.flags}</Chip> : <Chip tone="green">정상</Chip>;
}

// '대화 보기'를 펼쳤을 때만 불러온다
function Talk({
  consultationId,
  name,
  onError,
}: {
  consultationId: number;
  name: string;
  onError: (e: unknown) => void;
}) {
  const [open, setOpen] = useState(false);
  const { data } = useData(
    () =>
      open
        ? api.get<Message[]>(`/api/admin/consultations/${consultationId}/messages`)
        : Promise.resolve(null),
    [consultationId, open],
    onError,
  );
  return (
    <details
      onToggle={(e) => {
        if (e.currentTarget.open) setOpen(true);
      }}
    >
      <summary>대화 보기</summary>
      <ol className="cutalk">
        {data ? (
          data.map((m) => (
            <li key={m.message_id}>
              <b>{m.role === "user" ? name : "AI 상담"}</b> {m.content}
              {m.flag_status ? " (비속어 가림)" : ""}
            </li>
          ))
        ) : (
          <li>불러오는 중…</li>
        )}
      </ol>
    </details>
  );
}

type DetailProps = { userId: number; onChanged: () => void } & Pick<
  PageProps,
  "staff" | "go" | "onError" | "toast"
>;

function Detail({ userId, staff, go, onError, toast, onChanged }: DetailProps) {
  const { data, setData, reload } = useData(
    () => api.get<CustomerDetail>(`/api/admin/customers/${userId}`),
    [userId],
    onError,
  );
  const [reason, setReason] = useState("");
  const [asking, setAsking] = useState<"block" | "unblock" | null>(null);
  const [message, setMessage] = useState("");
  if (!data) return <p className="empty">불러오는 중…</p>;
  const customer = data.customer;
  const blocked = customer.status === "BLOCKED";
  const isAdmin = staff.role === "ADMIN";
  const spent = data.quotes.reduce((sum, q) => sum + q.total_amount, 0);
  const pending = data.flags.some((f) => f.status === "OPEN" || f.status === "REQUESTED");

  async function run(task: () => Promise<void>, done: string) {
    try {
      await task();
      setMessage(done);
      toast(done);
      setAsking(null);
      setReason("");
      onChanged();
    } catch (e) {
      onError(e);
    }
  }
  const change = (kind: "block" | "unblock") =>
    run(
      async () =>
        setData(
          await api.post<CustomerDetail>(`/api/admin/customers/${userId}/${kind}`, { reason }),
        ),
      kind === "block" ? "차단했습니다." : "차단을 해제했습니다.",
    );
  const request = () =>
    run(async () => {
      await api.post(`/api/admin/customers/${userId}/block-request`, { reason });
      await reload();
    }, "관리자에게 차단 요청을 보냈습니다.");
  const dismiss = (flagId: number) =>
    run(async () => {
      await api.post(`/api/admin/abuse-flags/${flagId}/dismiss`);
      await reload();
    }, "감지 기록을 해제했습니다.");

  const reasonInput = (placeholder: string) => (
    <label className="cuwhy">
      사유
      <input
        value={reason}
        maxLength={300}
        onChange={(e) => setReason(e.target.value)}
        placeholder={placeholder}
      />
    </label>
  );
  let control;
  if (asking) {
    control = (
      <>
        <p>
          {asking === "block" ? (
            <>
              {customer.display_name}, 차단할까요? 사유: <b>{reason}</b>
            </>
          ) : (
            <>{customer.display_name}의 차단을 해제할까요?</>
          )}
        </p>
        <button
          type="button"
          className={`act ${asking === "block" ? "danger" : "go"}`}
          onClick={() => change(asking)}
        >
          {asking === "block" ? "차단 확정" : "해제 확정"}
        </button>
        <button type="button" className="act" onClick={() => setAsking(null)}>
          취소
        </button>
      </>
    );
  } else if (blocked) {
    control = (
      <>
        <p>
          <b>차단된 고객입니다.</b> 차단 해제는 관리자만 할 수 있습니다.
        </p>
        {isAdmin && (
          <button type="button" className="act" onClick={() => setAsking("unblock")}>
            차단 해제
          </button>
        )}
      </>
    );
  } else {
    control = (
      <>
        {pending && (
          <p>
            <b>검토를 기다리는 비속어 기록이 있습니다.</b>
          </p>
        )}
        {reasonInput(isAdmin ? "차단할 때 필수" : "요청 사유")}
        <button
          type="button"
          className="act danger"
          disabled={isAdmin && !reason.trim()}
          onClick={() => (isAdmin ? setAsking("block") : request())}
        >
          {isAdmin ? "차단" : "차단 요청"}
        </button>
      </>
    );
  }

  return (
    <>
      <div className="cstitle">
        <div>
          <h2>{customer.display_name}</h2>
          <p>
            ID {customer.login_id ?? customer.user_id} · 가입 {when(customer.created_at)}
          </p>
        </div>
        <div>
          {blocked ? (
            <Chip tone="red">차단</Chip>
          ) : pending ? (
            <Chip tone="amber">검토 대기</Chip>
          ) : (
            <Chip tone="green">정상</Chip>
          )}
        </div>
      </div>
      <dl className="cusum">
        <div>
          <dt>상담</dt>
          <dd>{data.consultations.length}건</dd>
        </div>
        <div>
          <dt>결제 견적</dt>
          <dd>{data.quotes.length}건</dd>
        </div>
        <div>
          <dt>누적 결제</dt>
          <dd>{won(spent)}</dd>
        </div>
      </dl>
      <div className="cuctl">
        {control}
        <p className="msg" role="status">
          {message}
        </p>
      </div>

      {(data.flags.length > 0 || data.blocks.length > 0) && (
        <>
          <h3 className="cuh">비속어·차단 기록</h3>
          <ul className="culist">
            {data.flags.map((f) => (
              <li key={f.flag_id}>
                <div>
                  <Chip tone={FLAG_STATUS[f.status][1]}>{FLAG_STATUS[f.status][0]}</Chip>{" "}
                  <span>“{f.matched_text}”</span>{" "}
                  {isAdmin && (f.status === "OPEN" || f.status === "REQUESTED") && (
                    <button type="button" className="lnk" onClick={() => dismiss(f.flag_id)}>
                      오탐 해제
                    </button>
                  )}
                </div>
                <small>
                  {when(f.created_at)} ·{" "}
                  {f.kind === "MANUAL" ? "직원이 남긴 기록" : "가림 처리한 문장"}
                  {f.requested_by_name ? ` · 요청: ${f.requested_by_name}` : ""}
                </small>
              </li>
            ))}
            {data.blocks.map((b) => (
              <li key={`b${b.block_id}`}>
                <div>
                  <Chip tone={b.unblocked_at ? "gray" : "red"}>
                    {b.unblocked_at ? "차단 해제됨" : "차단 중"}
                  </Chip>{" "}
                  <span>{b.reason}</span>
                </div>
                <small>
                  {when(b.blocked_at)} · {b.blocked_by_name}
                  {b.unblocked_at ? ` → ${when(b.unblocked_at)} ${b.unblocked_by_name} 해제` : ""}
                </small>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3 className="cuh">결제 견적 {data.quotes.length}</h3>
      {data.quotes.length ? (
        <ul className="culist">
          {data.quotes.map((q) => (
            <li key={q.quote_id}>
              <details>
                <summary>
                  <b>{typeof q.quote_id === "number" ? `견적 ${q.quote_id}번` : "결제 영수증"}</b>
                  <span>{won(q.total_amount)}</span>
                  <small>
                    {when(q.paid_at)} · 상품 {q.items.length}종
                  </small>
                </summary>
                <p className="culine">
                  {q.consultation_type === "FURNITURE"
                    ? "가구"
                    : q.consultation_type === "NEW_BUILD"
                      ? "신규 조립"
                      : "업그레이드"}{" "}
                  · {q.payment_reference}
                </p>
                <table className="sltable cuitems">
                  <tbody>
                    {q.items.map((item, i) => (
                      <tr key={i}>
                        <td>{CATEGORY_LABEL[item.category] ?? item.category}</td>
                        <td>{item.name}</td>
                        <td className="r">{item.quantity}개</td>
                        <td className="r">{won(item.unit_price)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
              {typeof q.quote_id === "number" && (
                <button
                  type="button"
                  className="lnk"
                  onClick={() => go("runs", `?quote=${q.quote_id}`)}
                >
                  처리 상태 보기
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="culine">결제한 견적이 없습니다.</p>
      )}

      <h3 className="cuh">상담 이력 {data.consultations.length}</h3>
      <ul className="culist">
        {data.consultations.map((c) => (
          <li key={c.consultation_id}>
            <div>
              <b>{c.purpose}</b>{" "}
              <Chip tone={c.status === "HANDED_OFF" ? "blue" : "gray"}>
                {c.status === "IN_PROGRESS"
                  ? "진행 중"
                  : c.status === "HANDED_OFF"
                    ? "사람 인계"
                    : "완료"}
              </Chip>{" "}
              <small>{when(c.started_at)}</small>
            </div>
            {c.customer_request && <p>“{c.customer_request}”</p>}
            {c.summary && <small>{c.summary}</small>}
            <Talk
              consultationId={c.consultation_id}
              name={customer.display_name}
              onError={onError}
            />
            {c.ticket_id && <small>이슈 #{c.ticket_id}</small>}
          </li>
        ))}
        {!data.consultations.length && <li>상담 이력이 없습니다.</li>}
      </ul>
    </>
  );
}

export function CustomersPage({ staff, tick, go, toast, onError }: PageProps) {
  const [q, setQ] = useState("");
  const [state, setState] = useState<State>("ALL");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  // 위쪽 검색이나 다른 화면에서 /admin/customers?customer=ID 로 들어온다
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("customer")) || null,
  );
  const { data, reload } = useData(
    () => api.get<CustomerRow[]>(`/api/admin/customers?q=${encodeURIComponent(q)}&status=`),
    [tick, q],
    onError,
  );
  const scope = (data ?? []).filter((c) => !flaggedOnly || c.flags > 0);
  const rows = scope.filter((c) => state === "ALL" || c.status === state);
  const current = selected ?? rows[0]?.user_id ?? null;
  const count = (k: State) => scope.filter((c) => k === "ALL" || c.status === k).length;

  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>고객 정보</h1>
        <Seg<State>
          label="고객 상태"
          value={state}
          onPick={(k) => {
            setState(k);
            setSelected(null);
          }}
          options={[
            ["ALL", `전체 ${count("ALL")}`],
            ["ACTIVE", `정상 ${count("ACTIVE")}`],
            ["BLOCKED", `차단 ${count("BLOCKED")}`],
          ]}
        />
        <label className="cuflag">
          <input
            type="checkbox"
            checked={flaggedOnly}
            onChange={(e) => {
              setFlaggedOnly(e.target.checked);
              setSelected(null);
            }}
          />{" "}
          비속어 기록 있는 고객
        </label>
        <input
          type="search"
          placeholder="이름·아이디 검색"
          aria-label="고객 검색"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setSelected(null);
          }}
        />
      </div>
      <div className="cu">
        <section className="box" aria-label="고객 목록">
          <table className="cutable">
            <thead>
              <tr>
                <th>고객</th>
                <th className="r c1">상담</th>
                <th className="r c1">결제</th>
                <th className="r">누적 결제</th>
                <th>상태</th>
                <th className="c2">최근 상담</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr
                  key={c.user_id}
                  data-n={c.user_id}
                  className={c.user_id === current ? "sel" : ""}
                  onClick={() => setSelected(c.user_id)}
                >
                  <td>
                    <button type="button" aria-current={c.user_id === current}>
                      <b>{c.display_name}</b>
                      <small>{c.login_id}</small>
                    </button>
                  </td>
                  <td className="r c1">{c.consultations}</td>
                  <td className="r c1">{c.quotes}</td>
                  <td className="r">{won(c.spent)}</td>
                  <td>{rowBadge(c)}</td>
                  <td className="c2">{when(c.last_seen)}</td>
                </tr>
              ))}
              {!rows.length && (
                <tr>
                  <td colSpan={6} className="empty">
                    {data ? "조건에 맞는 고객이 없습니다." : "불러오는 중…"}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
        <section className="box" aria-live="polite">
          {current !== null ? (
            <Detail
              key={current}
              userId={current}
              staff={staff}
              go={go}
              onError={onError}
              toast={toast}
              onChanged={reload}
            />
          ) : (
            <p className="empty">왼쪽에서 고객을 고르세요.</p>
          )}
        </section>
      </div>
    </div>
  );
}
