// 발주·입고(시안 v17): 발주서 보기 + 서류로 돌아가는 입고 작업함 + 서류함.
// 발주서는 보기 전용이고, 입고는 봇이 서류를 읽고 에이전트가 검수한 뒤 사람이 승인한다 (2026-12-30).
import { Say } from "../ui";
import { useState } from "react";
import type { PageProps } from "../AdminApp";
import { decideInCenter } from "../history";
import { api } from "../api";
import { OrdersBar } from "../components/AgentBar";
import { PaperSheet, type Paper } from "../components/PaperSheet";
import { ArchiveTab } from "./orders/ArchiveTab";
import { InboundTab } from "./orders/InboundTab";
import { PurchaseTab } from "./orders/PurchaseTab";
import { Chip, Seg } from "../components/v2";
import { deptText, PART, when, won } from "../format";
import { ledger, PO_STATUS, type LedgerOrder } from "../ledger";
import { readable, STEP_KIND, type RunDetail } from "../runData";
import { useData } from "../useData";

type Filter = "ALL" | "DRAFT" | "CONFIRMED" | "REJECTED";
const FILTERS: [Filter, string][] = [
  ["ALL", "전체"],
  ["DRAFT", "승인 대기"],
  ["CONFIRMED", "확정"],
  ["REJECTED", "반려"],
];

