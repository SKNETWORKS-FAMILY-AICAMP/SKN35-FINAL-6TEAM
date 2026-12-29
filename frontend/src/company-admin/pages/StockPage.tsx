import { Say } from "../ui";
import { useState } from "react";
import { StockList } from "../../features/pc-consult/seller/StockWorkspace";
import type { PageProps } from "../AdminApp";
import { decideInCenter } from "../history";
import { adminMode, adminStorefront } from "../api";
import { Chip, Seg } from "../components/v2";
import { CATEGORY_LABEL, when } from "../format";
import { ledger, levelWidth, orderQty, stockState, type LedgerStock } from "../ledger";
import { useData } from "../useData";
import { FurnitureDataPage } from "./FurnitureDataPage";

type Filter = "ALL" | "SHORT" | "WAIT" | "OK";
const category = (key: string | null) => (key ? (CATEGORY_LABEL[key] ?? key) : "분류 없음");
const matches = (item: LedgerStock, filter: Filter) => {
  const state = stockState(item).key;
  return (
    filter === "ALL" ||
    (filter === "WAIT" ? state === "WAIT" : filter === "SHORT" ? state !== "OK" : state === "OK")
  );
};

function Detail({
  item,
  go,
  tick,
  onError,
}: { item: LedgerStock } & Pick<PageProps, "go" | "tick" | "onError">) {
  const moves = useData(() => ledger.moves(item.part_id), [item.part_id, tick], onError);
  const orders = useData(() => ledger.orders(), [tick], onError);
  const state = stockState(item);
  const gap = item.safety_stock - item.on_hand;
  const order = (orders.data ?? []).find((o) => o.lines.some((l) => l.part_id === item.part_id));
  const rows = [...(moves.data ?? [])].reverse();
  return (
    <>
      <h2>
        {item.name} <Chip tone={state.tone}>{state.text}</Chip>
      </h2>
      <div className="stnum">
        <p>
          현재고<b>{item.on_hand}개</b>
        </p>
        <p>
          안전재고<b>{item.safety_stock}개</b>
        </p>
        <p>
          {gap > 0 ? "모자란 수량" : "여유 수량"}
          <b>{Math.abs(gap)}개</b>
        </p>
      </div>
      {state.key !== "OK" && (
        <div className="stpo">
          <p>
            <b>발주 {orderQty(item)}개</b> = 발주 단위 {item.order_qty}개와 부족분 {gap}개 중 큰 값
            <br />
            <small>
              <Say>
                {item.po_status === "DRAFT"
                  ? "관리자의 승인을 기다립니다. 같은 부품의 발주 초안은 겹쳐 만들지 않습니다."
                  : item.po_status === "CONFIRMED"
                    ? "발주를 확정했습니다. 외부 발송과 입고 처리 기능이 없어 재고는 그대로입니다."
                    : item.po_status === "REJECTED"
                      ? "초안을 반려했습니다. 이미 반영한 판매 차감은 그대로입니다."
                      : "이 부품의 발주서는 아직 없습니다. 결제 견적 처리에서 부족이 확인되면 초안이 만들어집니다."}
              </Say>
            </small>
          </p>
          {order && (
            <span className="stbtns">
              <button
                type="button"
                className="act"
                onClick={() =>
                  order.status === "DRAFT"
                    ? decideInCenter(go, `po:${order.run_id}`)
                    : go("approve", `?key=po:${order.run_id}`)
                }
              >
                {order.status === "DRAFT" ? "센터장에서 결정하기" : "처리 이력에서 보기"}
              </button>
              <button
                type="button"
                className="act"
                onClick={() => go("orders", `?run=${order.run_id}`)}
              >
                발주서 보기
              </button>
            </span>
          )}
        </div>
      )}
      <h3>재고 변동 기록</h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>이유 · 근거</th>
              <th className="r">증감</th>
              <th className="r">남은 수량</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.move_id}>
                <td>
                  {m.reason}
                  <small>
                    {when(m.created_at)} ·{" "}
                    {m.quote_id !== null ? (
                      <button
                        type="button"
                        className="lnk"
                        onClick={() => go("quotes", `?quote=${m.quote_id}`)}
                      >
                        견적 {m.quote_id}번
                      </button>
                    ) : (
                      m.source_ref
                    )}
                  </small>
                </td>
                <td className={`r${m.delta < 0 ? " minus" : ""}`}>
                  {m.delta > 0 ? "+" : ""}
                  {m.delta}
                </td>
                <td className="r">
                  <b>{m.balance}</b>
                </td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={3} className="empty">
                  {moves.data ? "변동 기록이 없습니다." : "불러오는 중…"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function StockPage(props: PageProps) {
  // 견적과 발주서에서 넘어온 부품 링크는 해당 거래의 변동 기록을 연다.
  const [tab, setTab] = useState<"parts" | "ledger">(() =>
    new URLSearchParams(window.location.search).has("part") ? "ledger" : "parts",
  );
  const showParts = adminMode === "team";
  const furniture = adminStorefront === "interior";

  return (
    <div className="adm-stack is-tight">
      <div className="v17 v2">
        <div className="cshead">
          <h1>재고 현황</h1>
          {showParts && (
            <Seg<"parts" | "ledger">
              label="재고 조회 기준"
              options={[
                ["parts", furniture ? "가구 재고" : "부품 재고"],
                ["ledger", furniture ? "상품 정보" : "발주·변동 기록"],
              ]}
              value={tab}
              onPick={setTab}
            />
          )}
        </div>
        {showParts && tab === "parts" && (
          <p className="stnote">
            <Say>
              여기서 저장한 수량은 판매점의 실제 재고를 바꿉니다. 고객 상담에도 바로 쓰입니다.
            </Say>
          </p>
        )}
      </div>
      {showParts && tab === "parts" ? (
        <div className="stock-workspace">
          <StockList domain={adminStorefront} disabled={false} onAccessLost={props.onAccessLost} />
        </div>
      ) : furniture ? (
        <FurnitureDataPage kind="catalog" {...props} />
      ) : (
        <StockLedger {...props} />
      )}
    </div>
  );
}

function StockLedger({ tick, go, onError }: PageProps) {
  const [filter, setFilter] = useState<Filter>("ALL");
  const [cat, setCat] = useState("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("part")) || null,
  );
  const { data } = useData(() => ledger.stock(), [tick], onError);
  const all = data ?? [];
  const text = query.trim().toLowerCase();
  const rows = all
    .filter(
      (p) =>
        matches(p, filter) &&
        (!cat || p.category === cat) &&
        (!text || p.name.toLowerCase().includes(text)),
    )
    .sort(
      (a, b) => a.on_hand - a.safety_stock - (b.on_hand - b.safety_stock) || a.part_id - b.part_id,
    );
  const current = rows.find((p) => p.part_id === selected) ?? rows[0] ?? null;
  const max = Math.max(10, ...all.map((p) => p.on_hand));
  const cats = [...new Set(all.map((p) => p.category).filter((c): c is string => Boolean(c)))];

  return (
    <div className="v17 v2">
      <div id="view-stock" className="view">
        <div className="cshead">
          <Seg<Filter>
            label="재고 상태"
            value={filter}
            onPick={setFilter}
            options={(["ALL", "SHORT", "WAIT", "OK"] as Filter[]).map(
              (k) =>
                [
                  k,
                  `${{ ALL: "전체", SHORT: "부족", WAIT: "발주 승인 대기", OK: "정상" }[k]} ${all.filter((p) => matches(p, k)).length}`,
                ] as [Filter, string],
            )}
          />
          <select value={cat} onChange={(e) => setCat(e.target.value)} aria-label="분류">
            <option value="">모든 분류</option>
            {cats.map((c) => (
              <option key={c} value={c}>
                {category(c)}
              </option>
            ))}
          </select>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="부품 이름 검색"
            aria-label="부품 이름 검색"
          />
        </div>
        <p className="stnote">
          <Say>
            어드민에서 처리한 재고 변동을 합산한 수량입니다. 부품 DB의 재고와 다를 수 있습니다.
          </Say>
        </p>
        <div className="st">
          <section className="box">
            <div className="scroll">
              <table className="sttable">
                <thead>
                  <tr>
                    <th>부품</th>
                    <th className="r">현재고</th>
                    <th className="r">안전재고</th>
                    <th className="r">발주 단위</th>
                    <th>상태</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => {
                    const state = stockState(p);
                    return (
                      <tr key={p.part_id} className={p.part_id === current?.part_id ? "cur" : ""}>
                        <td>
                          <button
                            type="button"
                            aria-current={p.part_id === current?.part_id}
                            onClick={() => setSelected(p.part_id)}
                          >
                            <b>{p.name}</b>
                            <small>{category(p.category)}</small>
                          </button>
                        </td>
                        <td className="r">
                          <b>{p.on_hand}</b>
                          <span
                            className={`lv${p.on_hand < p.safety_stock ? " low" : ""}`}
                            aria-hidden="true"
                          >
                            <i style={{ width: `${levelWidth(p.on_hand, max)}%` }} />
                            <u style={{ left: `${levelWidth(p.safety_stock, max)}%` }} />
                          </span>
                        </td>
                        <td className="r">{p.safety_stock}</td>
                        <td className="r">{p.order_qty}</td>
                        <td>
                          <Chip tone={state.tone}>{state.text}</Chip>
                        </td>
                      </tr>
                    );
                  })}
                  {!rows.length && (
                    <tr>
                      <td colSpan={5} className="empty">
                        {data
                          ? all.length
                            ? "조건에 맞는 부품이 없습니다."
                            : "재고에 등록된 부품이 없습니다. 결제 견적을 처리하면 부품이 등록됩니다."
                          : "불러오는 중…"}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section className="box" id="stDetail" aria-live="polite">
            {current ? (
              <Detail key={current.part_id} item={current} go={go} tick={tick} onError={onError} />
            ) : (
              <p className="empty">왼쪽에서 부품을 고르세요.</p>
            )}
          </section>
        </div>
        <p className="foot">
          부품·수량·견적 번호는 이 어드민의 재고 기록에서 읽은 값입니다 · 기록은 지우지 않고,
          바로잡을 때는 반대 줄을 더합니다
        </p>
      </div>
    </div>
  );
}
