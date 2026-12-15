// 결제 견적(시안 v17): 견적 목록 · 견적 합계↔품목 합계 대조 · 품목 · 처리 과정.
// 견적은 팀 표(quotes·quote_items)를 읽기만 하고, 처리 상태는 업무 실행 기록에서 가져온다.
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { Chip, Seg } from "../components/v2";
import { CATEGORY_LABEL, when, won } from "../format";
import { kstDay } from "../homeData";
import {
  ledger,
  QUOTE_STATE,
  quoteKey,
  type LedgerQuote,
  type LedgerQuoteDetail,
  type QuoteKey,
} from "../ledger";
import { readable, STEP_RESULT, type Tone } from "../runData";
import { useData } from "../useData";

type Filter = "ALL" | "NONE" | "WAIT" | "HOLD" | "DONE" | "REJECT";
const FILTERS: [Filter, string][] = [
  ["ALL", "전체"],
  ["NONE", "처리 전"],
  ["WAIT", "승인 대기"],
  ["HOLD", "보류"],
  ["DONE", "완료"],
  ["REJECT", "반려"],
];
const inFilter = (q: LedgerQuote, f: Filter) => {
  const key: QuoteKey = quoteKey(q.run);
  return f === "ALL" || key === f || (f === "HOLD" && key === "FAIL");
};
const stepTone = (status: string): Tone => STEP_RESULT[status]?.[1] ?? "gray";
const stepText = (status: string) => STEP_RESULT[status]?.[0] ?? status;

