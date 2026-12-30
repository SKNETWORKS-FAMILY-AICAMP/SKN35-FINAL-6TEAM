// 발주 작업함: 발주서·지출결의서를 만드는 자리 (2026-12-30 사용자 지시).
// 거래처 양식을 고르고 → 재고에서 자동으로 채우거나 손으로 적고 → 제출하면
// 발주·입고 에이전트가 검수하고 → 확정하면 출력한다.
import { useState } from "react";
import { api } from "../../api";
import { Chip } from "../../components/v2";
import type { Paper } from "../../components/PaperSheet";
import { when, won } from "../../format";
import { Say } from "../../ui";
import { useData } from "../../useData";

export type Supplier = {
  supplier_id: number;
  name: string;
  biz_no: string;
  person: string;
  contact: string;
  address: string;
  place: string;
  terms: string;
  memo: string;
};

type PurchaseRow = {
  purchase_id: number;
  kind: "PO" | "PAYMENT";
  doc_no: string;
  supplier_name: string | null;
  due_on: string;
  period: string;
  memo: string;
  from_stock: number;
  status: string;
  items: number;
  total: number;
  created_at: string;
};

type PurchaseLine = {
  line_id: number;
  part_id: number | null;
  item_key: string;
  name: string;
  spec: string;
  quantity: number;
  unit: number;
  memo: string;
  amount: number;
  on_hand: number | null;
};

export type PurchaseDetail = PurchaseRow & {
  kind_label: string;
  biz_no: string | null;
  person: string | null;
  contact: string | null;
  address: string | null;
  place: string | null;
  terms: string | null;
  lines: PurchaseLine[];
  totals: Record<string, number>;
  review: { reason: string; created_at: string } | null;
  decided_at: string | null;
};

const PU_STATUS: Record<string, [string, "gray" | "amber" | "green" | "red"]> = {
  DRAFT: ["작성 중", "gray"],
  REVIEWED: ["검수함", "amber"],
  DONE: ["확정", "green"],
  CANCELLED: ["접음", "red"],
};

type Kind = "PO" | "PAYMENT";

export function PurchaseTab({
  tick,
  onError,
  onAsk,
  onPaper,
}: {
  tick: number;
  onError: (e: unknown) => void;
  onAsk: (t: { label: string; question: string }) => void;
  onPaper: (p: Paper) => void;
}) {
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const [making, setMaking] = useState<Kind | null>(null);
  const [addSupplier, setAddSupplier] = useState(false);
  const [busy, setBusy] = useState("");
  const { data } = useData(
    () => api.get<{ rows: PurchaseRow[]; suppliers: Supplier[] }>("/api/admin/work/purchase"),
    [tick, version],
    onError,
  );
  const rows = data?.rows ?? [];
  const suppliers = data?.suppliers ?? [];
  const detail = useData(
    () =>
      open === null
        ? Promise.resolve(null)
        : api.get<PurchaseDetail>(`/api/admin/work/purchase/${open}`),
    [open, tick, version],
    onError,
  );

  const run = async (what: string, call: () => Promise<unknown>) => {
    setBusy(what);
    try {
      await call();
      setVersion((n) => n + 1);
    } catch (error) {
      onError(error instanceof Error ? error.message : "처리하지 못했습니다.");
    } finally {
      setBusy("");
    }
  };

  return (
    <div id="view-purchase" className="view">
      <div className="cshead">
        <h2 className="cshead-sub">발주 작업함</h2>
        <div className="csacts">
          <button type="button" className="act go" onClick={() => setMaking("PO")}>
            발주서 만들기
          </button>
          <button type="button" className="act" onClick={() => setMaking("PAYMENT")}>
            지출결의서 만들기
          </button>
          <button type="button" className="act" onClick={() => setAddSupplier((v) => !v)}>
            거래처 추가
          </button>
        </div>
      </div>
      <p className="stnote">
        <Say>
          늘 같은 거래처에 보내므로 <b>회사별 양식을 저장해</b> 두고 씁니다. 재고가 모자란 품목을{" "}
          <b>자동으로 채울지</b> 고를 수 있고, 제출하면 <b>발주·입고 에이전트가 검수</b>합니다.
          확정해도 바깥으로 보내지 않습니다.
        </Say>
      </p>
      {busy && <p className="empty">{busy}…</p>}

      {addSupplier && (
        <SupplierBox
          suppliers={suppliers}
          busy={busy}
          onClose={() => setAddSupplier(false)}
          run={run}
        />
      )}
      {making && (
        <MakeBox
          kind={making}
          suppliers={suppliers}
          busy={busy}
          onClose={() => setMaking(null)}
          onMade={(id) => {
            setMaking(null);
            setOpen(id);
            setVersion((n) => n + 1);
          }}
          onError={onError}
        />
      )}

      <div className="inlist">
        {rows.length === 0 && <p className="empty">아직 만든 서류가 없습니다.</p>}
        {rows.map((row) => {
          const [label, tone] = PU_STATUS[row.status] ?? [row.status, "gray" as const];
          return (
            <article
              key={row.purchase_id}
              className={`box incard${open === row.purchase_id ? " on" : ""}`}
            >
              <button
                type="button"
                className="inhead"
                onClick={() => setOpen(open === row.purchase_id ? null : row.purchase_id)}
              >
                <b>{row.doc_no}</b>
                <Chip tone={row.kind === "PO" ? "green" : "gray"}>
                  {row.kind === "PO" ? "발주서" : "지출결의서"}
                </Chip>
                <Chip tone={tone}>{label}</Chip>
                <span>{row.supplier_name || "거래처 안 고름"}</span>
                <span>
                  품목 {row.items}개 · {won(row.total)}
                </span>
                {row.from_stock ? <Chip tone="amber">재고 연동</Chip> : null}
                <span className="inwhen">{when(row.created_at)}</span>
              </button>
              {open === row.purchase_id && detail.data && (
                <PurchaseBody
                  now={detail.data}
                  busy={busy}
                  run={run}
                  onAsk={onAsk}
                  onPaper={onPaper}
                />
              )}
            </article>
          );
        })}
      </div>
    </div>
  );
}