function Detail({
  order,
  go,
  tick,
  onError,
}: { order: LedgerOrder } & Pick<PageProps, "go" | "tick" | "onError">) {
  const run = useData(
    () => api.get<RunDetail>(`/api/admin/work/runs/${order.run_id}`),
    [order.run_id, tick],
    onError,
  );
  const [status, tone] = PO_STATUS[order.status] ?? [order.status, "gray" as const];
  const title =
    order.status === "CONFIRMED"
      ? "발주서"
      : order.status === "REJECTED"
        ? "발주서 초안 (반려됨)"
        : "발주서 초안";
  // 처리 이력은 사람이 읽을 수 있는 이유가 있는 단계만 (규칙 검사 줄은 실행 기록에서 본다)
  const history = (run.data?.steps ?? []).filter((s) => s.reason && s.kind !== "COLLECT");
  const decided = (run.data?.steps ?? []).filter(
    (s) => s.kind === "APPROVAL" && s.status !== "WAITING",
  );
  return (
    <>
      <div className="cstitle">
        <div>
          <h2>{order.file_name}</h2>
          <p>
            {order.version}판 · {when(order.created_at)} 작성
            {order.quote_id !== null ? ` · 견적 ${order.quote_id}번에서 시작` : ""}
          </p>
        </div>
        <div>
          <Chip tone={tone}>{status}</Chip>
        </div>
      </div>
      <div className="paper">
        <h3>
          {title}
          <small>빌드와이즈</small>
        </h3>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th className="r">{PART}ID</th>
                <th>{PART}명</th>
                <th className="r">수량</th>
                <th className="r">단가</th>
                <th className="r">합계</th>
                <th className="r">참고 판매가</th>
              </tr>
            </thead>
            <tbody>
              {order.lines.map((l) => (
                <tr key={l.part_id}>
                  <td className="r">{l.part_id}</td>
                  <td>{l.name}</td>
                  <td className="r">
                    <b>{l.quantity}</b>
                  </td>
                  <td className="r blank">{l.unit_price === null ? "빈칸" : won(l.unit_price)}</td>
                  <td className="r blank">{l.amount === null ? "빈칸" : won(l.amount)}</td>
                  <td className="r">{l.reference_price === null ? "-" : won(l.reference_price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="sub2">
          <Say>
            원가 자료가 없어 단가와 합계를 비웁니다. <b>참고 판매가는 원가가 아닙니다.</b>
          </Say>
        </p>
      </div>
      <div className="poinfo">
        <div>
          <h3>수량을 정한 방법</h3>
          {order.lines.map((l) => (
            <p key={l.part_id}>
              {l.name}: 발주 단위 {l.order_qty ?? "?"}개와 부족분(안전재고 {l.safety_stock ?? "?"} −
              판매 차감 뒤 재고) 중 큰 값 = <b>{l.quantity}개</b>
            </p>
          ))}
        </div>
        <div>
          <h3>처리 이력</h3>
          <ul className="hist">
            {history.map((s) => (
              <li key={s.step_id}>
                <small>
                  {when(s.created_at)} · {deptText(s.role)} · {STEP_KIND[s.kind] ?? s.kind}
                </small>
                {readable(s.reason)}
              </li>
            ))}
            {!history.length && <li>{run.data ? "기록이 없습니다." : "불러오는 중…"}</li>}
          </ul>
          {order.status !== "DRAFT" && decided.length > 0 && (
            <p className="sub2">
              결정: 관리자가 {order.status === "CONFIRMED" ? "승인" : "반려"}했습니다.
            </p>
          )}
        </div>
      </div>
      <div className="poacts">
        <button
          type="button"
          className={`act${order.status === "DRAFT" ? " go" : ""}`}
          onClick={() =>
            order.status === "DRAFT"
              ? decideInCenter(go, `po:${order.run_id}`)
              : go("approve", `?key=po:${order.run_id}`)
          }
        >
          {order.status === "DRAFT" ? "센터장에서 결정하기" : "처리 이력에서 보기"}
        </button>
        {order.lines.length === 1 && (
          <button
            type="button"
            className="act"
            onClick={() => go("stock", `?part=${order.lines[0].part_id}`)}
          >
            재고 보기
          </button>
        )}
        {order.quote_id !== null && (
          <button
            type="button"
            className="act"
            onClick={() => go("quotes", `?quote=${order.quote_id}`)}
          >
            견적 보기
          </button>
        )}
        <button type="button" className="act" disabled>
          파일 내려받기
        </button>
        <small>내려받기 기능은 아직 없습니다.</small>
      </div>
    </>
  );
}

function OrdersTab({ tick, go, onError }: PageProps) {
  const [filter, setFilter] = useState<Filter>("ALL");
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("run")) || null,
  );
  const { data } = useData(() => ledger.orders(), [tick], onError);
  const all = data ?? [];
  const rows = all.filter((o) => filter === "ALL" || o.status === filter);
  const current = rows.find((o) => o.run_id === selected) ?? rows[0] ?? null;

  return (
    <>
      <div id="view-po" className="view">
        <div className="cshead">
          <h2 className="cshead-sub">발주서</h2>
          <Seg<Filter>
            label="발주서 상태"
            value={filter}
            onPick={setFilter}
            options={FILTERS.map(
              ([k, n]) =>
                [k, `${n} ${all.filter((o) => k === "ALL" || o.status === k).length}`] as [
                  Filter,
                  string,
                ],
            )}
          />
        </div>
        <p className="stnote">
          <Say>
            여기는 재고가 안전재고보다 모자랄 때 <b>저절로 생긴 초안</b>입니다. 직접 만든 발주서는
            위 <b>발주 작업함</b>에 있습니다. 승인해도{" "}
            <b>외부로 보내지 않고 재고도 늘지 않습니다.</b>
          </Say>
        </p>
        <div className="po">
          <section className="box" aria-label="발주서 목록">
            <div>
              {rows.map((o) => {
                const [text, tone] = PO_STATUS[o.status] ?? [o.status, "gray" as const];
                return (
                  <button
                    key={o.output_id}
                    type="button"
                    className="csrow"
                    aria-current={o.output_id === current?.output_id}
                    onClick={() => setSelected(o.run_id)}
                  >
                    <span className="l1">
                      <Chip tone={tone}>{text}</Chip>
                      <small>{when(o.created_at)}</small>
                    </span>
                    <b>
                      {o.lines.map((l) => `${l.name} ${l.quantity}개`).join(", ") || "품목 없음"}
                    </b>
                    <span className="l2">
                      <small>
                        {o.file_name}
                        {o.quote_id !== null ? ` · 견적 ${o.quote_id}번` : ""}
                      </small>
                    </span>
                  </button>
                );
              })}
              {!rows.length && (
                <p className="empty">
                  <Say>
                    {data
                      ? filter === "ALL"
                        ? "만들어진 발주서가 없습니다. 재고가 안전재고보다 모자라면 초안이 만들어집니다."
                        : "이 상태의 발주서가 없습니다."
                      : "불러오는 중…"}
                  </Say>
                </p>
              )}
            </div>
          </section>
          <section className="box" aria-live="polite">
            {current ? (
              <Detail
                key={current.output_id}
                order={current}
                go={go}
                tick={tick}
                onError={onError}
              />
            ) : (
              <p className="empty">왼쪽에서 발주서를 고르세요.</p>
            )}
          </section>
        </div>
        <p className="foot">
          발주서·가격·견적 번호는 이 어드민의 업무 기록에서 읽은 값입니다 · 칸 구성은 만들어지는 CSV
          파일과 같습니다
        </p>
      </div>
    </>
  );
}

// ---------- 페이지 ----------

type Tab = "purchase" | "inbound" | "archive";

const TABS: [Tab, string][] = [
  ["purchase", "발주 작업함"],
  ["inbound", "입고 작업함"],
  ["archive", "서류함"],
];

export function OrdersPage(props: PageProps) {
  const [tab, setTab] = useState<Tab>("purchase");
  const [topic, setTopic] = useState<{ label: string; question: string } | null>(null);
  const [paper, setPaper] = useState<Paper | null>(null);
  return (
    <div className="v17 v2">
      <div className="cshead">
        <h1>발주·입고</h1>
        <Seg<Tab> label="보는 것" value={tab} onPick={setTab} options={TABS} />
      </div>
      {tab === "purchase" && (
        <>
          <PurchaseTab
            tick={props.tick}
            onError={props.onError}
            onAsk={setTopic}
            onPaper={setPaper}
          />
          {/* 재고가 모자랄 때 저절로 생긴 발주 초안은 같은 탭 아래에 둔다 */}
          <OrdersTab {...props} />
        </>
      )}
      {tab === "inbound" && (
        <InboundTab tick={props.tick} onError={props.onError} onAsk={setTopic} onPaper={setPaper} />
      )}
      {tab === "archive" && (
        <ArchiveTab tick={props.tick} onError={props.onError} onAsk={setTopic} />
      )}
      <OrdersBar
        tick={props.tick}
        toast={props.toast}
        onError={props.onError}
        topic={topic}
        onClearTopic={() => setTopic(null)}
      />
      {paper && <PaperSheet paper={paper} onClose={() => setPaper(null)} />}
    </div>
  );
}