function Detail({
  id,
  staff,
  go,
  tick,
  toast,
  onError,
}: { id: number } & Pick<PageProps, "staff" | "go" | "tick" | "toast" | "onError">) {
  const { data, reload } = useData<LedgerQuoteDetail>(() => ledger.quote(id), [id, tick], onError);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  if (!data || data.quote_id !== id) return <p className="empty">불러오는 중…</p>;
  const state = QUOTE_STATE[quoteKey(data.run)];
  const diff = data.total_amount - data.items_total;
  const isAdmin = staff.role === "ADMIN";
  const canRetry =
    data.run !== null && (data.run.status === "ESCALATED" || data.run.status === "FAILED");
  const waiting = data.outputs.find((o) => o.status === "DRAFT");
  const lastOutput = data.outputs[data.outputs.length - 1];

  async function retry() {
    setBusy(true);
    setMsg("");
    try {
      const done = await ledger.reprocess(id);
      setMsg(
        done.status === "ESCALATED"
          ? "다시 처리했지만 원인이 그대로라 보류로 남았습니다."
          : "다시 처리했습니다.",
      );
      toast("견적을 다시 처리했습니다.");
      await reload();
    } catch (error) {
      onError(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="cstitle">
        <div>
          <h2>견적 {data.quote_id}번</h2>
          <p>
            <button
              type="button"
              className="lnk"
              onClick={() => go("customers", `?customer=${data.user_id}`)}
            >
              {data.customer}
            </button>{" "}
            · 결제 {when(data.paid_at)}
          </p>
        </div>
        <div>
          <Chip tone={state[1]}>{state[0]}</Chip>
        </div>
      </div>
      <div className="stnum">
        <p>
          견적 합계<b>{won(data.total_amount)}</b>
        </p>
        <p>
          품목 합계<b>{won(data.items_total)}</b>
        </p>
        <p>
          대조 결과
          <b className={diff ? "minus" : "okay"}>{diff ? `${won(Math.abs(diff))} 다름` : "같음"}</b>
        </p>
      </div>
      <div className="scroll">
        <table className="qtitems">
          <thead>
            <tr>
              <th>품목</th>
              <th className="r">수량</th>
              <th className="r">단가</th>
              <th className="r">금액</th>
              <th>재고</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={`${i.part_id}`}>
                <td>
                  <button
                    type="button"
                    className="lnk"
                    onClick={() => go("stock", `?part=${i.part_id}`)}
                  >
                    {i.name}
                  </button>
                  <small>{i.category ? (CATEGORY_LABEL[i.category] ?? i.category) : ""}</small>
                </td>
                <td className="r">{i.quantity}</td>
                <td className="r">{won(i.unit_price)}</td>
                <td className="r">{won(i.quantity * i.unit_price)}</td>
                <td>
                  {i.stocked ? (
                    <Chip tone="green">차감함</Chip>
                  ) : (
                    <Chip tone="gray">차감 안 함</Chip>
                  )}
                </td>
              </tr>
            ))}
            {!data.items.length && (
              <tr>
                <td colSpan={5} className="empty">
                  품목이 없는 견적입니다.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <h3 className="qth">
        처리 과정{" "}
        {data.run && (
          <button
            type="button"
            className="lnk"
            onClick={() => go("runs", `?quote=${data.quote_id}`)}
          >
            실행 기록 보기
          </button>
        )}
      </h3>
      {data.steps.length ? (
        <ol className="steps qtsteps">
          {data.steps.map((s) => (
            <li key={s.seq}>
              <b>{s.role}</b>
              <span>{readable(s.reason) || "단계 완료"}</span>
              <Chip tone={stepTone(s.status)}>{stepText(s.status)}</Chip>
            </li>
          ))}
        </ol>
      ) : (
        <p className="slsub">
          아직 처리하지 않은 견적입니다. 고객이 결제해도 재고 처리는 자동으로 시작되지 않고, 실행
          API를 불러야 처리됩니다.
        </p>
      )}
      <div className="poacts">
        {canRetry && isAdmin && (
          <button type="button" className="act go" disabled={busy} onClick={retry}>
            {busy ? "처리 중…" : "다시 처리"}
          </button>
        )}
        {canRetry && isAdmin && (
          <small>
            견적 데이터를 바로잡은 뒤에 누르세요. 이 화면에서는 견적을 고칠 수 없습니다.
          </small>
        )}
        {canRetry && !isAdmin && <small>보류된 견적입니다. 다시 처리는 관리자가 합니다.</small>}
        {waiting && (
          <button
            type="button"
            className="act go"
            onClick={() => go("approve", `?key=po:${data.run?.run_id}`)}
          >
            승인함에서 결정하기
          </button>
        )}
        {lastOutput && (
          <button
            type="button"
            className="act"
            onClick={() => go("orders", `?run=${data.run?.run_id}`)}
          >
            발주서 보기
          </button>
        )}
        {!canRetry && !waiting && !lastOutput && data.run && <small>더 할 일이 없습니다.</small>}
        <p className="msg" role="status">
          {msg}
        </p>
      </div>
    </>
  );
}

export function QuotesPage({ staff, tick, go, toast, onError }: PageProps) {
  const [filter, setFilter] = useState<Filter>("ALL");
  const [day, setDay] = useState<"today" | "all">("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("quote")) || null,
  );
  const { data } = useData(() => ledger.quotes(), [tick], onError);
  const today = kstDay(new Date());
  const text = query.trim().toLowerCase();
  const scope = (data ?? []).filter(
    (q) =>
      (day === "all" || kstDay(q.paid_at) === today) &&
      (!text || `${q.quote_id} ${q.customer}`.toLowerCase().includes(text)),
  );
  const rows = scope.filter((q) => inFilter(q, filter));
  const current = rows.find((q) => q.quote_id === selected) ?? rows[0] ?? null;

  return (
    <div className="v17 v2">
      <div id="view-quote" className="view">
        <div className="cshead">
          <h1>결제 견적</h1>
          <Seg<Filter>
            label="처리 상태"
            value={filter}
            onPick={setFilter}
            options={FILTERS.map(
              ([k, n]) =>
                [k, `${n} ${scope.filter((q) => inFilter(q, k)).length}`] as [Filter, string],
            )}
          />
          <select
            value={day}
            onChange={(e) => setDay(e.target.value as "today" | "all")}
            aria-label="기간"
          >
            <option value="all">전체 기간</option>
            <option value="today">오늘</option>
          </select>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="견적 번호·고객 검색"
            aria-label="견적 번호·고객 검색"
          />
        </div>
        <p className="stnote">
          <b>고객이 결제를 확정해도 재고 처리는 아직 자동으로 시작되지 않습니다.</b> '처리 전'은
          결제만 되고 업무 실행이 없는 견적입니다. 견적 수정과 보류 종료 기능은 아직 없고, 목록은
          최근 200건입니다.
        </p>
        <div className="st qt">
          <section className="box">
            <div className="scroll">
              <table className="sttable qttable">
                <thead>
                  <tr>
                    <th>견적</th>
                    <th className="r">결제 금액</th>
                    <th>처리 상태</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((q) => {
                    const state = QUOTE_STATE[quoteKey(q.run)];
                    return (
                      <tr
                        key={q.quote_id}
                        className={q.quote_id === current?.quote_id ? "cur" : ""}
                      >
                        <td>
                          <button
                            type="button"
                            aria-current={q.quote_id === current?.quote_id}
                            onClick={() => setSelected(q.quote_id)}
                          >
                            <b>{q.quote_id}번</b>
                            <small>
                              {q.customer} · {when(q.paid_at)}
                            </small>
                          </button>
                        </td>
                        <td className="r">{won(q.total_amount)}</td>
                        <td>
                          <Chip tone={state[1]}>{state[0]}</Chip>
                        </td>
                      </tr>
                    );
                  })}
                  {!rows.length && (
                    <tr>
                      <td colSpan={3} className="empty">
                        {data ? "조건에 맞는 견적이 없습니다." : "불러오는 중…"}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section className="box" aria-live="polite">
            {current ? (
              <Detail
                key={current.quote_id}
                id={current.quote_id}
                staff={staff}
                go={go}
                tick={tick}
                toast={toast}
                onError={onError}
              />
            ) : (
              <p className="empty">왼쪽에서 견적을 고르세요.</p>
            )}
          </section>
        </div>
        <p className="foot">
          견적·고객·가격은 팀 표(quotes·quote_items)에서 읽은 값입니다 · 품목의 '차감함'은 재고 변동
          기록과 같습니다
        </p>
      </div>
    </div>
  );
}
