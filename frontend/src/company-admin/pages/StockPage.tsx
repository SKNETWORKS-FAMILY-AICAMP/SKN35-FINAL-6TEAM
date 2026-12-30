import { Say } from "../ui";
import { useState } from "react";
import { StockList } from "../../features/pc-consult/seller/StockWorkspace";
import type { PageProps } from "../AdminApp";
import { decideInCenter } from "../history";
import { adminMode, adminStorefront } from "../api";
import { AgentBar, More, type Topic } from "../components/AgentBar";
import { Chip, Seg, type ChipTone } from "../components/v2";
import { CATEGORY_LABEL, PART, shortWon, when, won } from "../format";
import {
  ledger,
  levelWidth,
  orderQty,
  stockState,
  type LedgerOrder,
  type LedgerStock,
} from "../ledger";
import { useData } from "../useData";
import { FurnitureDataPage } from "./FurnitureDataPage";

/**
 * 상품 관리 화면에서 쓰는 재고 구분 (2026-12-30 사용자 요청).
 * 다른 화면이 함께 쓰는 stockState 는 그대로 두고, 이 화면에서만 쓸 눈금을 따로 둔다.
 */
type Mark = "OK" | "SOON" | "SHORT" | "WAIT" | "PAUSED" | "NEW";
/** 부족 임박으로 볼 범위: 안전재고의 몇 배까지인가 */
const SOON_RATIO = 2;
const MARKS: [Mark, string][] = [
  ["NEW", "미등록"],
  ["OK", "정상"],
  ["SOON", "부족 임박"],
  ["SHORT", "재고 부족"],
  ["WAIT", "발주 승인 대기"],
  ["PAUSED", "판매 중지"],
];
const MARK_CHIP: Record<Mark, { text: string; tone: ChipTone }> = {
  OK: { text: "정상", tone: "green" },
  SOON: { text: "부족 임박", tone: "amber" },
  SHORT: { text: "재고 부족", tone: "red" },
  WAIT: { text: "발주 승인 대기", tone: "blue" },
  PAUSED: { text: "판매 중지", tone: "gray" },
  NEW: { text: "미등록", tone: "gray" },
};
/**
 * 부족 임박 = 안전재고는 넘겼지만 그 두 배 아래 (2026-12-30 사용자 지시로 넓힘).
 * 미리 넉넉히 걸러 두어야 재고 부족으로 떨어지기 전에 발주할 수 있다.
 */
function markOf(item: LedgerStock): Mark {
  if (item.paused) return "PAUSED";
  // 안전재고·발주 단위를 아직 정하지 않은 상품. 부족 여부를 판단할 수 없다.
  if (item.safety_stock === 0 && item.order_qty === 0) return "NEW";
  if (item.on_hand < item.safety_stock) {
    return stockState(item).key === "WAIT" ? "WAIT" : "SHORT";
  }
  return item.safety_stock > 0 && item.on_hand < item.safety_stock * SOON_RATIO ? "SOON" : "OK";
}

/** 줄 세우는 기준 */
type Order = "low" | "name" | "price" | "value";
const ORDERS: [Order, string][] = [
  ["low", "재고 부족순"],
  ["price", "판매가 높은순"],
  ["value", "재고자산 많은순"],
  ["name", "상품명순"],
];
const category = (key: string | null) => (key ? (CATEGORY_LABEL[key] ?? key) : "분류 없음");
/** 재고자산 = 판매가 × 현재고. 매입가 자료가 없어 판매가로 셈한다. */
const assetOf = (p: LedgerStock) => (p.current_price ?? 0) * Math.max(0, p.on_hand);

/**
 * 상품 사진. 팀 parts 표의 image_url 을 그대로 쓴다 (2026-12-30).
 *
 * referrerPolicy 를 no-referrer 로 두는 까닭: 부품 사진을 올려 둔 곳이 다른 사이트에서 건
 * 요청을 막는다. Referer 를 빼면 내려받을 수 있다(없으면 사진이 0×0 으로 와 빈 칸이 된다).
 * 팀 자료에 '사진 없음' 그림이 들어 있는 상품도 있어, 그것도 대체 자리로 바꾼다.
 */
function PartPhoto({ item, big = false }: { item: LedgerStock; big?: boolean }) {
  const [failed, setFailed] = useState(false);
  const url = item.image_url ?? "";
  const size = big ? " is-big" : "";
  if (!url || url.includes("no-image") || failed) {
    return (
      <span className={`pmphoto pmphoto-none${size}`} aria-hidden="true">
        {category(item.category).slice(0, 2)}
      </span>
    );
  }
  return (
    <img
      className={`pmphoto${size}`}
      src={url}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  );
}

