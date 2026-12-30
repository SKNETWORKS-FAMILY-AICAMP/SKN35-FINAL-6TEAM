// 입고 작업함: 서류를 올리면 봇이 정리하고, 에이전트가 검수하며 사용자 확인을 요구하고,
// '이상없음' 을 누르면 입고 서류로 등록되고, 체크리스트로 재고에 연동한다 (2026-12-30 사용자 지시).
import { useState } from "react";
import { api } from "../../api";
import { Chip } from "../../components/v2";
import type { Paper } from "../../components/PaperSheet";
import { when, won } from "../../format";
import { Say } from "../../ui";
import { useData } from "../../useData";

type InRow = {
  inbound_id: number;
  transaction_id: string;
  supplier: string;
  order_no: string;
  memo: string;
  status: string;
  created_at: string;
  decided_at: string | null;
  files: number;
  items: number;
  accepted: number;
};

type InLine = {
  line_id: number;
  item_key: string;
  part_id: number | null;
  name: string;
  spec: string;
  ordered: number;
  received: number;
  accepted: number;
  rejected: number;
  unit: number;
  invoiced: number;
  invoice_unit: number;
  fixed: boolean;
  where: Record<string, string>;
};

type InFile = {
  file_id: number;
  kind: string;
  label: string;
  filename: string;
  result: string;
  note: string;
};

type InDetail = InRow & {
  lines: InLine[];
  files: InFile[];
  gaps: { kind: string; item_key: string; text: string }[];
  totals: Record<string, number>;
  review: { reason: string; created_at: string } | null;
};

const IN_STATUS: Record<string, [string, "gray" | "amber" | "green" | "red"]> = {
  DRAFT: ["검수 전", "gray"],
  REVIEWED: ["에이전트 확인 요청", "amber"],
  CONFIRMED: ["입고 서류 등록", "green"],
  LINKED: ["재고 연동 끝", "green"],
  REJECTED: ["반려", "red"],
};

const GAP_TONE: Record<string, "amber" | "red"> = {
  count: "red",
  invoice_qty: "red",
  invoice_unit: "red",
  rejected: "amber",
  short: "amber",
  over: "amber",
};

const GAP_LABEL: Record<string, string> = {
  count: "숫자 안 맞음",
  rejected: "격리",
  short: "미납",
  over: "초과",
  invoice_qty: "명세 수량",
  invoice_unit: "명세 단가",
};

const PAPER_LABEL = {
  RECEIPT_OUT: "입고증",
  INVOICE_CHECK: "명세 대조표",
  PAYMENT_DRAFT: "지출결의서",
} as const;

/** 파일을 base64 로 바꾼다. multipart 를 쓰지 않으려고 (서류가 수십 KB 라 넉넉하다). */
function toBase64(file: File): Promise<string> {
  return new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onerror = () => fail(new Error(`${file.name} 을 읽지 못했습니다.`));
    reader.onload = () => done(String(reader.result).split(",")[1] ?? "");
    reader.readAsDataURL(file);
  });
}