/** 거래처 양식을 적고 지우는 상자. 저장하면 다음부터 그대로 쓴다. */
function SupplierBox({
  suppliers,
  busy,
  onClose,
  run,
}: {
  suppliers: Supplier[];
  busy: string;
  onClose: () => void;
  run: (what: string, call: () => Promise<unknown>) => Promise<void>;
}) {
  const [form, setForm] = useState({
    name: "",
    biz_no: "",
    person: "",
    contact: "",
    address: "",
    place: "",
    terms: "",
    memo: "",
  });
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));
  const FIELDS: [keyof typeof form, string, string][] = [
    ["name", "회사 이름", "예: [가상] 이음 인테리어물류"],
    ["biz_no", "사업자 번호", "예: 000-00-00000"],
    ["person", "담당자", "예: 김담당 과장"],
    ["contact", "연락처", "예: 02-000-0000 / name@example.com"],
    ["address", "주소", "예: 서울시 ○○구 ○○로 00"],
    ["place", "늘 받는 납품 장소", "예: 가구 입고 창고 B"],
    ["terms", "결제 조건", "예: 월말 마감 익월 15일 지급"],
    ["memo", "메모", "예: 금요일 배송만 가능"],
  ];
  return (
    <section className="box pubox">
      <div className="cshead">
        <h3 className="cshead-sub">거래처</h3>
        <button type="button" className="act" onClick={onClose}>
          닫기
        </button>
      </div>
      <div className="puform">
        {FIELDS.map(([key, label, hint]) => (
          <label key={key}>
            <span>{label}</span>
            <input type="text" value={form[key]} placeholder={hint} onChange={set(key)} />
          </label>
        ))}
      </div>
      <div className="inact">
        <button
          type="button"
          className="act go"
          disabled={!!busy || !form.name.trim()}
          onClick={() =>
            void run("거래처 저장 중", async () => {
              await api.post("/api/admin/work/suppliers", form);
              setForm({
                name: "",
                biz_no: "",
                person: "",
                contact: "",
                address: "",
                place: "",
                terms: "",
                memo: "",
              });
            })
          }
        >
          저장
        </button>
        <small>같은 이름이 있으면 그 양식을 고칩니다.</small>
      </div>
      {suppliers.length > 0 && (
        <table className="intable">
          <caption>저장된 거래처 {suppliers.length}곳</caption>
          <thead>
            <tr>
              <th scope="col">회사</th>
              <th scope="col">담당자</th>
              <th scope="col">납품 장소</th>
              <th scope="col">결제 조건</th>
              <th scope="col" />
            </tr>
          </thead>
          <tbody>
            {suppliers.map((s) => (
              <tr key={s.supplier_id}>
                <th scope="row">{s.name}</th>
                <td>{s.person || "–"}</td>
                <td>{s.place || "–"}</td>
                <td>{s.terms || "–"}</td>
                <td>
                  <button
                    type="button"
                    className="act tiny"
                    disabled={!!busy}
                    onClick={() => setForm({ ...s } as unknown as typeof form)}
                  >
                    불러오기
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** 서류를 새로 열 때 간단한 것만 묻는다. 자동 연동 여부를 여기서 고른다. */
function MakeBox({
  kind,
  suppliers,
  busy,
  onClose,
  onMade,
  onError,
}: {
  kind: Kind;
  suppliers: Supplier[];
  busy: string;
  onClose: () => void;
  onMade: (id: number) => void;
  onError: (e: unknown) => void;
}) {
  const [supplier, setSupplier] = useState<number | "">(suppliers[0]?.supplier_id ?? "");
  const [due, setDue] = useState("");
  const [period, setPeriod] = useState("");
  const [memo, setMemo] = useState("");
  const [fromStock, setFromStock] = useState(true);
  const picked = suppliers.find((s) => s.supplier_id === supplier);
  return (
    <section className="box pubox">
      <div className="cshead">
        <h3 className="cshead-sub">{kind === "PO" ? "발주서" : "지출결의서"} 만들기</h3>
        <button type="button" className="act" onClick={onClose}>
          닫기
        </button>
      </div>
      <div className="puform">
        <label>
          <span>거래처</span>
          <select
            value={supplier}
            onChange={(e) => setSupplier(e.target.value ? Number(e.target.value) : "")}
          >
            <option value="">거래처 안 고름</option>
            {suppliers.map((s) => (
              <option key={s.supplier_id} value={s.supplier_id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span>{kind === "PO" ? "납기일" : "지급 예정일"}</span>
          <input type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </label>
        <label>
          <span>대상 기간</span>
          <input
            type="text"
            value={period}
            placeholder="예: 2026년 12월"
            onChange={(e) => setPeriod(e.target.value)}
          />
        </label>
        <label>
          <span>메모</span>
          <input
            type="text"
            value={memo}
            placeholder="예: 연말 재고 보충"
            onChange={(e) => setMemo(e.target.value)}
          />
        </label>
      </div>
      {picked && (
        <p className="pufrom">
          저장된 양식에서 가져옵니다 · 담당자 {picked.person || "–"} · 납품 장소{" "}
          {picked.place || "–"} · 결제 {picked.terms || "–"}
        </p>
      )}
      <label className="pucheck">
        <input
          type="checkbox"
          checked={fromStock}
          onChange={(e) => setFromStock(e.target.checked)}
        />
        <span>
          <b>재고 현황에서 모자란 품목을 자동으로 채웁니다</b>
          <small>
            끄면 품목을 손으로 적습니다. 켜면 안전재고보다 모자란 품목이 발주 단위만큼 들어오고,
            단가는 상품 자료에서 가져옵니다.
          </small>
        </span>
      </label>
      <div className="inact">
        <button
          type="button"
          className="act go"
          disabled={!!busy}
          onClick={async () => {
            try {
              const made = await api.post<PurchaseDetail>("/api/admin/work/purchase", {
                kind,
                supplier_id: supplier === "" ? null : supplier,
                due_on: due,
                period,
                memo,
                from_stock: fromStock,
              });
              if (made) {
                // 자동 채우기를 켰는데 한 줄도 안 들어오면 왜 비었는지 알린다.
                // 전에는 품목 0개 발주서가 말없이 생겨 고장처럼 보였다 (2026-12-30).
                if (fromStock && made.lines.length === 0) {
                  onError(
                    "모자란 품목이 없어 빈 발주서로 만들었습니다. 품목을 손으로 더하거나, 상품 관리에서 안전재고를 먼저 정해 주세요.",
                  );
                }
                onMade(made.purchase_id);
              }
            } catch (error) {
              onError(error instanceof Error ? error.message : "만들지 못했습니다.");
            }
          }}
        >
          만들기
        </button>
      </div>
    </section>
  );
}

/** 만든 서류 한 장: 품목 손보기 · 검수 · 확정 · 출력 */
function PurchaseBody({
  now,
  busy,
  run,
  onAsk,
  onPaper,
}: {
  now: PurchaseDetail;
  busy: string;
  run: (what: string, call: () => Promise<unknown>) => Promise<void>;
  onAsk: (t: { label: string; question: string }) => void;
  onPaper: (p: Paper) => void;
}) {
  const [adding, setAdding] = useState({ name: "", spec: "", quantity: "", unit: "" });
  const base = `/api/admin/work/purchase/${now.purchase_id}`;
  const done = now.status === "DONE" || now.status === "CANCELLED";
  const bad = now.lines.filter((l) => !l.quantity || !l.unit).length;
  return (
    <div className="inbody">
      <table className="pprhead">
        <tbody>
          <tr>
            <th scope="row">거래처</th>
            <td>{now.supplier_name || "안 고름"}</td>
            <th scope="row">담당자</th>
            <td>{now.person || "–"}</td>
          </tr>
          <tr>
            <th scope="row">납품 장소</th>
            <td>{now.place || "–"}</td>
            <th scope="row">결제 조건</th>
            <td>{now.terms || "–"}</td>
          </tr>
          <tr>
            <th scope="row">{now.kind === "PO" ? "납기일" : "지급 예정일"}</th>
            <td>{now.due_on || "안 적음"}</td>
            <th scope="row">대상 기간</th>
            <td>{now.period || "안 적음"}</td>
          </tr>
        </tbody>
      </table>

      <table className="intable">
        <caption>품목 {now.lines.length}개</caption>
        <thead>
          <tr>
            <th scope="col">품목</th>
            <th scope="col">지금 재고</th>
            <th scope="col">수량</th>
            <th scope="col">단가</th>
            <th scope="col">금액</th>
            <th scope="col">메모</th>
            <th scope="col" />
          </tr>
        </thead>
        <tbody>
          {now.lines.length === 0 && (
            <tr>
              <td colSpan={7} className="empty">
                품목이 없습니다. 아래에서 더하거나 재고에서 채워 보세요.
              </td>
            </tr>
          )}
          {now.lines.map((line) => (
            <tr key={line.line_id} className={!line.quantity || !line.unit ? "odd" : ""}>
              <th scope="row">
                <b>{line.name || line.item_key}</b>
                {line.spec && <small>{line.spec}</small>}
              </th>
              <td>{line.on_hand ?? "–"}</td>
              <td>
                {done ? (
                  line.quantity
                ) : (
                  <input
                    type="number"
                    min={0}
                    defaultValue={line.quantity}
                    aria-label={`${line.name} 수량`}
                    onBlur={(e) => {
                      const value = Number(e.target.value);
                      if (value === line.quantity) return;
                      void run("고치는 중", () =>
                        api.post(`${base}/line/${line.line_id}`, {
                          quantity: value,
                          unit: line.unit,
                          memo: line.memo,
                        }),
                      );
                    }}
                  />
                )}
              </td>
              <td>
                {done ? (
                  won(line.unit)
                ) : (
                  <input
                    type="number"
                    min={0}
                    defaultValue={line.unit}
                    aria-label={`${line.name} 단가`}
                    onBlur={(e) => {
                      const value = Number(e.target.value);
                      if (value === line.unit) return;
                      void run("고치는 중", () =>
                        api.post(`${base}/line/${line.line_id}`, {
                          quantity: line.quantity,
                          unit: value,
                          memo: line.memo,
                        }),
                      );
                    }}
                  />
                )}
              </td>
              <td>{won(line.amount)}</td>
              <td className="inwhere">{line.memo || "–"}</td>
              <td>
                {!done && (
                  <button
                    type="button"
                    className="act tiny"
                    disabled={!!busy}
                    onClick={() =>
                      void run("빼는 중", () => api.del(`${base}/line/${line.line_id}`))
                    }
                  >
                    빼기
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {!done && (
        <div className="puadd">
          <input
            type="text"
            value={adding.name}
            placeholder="품목 이름"
            aria-label="더할 품목 이름"
            onChange={(e) => setAdding((a) => ({ ...a, name: e.target.value }))}
          />
          <input
            type="text"
            value={adding.spec}
            placeholder="규격"
            aria-label="더할 품목 규격"
            onChange={(e) => setAdding((a) => ({ ...a, spec: e.target.value }))}
          />
          <input
            type="number"
            min={0}
            value={adding.quantity}
            placeholder="수량"
            aria-label="더할 품목 수량"
            onChange={(e) => setAdding((a) => ({ ...a, quantity: e.target.value }))}
          />
          <input
            type="number"
            min={0}
            value={adding.unit}
            placeholder="단가"
            aria-label="더할 품목 단가"
            onChange={(e) => setAdding((a) => ({ ...a, unit: e.target.value }))}
          />
          <button
            type="button"
            className="act"
            disabled={!!busy || !adding.name.trim()}
            onClick={() =>
              void run("더하는 중", async () => {
                await api.post(`${base}/line`, {
                  name: adding.name,
                  spec: adding.spec,
                  quantity: Number(adding.quantity) || 0,
                  unit: Number(adding.unit) || 0,
                });
                setAdding({ name: "", spec: "", quantity: "", unit: "" });
              })
            }
          >
            품목 더하기
          </button>
          <button
            type="button"
            className="act"
            disabled={!!busy}
            onClick={() => void run("재고에서 채우는 중", () => api.post(`${base}/refill`, {}))}
          >
            재고에서 채우기
          </button>
        </div>
      )}

      {now.review && (
        <p className="inreview">
          <b>발주·입고 에이전트 검수</b> {now.review.reason}
        </p>
      )}

      <p className="insum">
        품목 {now.totals.items}개 · 수량 {now.totals.quantity}개
        <br />
        공급가액 {won(now.totals.supply)} · 부가세 {won(now.totals.vat)} ·{" "}
        <b>합계 {won(now.totals.total)}</b>
        {bad > 0 && (
          <>
            <br />
            <b className="warn">수량이나 단가가 0인 품목이 {bad}개 있습니다.</b>
          </>
        )}
      </p>

      <div className="inact">
        {!done && (
          <button
            type="button"
            className="act"
            disabled={!!busy || now.lines.length === 0}
            onClick={() => void run("에이전트가 보는 중", () => api.post(`${base}/review`, {}))}
          >
            제출 · 에이전트 검수
          </button>
        )}
        <button
          type="button"
          className="act"
          disabled={!!busy}
          onClick={() =>
            void run("서류 만드는 중", async () => {
              const paper = await api.get<Paper>(
                `/api/admin/work/purchase/${now.purchase_id}/paper`,
              );
              if (paper) onPaper(paper);
            })
          }
        >
          {now.kind_label} 출력
        </button>
        <a className="act" href={`/api/admin/work/purchase/${now.purchase_id}/excel`} download>
          엑셀로 내려받기
        </a>
        <button
          type="button"
          className="act"
          onClick={() =>
            onAsk({
              label: `${now.kind_label} ${now.doc_no}`,
              question: `${now.doc_no} ${now.kind_label}를 봐 주세요. 거래처 ${now.supplier_name || "안 고름"}, 품목 ${now.totals.items}개, 합계 ${now.totals.total}원입니다.`,
            })
          }
        >
          에이전트에게 묻기
        </button>
        {!done && (
          <>
            <button
              type="button"
              className="act go"
              disabled={!!busy || !now.review}
              onClick={() => void run("확정하는 중", () => api.post(`${base}/finish`, {}))}
            >
              확정
            </button>
            <button
              type="button"
              className="act"
              disabled={!!busy}
              onClick={() => void run("접는 중", () => api.post(`${base}/cancel`, {}))}
            >
              접기
            </button>
            {!now.review && <small>검수를 먼저 받아야 확정할 수 있습니다.</small>}
          </>
        )}
        {done && (
          <small>
            {PU_STATUS[now.status]?.[0]} · {when(now.decided_at ?? now.created_at)}
          </small>
        )}
      </div>
    </div>
  );
}