/** 분류별 재고자산 띠에 쓰는 색. 어드민 녹색에서 청록·남색으로 내려간다. */
const BAND = [
  "#245d46",
  "#2f7a5b",
  "#3f9a73",
  "#5bb08d",
  "#4a8fb8",
  "#3c6f99",
  "#5a6b8c",
  "#8a93a8",
];

function Detail({
  item,
  go,
  tick,
  onError,
  onEdit,
  onPause,
  onDrop,
  busy,
}: {
  item: LedgerStock;
  onEdit: () => void;
  onPause: () => void;
  onDrop: () => void;
  busy: boolean;
} & Pick<PageProps, "go" | "tick" | "onError">) {
  const moves = useData(() => ledger.moves(item.part_id), [item.part_id, tick], onError);
  const orders = useData(() => ledger.orders(), [tick], onError);
  const state = MARK_CHIP[markOf(item)];
  const gap = item.safety_stock - item.on_hand;
  const order = (orders.data ?? []).find((o) => o.lines.some((l) => l.part_id === item.part_id));
  const rows = [...(moves.data ?? [])].reverse();
  const listed = item.safety_stock > 0 || item.order_qty > 0;
  return (
    <>
      <h2>
        {item.name} <Chip tone={state.tone}>{state.text}</Chip>
      </h2>
      {/* 이 상품 하나를 처리한다 (2026-12-30 사용자 지시) */}
      <div className="pmone">
        <PartPhoto item={item} big />
        <span className="pmonetxt">
          <b>{category(item.category)}</b>
          <small>
            {item.brand ?? "브랜드 없음"} · {item.model_number ?? `상품코드 ${item.part_id}`}
          </small>
          <small>{item.current_price ? `판매가 ${won(item.current_price)}` : "판매가 없음"}</small>
        </span>
        <span className="stbtns">
          <button type="button" className="act is-main" disabled={busy} onClick={onEdit}>
            {listed ? "수정" : "재고 등록"}
          </button>
          <button type="button" className="act" disabled={busy} onClick={onPause}>
            {item.paused ? "판매 재개" : "판매 중지"}
          </button>
          <button type="button" className="act" disabled={busy || !listed} onClick={onDrop}>
            재고 관리 해제
          </button>
        </span>
      </div>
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
      {(markOf(item) === "SHORT" || markOf(item) === "WAIT") && (
        <div className="stpo">
          <p>
            <b>발주 {orderQty(item)}개</b> = 발주 단위 {item.order_qty}개와 부족분 {gap}개 중 큰 값
            <br />
            <small>
              <Say>
                {item.po_status === "DRAFT"
                  ? `관리자의 승인을 기다립니다. 같은 ${PART}의 발주 초안은 겹쳐 만들지 않습니다.`
                  : item.po_status === "CONFIRMED"
                    ? "발주를 확정했습니다. 외부 발송과 입고 처리 기능이 없어 재고는 그대로입니다."
                    : item.po_status === "REJECTED"
                      ? "초안을 반려했습니다. 이미 반영한 판매 차감은 그대로입니다."
                      : `이 ${PART}의 발주서는 아직 없습니다. 결제 견적 처리에서 부족이 확인되면 초안이 만들어집니다.`}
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
  // 상품 목록(검색·분류별 재고자산·판매 중지)을 기본으로 둔다. 수량만 빠르게 고칠 때
  // 쓰는 옛 표는 두 번째 탭에 남긴다 (2026-12-30 사용자 지시).
  const [tab, setTab] = useState<"parts" | "ledger">("ledger");
  const showParts = adminMode === "team";
  const furniture = adminStorefront === "interior";

  return (
    <div className="adm-stack is-tight">
      <div className="v17 v2">
        <div className="cshead">
          <h1>상품 관리</h1>
          {showParts && (
            <Seg<"parts" | "ledger">
              label="재고 조회 기준"
              options={[
                ["ledger", "상품 목록"],
                ["parts", "재고 수량 수정"],
              ]}
              value={tab}
              onPick={setTab}
            />
          )}
        </div>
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

/** 고른 상품의 재고 관리 값을 정한다. 한 건이면 개별 등록, 여럿이면 일괄 수정. */
function SettingsBox({
  items,
  onDone,
  onClose,
  toast,
  onError,
}: {
  items: LedgerStock[];
  onDone: () => void;
  onClose: () => void;
} & Pick<PageProps, "toast" | "onError">) {
  const one = items.length === 1 ? items[0] : null;
  const [safety, setSafety] = useState(String(one?.safety_stock || 5));
  const [order, setOrder] = useState(String(one?.order_qty || 10));
  const [initial, setInitial] = useState(String(one?.on_hand ?? 0));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // 한 건이고 아직 재고 관리에 올리지 않은 상품만 처음 수량을 받는다.
  const first = Boolean(one && one.safety_stock === 0 && one.order_qty === 0);

  const save = async () => {
    const [qty, safe, unit] = [Number(initial), Number(safety), Number(order)];
    if ([qty, safe, unit].some((n) => !Number.isInteger(n) || n < 0) || unit < 1) {
      setError("수량은 0 이상 정수, 발주 단위는 1 이상으로 적어 주세요.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      if (first && one) {
        await ledger.registerStock({
          part_id: one.part_id,
          initial: qty,
          safety_stock: safe,
          order_qty: unit,
        });
      } else {
        await ledger.bulkStock(
          items.map((p) => p.part_id),
          safe,
          unit,
        );
      }
      toast(`${items.length}종의 재고 기준을 저장했습니다.`);
      onDone();
      onClose();
    } catch (e) {
      onError(e);
      toast("저장하지 못했습니다.", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="box pmform">
      <div className="slhead">
        <h2>
          {one
            ? `${one.name} · ${first ? "재고 등록" : "재고 기준 수정"}`
            : `${items.length}종 일괄 수정`}
        </h2>
        <button type="button" className="act" onClick={onClose}>
          닫기
        </button>
      </div>
      <dl className="pmfields">
        {first && (
          <div>
            <dt>
              <label htmlFor="pm-initial">처음 수량</label>
            </dt>
            <dd>
              <input
                id="pm-initial"
                type="number"
                min={0}
                value={initial}
                onChange={(e) => setInitial(e.target.value)}
              />
            </dd>
          </div>
        )}
        <div>
          <dt>
            <label htmlFor="pm-safety">안전재고</label>
          </dt>
          <dd>
            <input
              id="pm-safety"
              type="number"
              min={0}
              value={safety}
              onChange={(e) => setSafety(e.target.value)}
            />
          </dd>
        </div>
        <div>
          <dt>
            <label htmlFor="pm-order">발주 단위</label>
          </dt>
          <dd>
            <input
              id="pm-order"
              type="number"
              min={1}
              value={order}
              onChange={(e) => setOrder(e.target.value)}
            />
          </dd>
        </div>
        <button type="button" className="act is-main" disabled={busy} onClick={save}>
          {busy ? "저장 중…" : `${items.length}종 저장`}
        </button>
      </dl>
      <p className="pmerr" aria-live="polite" aria-atomic="true">
        {error || "상품명·판매가·사진은 팀 상품 자료라 어드민에서 바꾸지 않습니다."}
      </p>
    </section>
  );
}

/**
 * 발주서에서 넘어온 품목을 입고로 찍는다 (2026-12-30 사용자 요청).
 * 판매자가 품목과 수량을 직접 손보거나, 그대로 전부 받을 수 있다.
 */
function ReceiveBox({
  orders,
  onDone,
  onClose,
  toast,
  onError,
}: {
  orders: LedgerOrder[];
  onDone: () => void;
  onClose: () => void;
} & Pick<PageProps, "toast" | "onError">) {
  const [at, setAt] = useState(0);
  const order = orders[Math.min(at, orders.length - 1)];
  const [picked, setPicked] = useState<Record<number, number>>({});
  const [busy, setBusy] = useState(false);
  // 발주서를 바꾸면 고른 것도 새로 맞춘다.
  const key = order?.run_id ?? 0;
  // -1 로 두어야 첫 그림에서도 발주 수량이 들어간다 (0 이면 빈 발주서와 같아 건너뛴다)
  const [seen, setSeen] = useState(-1);
  if (seen !== key) {
    setSeen(key);
    setPicked(Object.fromEntries(order.lines.map((l) => [l.part_id, l.quantity])));
  }
  const lines = order?.lines ?? [];
  const chosen = lines.filter((l) => picked[l.part_id] > 0);

  const reject = async () => {
    setBusy(true);
    try {
      await ledger.rejectOrder(order.run_id, "상품 관리에서 서류 확인이 필요해 반려");
      toast(`발주서 ${order.run_id}번을 반려해 발주서 메뉴로 돌려보냈습니다.`);
      onDone();
      onClose();
    } catch (e) {
      onError(e);
      toast("반려하지 못했습니다.", "bad");
    } finally {
      setBusy(false);
    }
  };

  const send = async (all: boolean) => {
    const sending = all
      ? lines.map((l) => ({ part_id: l.part_id, quantity: l.quantity }))
      : chosen.map((l) => ({ part_id: l.part_id, quantity: picked[l.part_id] }));
    if (!sending.length) {
      toast("입고할 품목을 고르세요.", "warn");
      return;
    }
    setBusy(true);
    try {
      const done = await ledger.receiveStock(order.run_id, sending);
      toast(`${done.received}개 품목을 입고로 기록했습니다.`);
      onDone();
      onClose();
    } catch (e) {
      onError(e);
      toast("입고하지 못했습니다.", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="cuback"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="cucard pmrecv" role="dialog" aria-modal="true" aria-label="발주 입고 받기">
        <div className="cubar">
          <button type="button" className="cuclose" onClick={onClose} aria-label="닫기">
            닫기
          </button>
        </div>
        <h2>발주 입고 받기</h2>
        {orders.length > 1 && (
          <p className="pmrecvtabs">
            {orders.map((o, i) => (
              <button
                type="button"
                key={o.run_id}
                className={`pick${i === at ? " on" : ""}`}
                aria-pressed={i === at}
                onClick={() => setAt(i)}
              >
                발주 {o.run_id}번 · {o.lines.length}품목
              </button>
            ))}
          </p>
        )}
        {order ? (
          <>
            {/* 넘어온 발주서를 영수증처럼 펼쳐 둔다 (2026-12-30 사용자 지시) */}
            <dl className="pmrecvsum">
              <div>
                <dt>발주 번호</dt>
                <dd>{order.run_id}번</dd>
              </div>
              <div>
                <dt>발주일</dt>
                <dd>{when(order.created_at)}</dd>
              </div>
              <div>
                <dt>발주서</dt>
                <dd>{order.file_name}</dd>
              </div>
              <div>
                <dt>품목</dt>
                <dd>{lines.length}종</dd>
              </div>
              <div>
                <dt>발주 수량 합계</dt>
                <dd>{lines.reduce((n, l) => n + l.quantity, 0)}개</dd>
              </div>
              <div>
                <dt>발주 금액</dt>
                <dd>
                  {lines.some((l) => l.amount)
                    ? won(lines.reduce((n, l) => n + (l.amount ?? 0), 0))
                    : "금액 없음"}
                </dd>
              </div>
            </dl>
            <p className="slsub">
              <Say>
                받은 물건과 맞는지 확인하고 받으세요. 수량을 고쳐 받을 수 있고, 체크를 풀면 그
                품목은 받지 않습니다. 받은 만큼만 현재고에 더해집니다.
              </Say>
            </p>
            <div className="scroll">
              <table className="sttable">
                <thead>
                  <tr>
                    <th className="c">받기</th>
                    <th>상품</th>
                    <th className="r">발주 수량</th>
                    <th className="r">받을 수량</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l) => (
                    <tr key={l.part_id}>
                      <td className="c">
                        <input
                          type="checkbox"
                          checked={picked[l.part_id] > 0}
                          aria-label={`${l.name} 받기`}
                          onChange={() =>
                            setPicked((now) => ({
                              ...now,
                              [l.part_id]: now[l.part_id] > 0 ? 0 : l.quantity,
                            }))
                          }
                        />
                      </td>
                      <td>
                        <b>{l.name}</b>
                        <small>상품코드 {l.part_id}</small>
                      </td>
                      <td className="r">{l.quantity}</td>
                      <td className="r">
                        <input
                          type="number"
                          min={0}
                          className="pmqty"
                          value={picked[l.part_id] ?? 0}
                          aria-label={`${l.name} 받을 수량`}
                          onChange={(e) =>
                            setPicked((now) => ({
                              ...now,
                              [l.part_id]: Math.max(0, Number(e.target.value) || 0),
                            }))
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <span className="stbtns">
              <button
                type="button"
                className="act is-main"
                disabled={busy || !chosen.length}
                onClick={() => void send(false)}
              >
                승인 · 재고 자동 반영 ({chosen.length}품목)
              </button>
              <button
                type="button"
                className="act is-warn"
                disabled={busy}
                onClick={() => void reject()}
              >
                반려 · 발주서로 돌려보내기
              </button>
            </span>
            <p className="pmrecvhint">
              <Say>
                승인하면 체크한 품목이 받을 수량만큼 바로 현재고에 들어갑니다. 반려하면 발주서가
                결정 대기로 돌아가 발주서 메뉴에서 서류를 다시 확인합니다.
              </Say>
            </p>
          </>
        ) : (
          <p className="empty">입고할 발주서가 없습니다.</p>
        )}
      </div>
    </div>
  );
}

function StockLedger({ tick, go, toast, onError }: PageProps) {
  const [mark, setMark] = useState<Mark | "ALL">("ALL");
  const [cat, setCat] = useState("");
  const [brand, setBrand] = useState("");
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<Order>("low");
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(25);
  const [picked, setPicked] = useState<number[]>([]);
  const [form, setForm] = useState<LedgerStock[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [topic, setTopic] = useState<Topic | null>(null);
  const [selected, setSelected] = useState<number | null>(
    () => Number(new URLSearchParams(window.location.search).get("part")) || null,
  );
  const [recv, setRecv] = useState(false);
  const { data, reload } = useData(() => ledger.stock(), [tick], onError);
  // 확정됐지만 아직 입고를 찍지 않은 발주서 (2026-12-30)
  const orders = useData(() => ledger.orders(), [tick], onError);
  const waiting = (orders.data ?? []).filter((o) => o.status === "CONFIRMED");
  const all = data ?? [];
  const text = query.trim().toLowerCase();
  const has = (value: string | null) => (value ?? "").toLowerCase().includes(text);

  // 조건이 바뀌면 첫 쪽으로 돌아간다. 줄 수가 줄어 빈 쪽에 남지 않게 한다.
  const toFirst =
    <T,>(set: (v: T) => void) =>
    (value: T) => {
      set(value);
      setPage(0);
    };

  const rows = all
    .filter(
      (p) =>
        (mark === "ALL" || markOf(p) === mark) &&
        (!cat || p.category === cat) &&
        (!brand || p.brand === brand) &&
        (!text || has(p.name) || has(p.model_number) || has(p.brand)),
    )
    .sort((a, b) => {
      if (order === "name") return a.name.localeCompare(b.name, "ko");
      if (order === "price") return (b.current_price ?? 0) - (a.current_price ?? 0);
      if (order === "value") return assetOf(b) - assetOf(a);
      return a.on_hand - a.safety_stock - (b.on_hand - b.safety_stock) || a.part_id - b.part_id;
    });
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const at = Math.min(page, pages - 1);
  const shown = rows.slice(at * size, at * size + size);
  const current = all.find((p) => p.part_id === selected) ?? shown[0] ?? null;
  const max = Math.max(10, ...all.map((p) => p.on_hand));
  const count = (k: Mark | "ALL") =>
    k === "ALL" ? all.length : all.filter((p) => markOf(p) === k).length;
  const cats = [...new Set(all.map((p) => p.category).filter((c): c is string => Boolean(c)))];
  const brands = [...new Set(all.map((p) => p.brand).filter((b): b is string => Boolean(b)))]
    .sort((a, b) => a.localeCompare(b, "ko"))
    .slice(0, 12);
  const narrowed = Boolean(text || cat || brand || mark !== "ALL");

  // 부품 분류별 재고 자산. 막대를 누르면 그 분류만 걸러 본다 (2026-12-30 사용자 요청).
  const byCat = new Map<string, { asset: number; kinds: number; short: number }>();
  for (const p of all) {
    const key = p.category ?? "";
    const slot = byCat.get(key) ?? { asset: 0, kinds: 0, short: 0 };
    slot.asset += assetOf(p);
    slot.kinds += 1;
    if (markOf(p) === "SHORT") slot.short += 1;
    byCat.set(key, slot);
  }
  const bars = [...byCat.entries()].sort((a, b) => b[1].asset - a[1].asset).slice(0, 8);
  const barAll = Math.max(1, ...[bars.reduce((sum, [, v]) => sum + v.asset, 0)]);

  const chosen = all.filter((p) => picked.includes(p.part_id));
  const pageIds = shown.map((p) => p.part_id);
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => picked.includes(id));
  const done = () => {
    setPicked([]);
    reload();
  };
  const pauseThese = async (list: LedgerStock[], paused: boolean) => {
    setBusy(true);
    try {
      await ledger.pauseStock(
        list.map((p) => p.part_id),
        paused,
      );
      toast(`${list.length}종의 판매를 ${paused ? "멈췄습니다" : "다시 열었습니다"}.`);
      done();
    } catch (e) {
      onError(e);
      toast("바꾸지 못했습니다.", "bad");
    } finally {
      setBusy(false);
    }
  };
  /** 어드민 재고 관리에서만 뺀다. 팀 상품 자료와 입출고 기록은 그대로 둔다. */
  const drop = async (item: LedgerStock) => {
    setBusy(true);
    try {
      await ledger.unregisterStock(item.part_id);
      toast(`${item.name}을(를) 재고 관리에서 뺐습니다.`);
      done();
    } catch (e) {
      onError(e);
      toast("빼지 못했습니다.", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="v17 v2">
      <div id="view-stock" className="view">
        {/* 요약 카드와 등록 단추 (2026-12-30 설계안) */}
        <div className="pmtop">
          <ul className="pmcards">
            {(
              [
                ["ALL", "전체 상품", "종"],
                ["SHORT", "재고 부족", "종"],
                ["SOON", "부족 임박", "종"],
                ["WAIT", "발주 승인 대기", "건"],
              ] as [Mark | "ALL", string, string][]
            ).map(([key, label, unit]) => (
              <li key={key}>
                <button
                  type="button"
                  className={`pmcard${mark === key || (key === "ALL" && mark === "ALL") ? " on" : ""}`}
                  aria-pressed={mark === key}
                  onClick={() => toFirst(setMark)(key)}
                >
                  <small>{label}</small>
                  <b className={key === "SHORT" && count(key) > 0 ? "bad" : ""}>
                    {count(key).toLocaleString()}
                    {unit}
                  </b>
                </button>
              </li>
            ))}
            {/* 들어온 발주서가 있으면 느낌표로 알린다 (2026-12-30 사용자 요청) */}
            <li>
              <button
                type="button"
                className={`pmcard${waiting.length ? " warn" : ""}`}
                disabled={!waiting.length}
                aria-pressed={recv}
                onClick={() => setRecv(true)}
              >
                <small>{waiting.length ? "입고 대기 ❗" : "입고 대기"}</small>
                <b>{waiting.length}건</b>
              </button>
            </li>
          </ul>
          <button
            type="button"
            className="pmreload"
            onClick={reload}
            title="재고를 다시 불러옵니다"
            aria-label="재고 다시 불러오기"
          >
            <span aria-hidden="true">⟳</span>
          </button>
        </div>

        {/* 하나도 등록돼 있지 않으면 '재고 부족 0' 이 괜찮다는 뜻으로 읽힌다.
            실제로는 아직 아무것도 보고 있지 않은 것이라 따로 알린다 (2026-12-30 고침) */}
        {count("ALL") > 0 && count("NEW") === count("ALL") && (
          <p className="pmnotice">
            <Say>
              상품 {count("ALL").toLocaleString()}종이 모두 <b>미등록</b>입니다. 안전재고를 정해야
              재고 부족·부족 임박을 셀 수 있습니다. 위 '재고 부족 0종'은 괜찮다는 뜻이 아니라 아직
              보고 있지 않다는 뜻입니다.
            </Say>
          </p>
        )}

        {/* 상품 조회. 고객 관리와 같은 상세검색 모양으로 맞춘다 (2026-12-30 사용자 지시) */}
        <section className="box cubox pmsearch" aria-label="상품 조회">
          <h3 className="cuboxh">상품 조회</h3>
          <div className="cuwrap">
            <dl className="cuform">
              <dt>
                <label htmlFor="pm-q">검색어</label>
              </dt>
              <dd>
                <input
                  id="pm-q"
                  type="search"
                  value={query}
                  onChange={(e) => toFirst(setQuery)(e.target.value)}
                  placeholder="상품명 · 모델번호 · 브랜드"
                />
              </dd>
              <dt>품목 분류</dt>
              <dd>
                <button
                  type="button"
                  className={`pick${cat === "" ? " on" : ""}`}
                  aria-pressed={cat === ""}
                  onClick={() => toFirst(setCat)("")}
                >
                  전체 {all.length}
                </button>
                {cats.map((c) => (
                  <button
                    type="button"
                    key={c}
                    className={`pick${cat === c ? " on" : ""}`}
                    aria-pressed={cat === c}
                    onClick={() => toFirst(setCat)(cat === c ? "" : c)}
                  >
                    {category(c)} {all.filter((p) => p.category === c).length}
                  </button>
                ))}
              </dd>
              {brands.length > 0 && (
                <>
                  <dt>브랜드</dt>
                  <dd>
                    <button
                      type="button"
                      className={`pick${brand === "" ? " on" : ""}`}
                      aria-pressed={brand === ""}
                      onClick={() => toFirst(setBrand)("")}
                    >
                      전체
                    </button>
                    {brands.map((b) => (
                      <button
                        type="button"
                        key={b}
                        className={`pick${brand === b ? " on" : ""}`}
                        aria-pressed={brand === b}
                        onClick={() => toFirst(setBrand)(brand === b ? "" : b)}
                      >
                        {b}
                      </button>
                    ))}
                  </dd>
                </>
              )}
              <dt>재고 상태</dt>
              <dd>
                <button
                  type="button"
                  className={`pick${mark === "ALL" ? " on" : ""}`}
                  aria-pressed={mark === "ALL"}
                  onClick={() => toFirst(setMark)("ALL")}
                >
                  전체 {all.length}
                </button>
                {MARKS.map(([k, name]) => (
                  <button
                    type="button"
                    key={k}
                    className={`pick${mark === k ? " on" : ""}`}
                    aria-pressed={mark === k}
                    onClick={() => toFirst(setMark)(k)}
                  >
                    {name} {count(k)}
                  </button>
                ))}
              </dd>
              <dt>정렬 기준</dt>
              <dd>
                {ORDERS.map(([k, name]) => (
                  <button
                    type="button"
                    key={k}
                    className={`pick${order === k ? " on" : ""}`}
                    aria-pressed={order === k}
                    onClick={() => setOrder(k)}
                  >
                    {name}
                  </button>
                ))}
              </dd>
            </dl>
            {/* 조건을 바꾸면 곧바로 다시 찾는다. 이 단추는 첫 쪽으로 되돌린다. */}
            <button type="button" className="cugo" onClick={() => setPage(0)}>
              검색
            </button>
          </div>
        </section>

        {bars.length > 0 && (
          <section className="box pmbars">
            <div className="slhead">
              <h2>
                품목 분류별 재고자산 <small>전체 {shortWon(barAll)}원 · 눌러서 걸러 보기</small>
              </h2>
              <More
                ask={setTopic}
                label="품목 분류별 재고자산"
                question={`품목 분류별 재고자산은 ${bars
                  .map(([k, v]) => `${category(k || null)} ${shortWon(v.asset)}원(${v.kinds}종)`)
                  .join(", ")} 입니다. 어느 분류를 먼저 손봐야 하는지 설명해 주세요.`}
              />
            </div>
            <span className="pmstack" aria-hidden="true">
              {bars.map(([key, value], i) => (
                <i
                  key={key || "none"}
                  style={{
                    width: `${(value.asset / barAll) * 100}%`,
                    background: BAND[i % BAND.length],
                  }}
                />
              ))}
            </span>
            <ul className="pmlegend">
              {bars.map(([key, value], i) => (
                <li key={key || "none"}>
                  <button
                    type="button"
                    className={`pmchip${cat === key ? " on" : ""}`}
                    aria-pressed={cat === key}
                    onClick={() => toFirst(setCat)(cat === key ? "" : key)}
                  >
                    <em style={{ background: BAND[i % BAND.length] }} aria-hidden="true" />
                    <span>{category(key || null)}</span>
                    <b>{shortWon(value.asset)}</b>
                    <small>
                      {Math.round((value.asset / barAll) * 100)}% · {value.kinds}종
                      {value.short > 0 ? ` · 부족 ${value.short}` : ""}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="st">
          <section className="box">
            <div className="slhead pmbulk">
              <h2>
                총 <b>{rows.length.toLocaleString()}종</b>
                {picked.length > 0 ? ` · ${picked.length}종 고름` : ` · ${at + 1}/${pages} 쪽`}
              </h2>
              <span className="stbtns">
                {picked.length > 0 ? (
                  <>
                    <button
                      type="button"
                      className="act is-main"
                      disabled={busy}
                      onClick={() => setForm(chosen)}
                    >
                      일괄 수정
                    </button>
                    <button
                      type="button"
                      className="act"
                      disabled={busy}
                      onClick={() => void pauseThese(chosen, !chosen.every((p) => p.paused))}
                    >
                      {chosen.every((p) => p.paused) ? "판매 재개" : "일괄 판매 중지"}
                    </button>
                    <button
                      type="button"
                      className="act"
                      disabled={busy}
                      onClick={() =>
                        setTopic({
                          label: `고른 ${chosen.length}종`,
                          question: `다음 상품들을 어떻게 처리하면 좋을지 알려 주세요: ${chosen
                            .slice(0, 20)
                            .map(
                              (p) =>
                                `${p.name}(현재고 ${p.on_hand}개, 안전재고 ${p.safety_stock}개)`,
                            )
                            .join(", ")}${chosen.length > 20 ? ` 외 ${chosen.length - 20}종` : ""}`,
                        })
                      }
                    >
                      에이전트에 보내기
                    </button>
                    <button type="button" className="act" onClick={() => setPicked([])}>
                      선택 해제
                    </button>
                  </>
                ) : (
                  <>
                    <label className="cusize">
                      출력 수
                      <select
                        value={size}
                        onChange={(e) => {
                          setSize(Number(e.target.value));
                          setPage(0);
                        }}
                      >
                        {[25, 50, 100].map((n) => (
                          <option value={n} key={n}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                    {narrowed && (
                      <button
                        type="button"
                        className="act"
                        onClick={() => {
                          setQuery("");
                          setCat("");
                          setBrand("");
                          setMark("ALL");
                          setPage(0);
                        }}
                      >
                        조건 지우기
                      </button>
                    )}
                  </>
                )}
              </span>
            </div>
            {form && (
              <SettingsBox
                items={form}
                onDone={done}
                onClose={() => setForm(null)}
                toast={toast}
                onError={onError}
              />
            )}
            <div className="scroll">
              <table className="sttable pmtable">
                <thead>
                  <tr>
                    <th className="c">
                      <input
                        type="checkbox"
                        checked={allOnPage}
                        aria-label="이 쪽의 상품 모두 고르기"
                        onChange={() =>
                          setPicked((now) =>
                            allOnPage
                              ? now.filter((id) => !pageIds.includes(id))
                              : [...new Set([...now, ...pageIds])],
                          )
                        }
                      />
                    </th>
                    <th className="c">사진</th>
                    <th>상품명 · 모델번호</th>
                    <th>분류 · 브랜드</th>
                    <th className="r">판매가</th>
                    <th className="r">현재고 / 안전재고</th>
                    <th>상태</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((p) => {
                    const state = MARK_CHIP[markOf(p)];
                    return (
                      <tr key={p.part_id} className={p.part_id === current?.part_id ? "cur" : ""}>
                        <td className="c">
                          <input
                            type="checkbox"
                            checked={picked.includes(p.part_id)}
                            aria-label={`${p.name} 고르기`}
                            onChange={() =>
                              setPicked((now) =>
                                now.includes(p.part_id)
                                  ? now.filter((x) => x !== p.part_id)
                                  : [...now, p.part_id],
                              )
                            }
                          />
                        </td>
                        <td className="c">
                          <PartPhoto item={p} />
                        </td>
                        <td>
                          <button
                            type="button"
                            aria-current={p.part_id === current?.part_id}
                            onClick={() => setSelected(p.part_id)}
                          >
                            <b>{p.name}</b>
                            <small>{p.model_number ?? `상품코드 ${p.part_id}`}</small>
                          </button>
                        </td>
                        <td className="pmcat">
                          {category(p.category)}
                          <small>{p.brand ?? "-"}</small>
                        </td>
                        <td className="r">{p.current_price ? shortWon(p.current_price) : "-"}</td>
                        <td className="r">
                          <b>{p.on_hand}</b> / {p.safety_stock}
                          <span
                            className={`lv${p.on_hand < p.safety_stock ? " low" : ""}`}
                            aria-hidden="true"
                          >
                            <i style={{ width: `${levelWidth(p.on_hand, max)}%` }} />
                            <u style={{ left: `${levelWidth(p.safety_stock, max)}%` }} />
                          </span>
                        </td>
                        <td>
                          <Chip tone={state.tone}>{state.text}</Chip>
                        </td>
                      </tr>
                    );
                  })}
                  {!shown.length && (
                    <tr>
                      <td colSpan={7} className="empty">
                        {data
                          ? all.length
                            ? "조건에 맞는 상품이 없습니다."
                            : "재고에 등록된 상품이 없습니다."
                          : "불러오는 중…"}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {pages > 1 && (
              <div className="cupage">
                <button type="button" disabled={at === 0} onClick={() => setPage(at - 1)}>
                  이전
                </button>
                <span>
                  {(at * size + 1).toLocaleString()}–
                  {Math.min((at + 1) * size, rows.length).toLocaleString()} /{" "}
                  {rows.length.toLocaleString()}종 · {pages}쪽 중 {at + 1}쪽
                </span>
                <button type="button" disabled={at >= pages - 1} onClick={() => setPage(at + 1)}>
                  다음
                </button>
              </div>
            )}
          </section>
          <section className="box" id="stDetail" aria-live="polite">
            {current ? (
              <Detail
                key={current.part_id}
                item={current}
                go={go}
                tick={tick}
                onError={onError}
                busy={busy}
                onEdit={() => setForm([current])}
                onPause={() => void pauseThese([current], !current.paused)}
                onDrop={() => void drop(current)}
              />
            ) : (
              <p className="empty">왼쪽에서 상품을 고르세요.</p>
            )}
          </section>
        </div>
        <p className="foot">
          현재고는 어드민 입출고 기록을 합산한 값이며, 기록이 없는 상품은 팀 상품 DB의 수량을 씁니다
          · 재고자산은 판매가 × 현재고입니다
        </p>
      </div>
      {/* 발주 입고는 팝업으로 띄운다 (2026-12-30 사용자 지시) */}
      {recv && (
        <ReceiveBox
          orders={waiting}
          onDone={() => {
            done();
            orders.reload();
          }}
          onClose={() => setRecv(false)}
          toast={toast}
          onError={onError}
        />
      )}
      {/* 에이전트 띠는 화면 바닥에 (2026-12-28 사용자 지시) */}
      <div className="slchatwrap">
        <AgentBar
          title="상품 관리 에이전트"
          path="/api/admin/merchandising"
          period="all"
          intro="상품 목록과 재고를 함께 보고 있습니다. 먼저 발주할 상품, 분류별 재고 현황, 줄여야 할 재고를 물어보세요. 표·카드 끝의 › 를 누르면 그 건만 풀어 드립니다. 매입가·납기 자료는 없습니다."
          hints={(t) =>
            t
              ? [`${t.label}, 무엇부터 하면 되나요?`, `${t.label}을(를) 두면 어떤 손해가 있나요?`]
              : [
                  "지금 먼저 발주할 상품은 무엇인가요?",
                  "분류별 재고 현황을 정리해 주세요.",
                  "재고를 줄여야 할 상품이 있나요?",
                ]
          }
          onError={onError}
          toast={toast}
          tick={tick}
          topic={topic}
          onClearTopic={() => setTopic(null)}
          notice={
            waiting.length
              ? {
                  text: `들어온 발주서 ${waiting.length}건이 아직 입고로 반영되지 않았습니다. 이것부터 처리하세요.`,
                  label: "발주 입고 처리",
                  onAct: () => setRecv(true),
                }
              : null
          }
        />
      </div>
    </div>
  );
}