export function InboundTab({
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
  const [busy, setBusy] = useState("");
  const [picked, setPicked] = useState<number[]>([]);
  const [over, setOver] = useState(false);
  const { data } = useData(
    () => api.get<{ rows: InRow[] }>("/api/admin/work/inbound"),
    [tick, version],
    onError,
  );
  const rows = data?.rows ?? [];
  const detail = useData(
    () =>
      open === null ? Promise.resolve(null) : api.get<InDetail>(`/api/admin/work/inbound/${open}`),
    [open, tick, version],
    onError,
  );
  // 재고에 연동할 수 있는 건 = 이상없음까지 끝난 건
  const linkable = rows.filter((r) => r.status === "CONFIRMED");
  const chosen = picked.filter((id) => linkable.some((r) => r.inbound_id === id));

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

  const upload = async (list: FileList | File[] | null) => {
    const all = list ? Array.from(list) : [];
    if (!all.length) return;
    const files = await Promise.all(
      all.map(async (f) => ({ filename: f.name, content: await toBase64(f) })),
    );
    await run("서류 읽는 중", async () => {
      const out = await api.post<{ inbound_ids: number[] }>("/api/admin/work/inbound/upload", {
        files,
      });
      if (out?.inbound_ids?.length) setOpen(out.inbound_ids[out.inbound_ids.length - 1]);
    });
  };

  return (
    <div id="view-inbound" className="view">
      <div className="cshead">
        <h2 className="cshead-sub">입고 작업함</h2>
        {linkable.length > 0 && (
          <div className="csacts">
            <button
              type="button"
              className="act"
              onClick={() =>
                setPicked(
                  chosen.length === linkable.length ? [] : linkable.map((r) => r.inbound_id),
                )
              }
            >
              {chosen.length === linkable.length ? "모두 풀기" : `등록한 ${linkable.length}건 모두`}
            </button>
            <button
              type="button"
              className="act go"
              disabled={!!busy || chosen.length === 0}
              onClick={() =>
                void run("재고에 연동하는 중", async () => {
                  const out = await api.post<{ linked: number[]; failed: { why: string }[] }>(
                    "/api/admin/work/inbound/link",
                    { inbound_ids: chosen },
                  );
                  setPicked([]);
                  if (out?.failed?.length) onError(out.failed.map((f) => f.why).join(" / "));
                })
              }
            >
              고른 {chosen.length}건 재고 현황에 연동
            </button>
          </div>
        )}
      </div>

      <div
        className={`box indrop${over ? " over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void upload(e.dataTransfer.files);
        }}
        onPaste={(e) => {
          const files = Array.from(e.clipboardData.files);
          if (files.length) {
            e.preventDefault();
            void upload(files);
          }
        }}
      >
        <b>서류를 여기로 끌어다 놓거나 붙여넣으세요</b>
        <small>거래명세서 · 인보이스 · 영수증 · 입고증 · 납품확인서 (xlsx · docx · pdf)</small>
        <label className="inpick">
          <input
            type="file"
            multiple
            accept=".xlsx,.docx,.pdf"
            onChange={(e) => {
              void upload(e.target.files);
              e.target.value = "";
            }}
          />
          <span className="act">파일에서 고르기</span>
        </label>
      </div>

      <p className="stnote">
        <Say>
          올리면 봇이 읽어 <b>거래별로 정리하고 기록</b>합니다. 에이전트 검수를 받고 <b>이상없음</b>
          을 누르면 입고 서류로 등록되고, 그다음 <b>재고 현황에 연동</b>하면 정상 수량이 재고에
          들어갑니다. 격리·미납은 들어가지 않습니다.
        </Say>
      </p>
      {busy && <p className="empty">{busy}…</p>}

      <div className="inlist">
        {rows.length === 0 && <p className="empty">아직 올린 서류가 없습니다.</p>}
        {rows.map((row) => {
          const [label, tone] = IN_STATUS[row.status] ?? [row.status, "gray" as const];
          return (
            <article
              key={row.inbound_id}
              className={`box incard${open === row.inbound_id ? " on" : ""}`}
            >
              <div className="inrow">
                {row.status === "CONFIRMED" && (
                  <label className="inpickone">
                    <input
                      type="checkbox"
                      checked={picked.includes(row.inbound_id)}
                      aria-label={`${row.transaction_id} 고르기`}
                      onChange={(e) =>
                        setPicked((p) =>
                          e.target.checked
                            ? [...p, row.inbound_id]
                            : p.filter((x) => x !== row.inbound_id),
                        )
                      }
                    />
                  </label>
                )}
                <button
                  type="button"
                  className="inhead"
                  onClick={() => setOpen(open === row.inbound_id ? null : row.inbound_id)}
                >
                  <b>{row.transaction_id}</b>
                  <Chip tone={tone}>{label}</Chip>
                  <span>{row.supplier || "공급처 모름"}</span>
                  <span>
                    서류 {row.files}장 · 품목 {row.items}개 · 정상 {row.accepted}개
                  </span>
                  {row.memo && <span className="inmemo">{row.memo}</span>}
                  <span className="inwhen">{when(row.created_at)}</span>
                </button>
              </div>
              {open === row.inbound_id && detail.data && (
                <InboundBody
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

function InboundBody({
  now,
  busy,
  run,
  onAsk,
  onPaper,
}: {
  now: InDetail;
  busy: string;
  run: (what: string, call: () => Promise<unknown>) => Promise<void>;
  onAsk: (t: { label: string; question: string }) => void;
  onPaper: (p: Paper) => void;
}) {
  const [note, setNote] = useState("");
  const t = now.totals;
  const base = `/api/admin/work/inbound/${now.inbound_id}`;
  const editing = now.status === "DRAFT" || now.status === "REVIEWED";
  const missing = now.lines.filter((l) => !l.part_id).length;
  return (
    <div className="inbody">
      <div className="infiles">
        {now.files.map((f) => (
          <span key={f.file_id} className={`infile ${f.result}`}>
            {f.label}
            <em className="inname">{f.filename}</em>
            {f.result !== "ok" && (
              <>
                <em>· 덜 읽힘</em>
                <button
                  type="button"
                  className="act tiny"
                  disabled={!!busy}
                  onClick={() =>
                    void run("다시 읽는 중", () => api.post(`${base}/reread/${f.file_id}`, {}))
                  }
                >
                  다시 읽기
                </button>
              </>
            )}
          </span>
        ))}
      </div>

      <table className="intable">
        <caption>서류에서 읽은 값과 확정할 값</caption>
        <thead>
          <tr>
            <th scope="col">품목</th>
            <th scope="col">발주</th>
            <th scope="col">실수령</th>
            <th scope="col">정상</th>
            <th scope="col">격리</th>
            <th scope="col">미납</th>
            <th scope="col">단가</th>
            <th scope="col">읽은 자리</th>
          </tr>
        </thead>
        <tbody>
          {now.lines.map((line) => {
            const lack = line.ordered - line.received;
            return (
              <tr key={line.line_id} className={line.rejected || lack ? "odd" : ""}>
                <th scope="row">
                  <b>{line.name || line.item_key}</b>
                  {line.spec && <small>{line.spec}</small>}
                  {!line.part_id && (
                    <>
                      <Chip tone="red">상품 없음</Chip>
                      {editing && (
                        <button
                          type="button"
                          className="act tiny"
                          disabled={!!busy}
                          onClick={() =>
                            void run("상품으로 올리는 중", () =>
                              api.post(`${base}/enroll/${line.line_id}`, {}),
                            )
                          }
                        >
                          상품으로 올리기
                        </button>
                      )}
                    </>
                  )}
                  {line.fixed && <Chip tone="amber">사람이 고침</Chip>}
                </th>
                <td>{line.ordered}</td>
                <td>{line.received}</td>
                <td>
                  {editing ? (
                    <input
                      type="number"
                      min={0}
                      max={line.received || 99999}
                      defaultValue={line.accepted}
                      aria-label={`${line.name} 정상 수량`}
                      onBlur={(e) => {
                        const value = Number(e.target.value);
                        if (value === line.accepted) return;
                        void run("고치는 중", () =>
                          api.post(`${base}/line`, {
                            line_id: line.line_id,
                            accepted: value,
                            rejected: Math.max(0, line.received - value),
                          }),
                        );
                      }}
                    />
                  ) : (
                    line.accepted
                  )}
                </td>
                <td>{line.rejected || "–"}</td>
                <td>{lack > 0 ? lack : lack < 0 ? `초과 ${-lack}` : "–"}</td>
                <td>{line.unit ? won(line.unit) : "–"}</td>
                <td className="inwhere">
                  {[
                    line.where.PO && `발주 ${line.where.PO}`,
                    line.where.RECEIPT && `증빙 ${line.where.RECEIPT}`,
                  ]
                    .filter(Boolean)
                    .join(" · ") || "–"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {now.gaps.length > 0 && (
        <ul className="ingaps">
          {now.gaps.map((gap, at) => (
            <li key={at}>
              <Chip tone={GAP_TONE[gap.kind] ?? "amber"}>{GAP_LABEL[gap.kind] ?? "차이"}</Chip>
              {gap.text}
            </li>
          ))}
        </ul>
      )}

      {now.review && (
        <p className="inreview">
          <b>발주·입고 에이전트 검수</b> {now.review.reason}
          {now.status === "REVIEWED" && (
            <>
              <br />
              <b>원본과 맞는지 확인하고 아래 ‘이상없음’을 눌러 주세요.</b>
            </>
          )}
        </p>
      )}

      <p className="insum">
        발주 {t.ordered} · 실수령 {t.received} · <b>재고에 들어갈 정상 {t.accepted}개</b> · 격리{" "}
        {t.rejected} · 미납 {t.short} · 초과 {t.over}
        <br />
        검수 확정 {won(t.accepted_total ?? 0)} ·{" "}
        {t.payable ? (
          <>지급 승인액 {won(t.payable)}</>
        ) : (
          <b className="warn">지급 승인액 0원 — 명세가 발주·검수와 어긋납니다</b>
        )}
      </p>

      <div className="inact">
        {editing && (
          <button
            type="button"
            className="act"
            disabled={!!busy}
            onClick={() => void run("에이전트가 보는 중", () => api.post(`${base}/review`, {}))}
          >
            에이전트 검수
          </button>
        )}
        {(["RECEIPT_OUT", "INVOICE_CHECK", "PAYMENT_DRAFT"] as const).map((kind) => (
          <span key={kind} className="inpair">
            <button
              type="button"
              className="act"
              disabled={!!busy}
              onClick={() =>
                void run("서류 만드는 중", async () => {
                  const paper = await api.get<Paper>(`${base}/paper/${kind.toLowerCase()}`);
                  if (paper) onPaper(paper);
                })
              }
            >
              {PAPER_LABEL[kind]}
            </button>
            <a className="act tiny" href={`${base}/excel/${kind}`} download title="엑셀로 내려받기">
              xlsx
            </a>
          </span>
        ))}
        <button
          type="button"
          className="act"
          onClick={() =>
            onAsk({
              label: `입고 ${now.transaction_id}`,
              question: `${now.transaction_id} 입고 건을 봐 주세요. 발주 ${t.ordered}개 중 실수령 ${t.received}개, 정상 ${t.accepted}개, 격리 ${t.rejected}개입니다.${now.gaps.length ? ` 차이: ${now.gaps.map((g) => g.text).join(" / ")}` : " 차이는 없습니다."}`,
            })
          }
        >
          에이전트에게 묻기
        </button>
        {editing && (
          <>
            <input
              type="text"
              value={note}
              maxLength={300}
              placeholder="남길 말 (고르기)"
              aria-label="등록·반려에 남길 말"
              onChange={(e) => setNote(e.target.value)}
            />
            <button
              type="button"
              className="act go"
              disabled={!!busy || missing > 0}
              onClick={() => void run("등록하는 중", () => api.post(`${base}/confirm`, { note }))}
            >
              이상없음 · 입고 서류로 등록
            </button>
            <button
              type="button"
              className="act"
              disabled={!!busy}
              onClick={() => void run("반려하는 중", () => api.post(`${base}/reject`, { note }))}
            >
              반려
            </button>
            {missing > 0 && <small>상품이 없는 품목이 {missing}개 있어 등록할 수 없습니다.</small>}
          </>
        )}
        {now.status === "CONFIRMED" && (
          <button
            type="button"
            className="act go"
            disabled={!!busy}
            onClick={() => void run("재고에 연동하는 중", () => api.post(`${base}/link`, {}))}
          >
            재고 현황에 연동 · 정상 {t.accepted}개
          </button>
        )}
        {now.status === "LINKED" && (
          <small>재고 연동 끝 · 정상 {t.accepted}개가 재고에 들어갔습니다.</small>
        )}
        {now.status === "REJECTED" && <small>반려함 · {when(now.decided_at ?? "")}</small>}
      </div>
    </div>
  );
}
