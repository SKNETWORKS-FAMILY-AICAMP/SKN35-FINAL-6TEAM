// 발급 서류 인쇄판 (2026-12-30). PDF 라이브러리를 더하지 않고, 서식 그대로 그려
// 브라우저 인쇄(PDF 로 저장)로 낸다. 한글이 깨지지 않고 의존성이 늘지 않는다.
import { useEffect } from "react";
import { won } from "../format";

export type Paper = {
  kind: string;
  label: string;
  draft: boolean;
  transaction_id: string;
  order_no: string;
  supplier: string;
  storefront: string;
  memo: string;
  issued_at: string;
  decided_at: string | null;
  lines: {
    name: string;
    spec: string;
    item_key: string;
    ordered: number;
    received: number;
    accepted: number;
    rejected: number;
    short: number;
    unit: number;
    amount: number;
    invoiced: number;
    invoice_unit: number;
  }[];
  totals: Record<string, number | boolean | null>;
  gaps: string[];
  review: { reason: string; created_at: string } | null;
};

const SHOP: Record<string, string> = { pc: "PC 하드웨어", interior: "인테리어" };

/** 발급 서류 한 장. 닫기 전까지 화면을 덮는다. */
export function PaperSheet({ paper, onClose }: { paper: Paper; onClose: () => void }) {
  useEffect(() => {
    const shut = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", shut);
    return () => window.removeEventListener("keydown", shut);
  }, [onClose]);

  const t = paper.totals as Record<string, number>;
  const invoice = paper.kind === "INVOICE_CHECK";
  const pay = paper.kind === "PAYMENT_DRAFT";

  return (
    <div className="pprwrap" role="dialog" aria-modal="true" aria-label={paper.label}>
      <div className="pprbar no-print">
        <b>{paper.label}</b>
        <button type="button" className="act" onClick={() => window.print()}>
          인쇄 (PDF 로 저장)
        </button>
        <button type="button" className="act" onClick={onClose}>
          닫기
        </button>
      </div>
      <article className="ppr">
        <header>
          <h1>
            {paper.label}
            {paper.draft && <span className="pprstamp">초안</span>}
          </h1>
          <p>BUILDWISE {SHOP[paper.storefront] ?? paper.storefront}</p>
        </header>
        <table className="pprhead">
          <tbody>
            <tr>
              <th scope="row">공통 거래 번호</th>
              <td>{paper.transaction_id}</td>
              <th scope="row">발주 번호</th>
              <td>{paper.order_no || "–"}</td>
            </tr>
            <tr>
              <th scope="row">공급처</th>
              <td>{paper.supplier || "–"}</td>
              <th scope="row">발급 시각</th>
              <td>{paper.issued_at}</td>
            </tr>
            {paper.memo && (
              <tr>
                <th scope="row">건 요약</th>
                <td colSpan={3}>{paper.memo}</td>
              </tr>
            )}
          </tbody>
        </table>

        <table className="pprlines">
          <thead>
            <tr>
              <th scope="col">품목</th>
              <th scope="col">품목 키</th>
              <th scope="col">발주</th>
              {!pay && <th scope="col">실수령</th>}
              <th scope="col">정상</th>
              {!pay && <th scope="col">격리</th>}
              {!pay && <th scope="col">미납</th>}
              {invoice && <th scope="col">청구</th>}
              <th scope="col">단가</th>
              {invoice && <th scope="col">명세 단가</th>}
              <th scope="col">금액</th>
            </tr>
          </thead>
          <tbody>
            {paper.lines.map((line) => (
              <tr key={line.item_key || line.name}>
                <th scope="row">
                  {line.name}
                  {line.spec && <small> / {line.spec}</small>}
                </th>
                <td>{line.item_key || "–"}</td>
                <td>{line.ordered}</td>
                {!pay && <td>{line.received}</td>}
                <td>{line.accepted}</td>
                {!pay && <td>{line.rejected || "–"}</td>}
                {!pay && <td>{line.short || "–"}</td>}
                {invoice && (
                  <td className={line.invoiced !== line.accepted ? "bad" : ""}>
                    {line.invoiced || "–"}
                  </td>
                )}
                <td>{line.unit ? won(line.unit) : "–"}</td>
                {invoice && (
                  <td className={line.invoice_unit && line.invoice_unit !== line.unit ? "bad" : ""}>
                    {line.invoice_unit ? won(line.invoice_unit) : "–"}
                  </td>
                )}
                <td>{won(line.amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" colSpan={2}>
                검수 확정 합계
              </th>
              <td>{t.ordered}</td>
              {!pay && <td>{t.received}</td>}
              <td>{t.accepted}</td>
              {!pay && <td>{t.rejected || "–"}</td>}
              {!pay && <td>{t.short || "–"}</td>}
              {invoice && <td>–</td>}
              <td>–</td>
              {invoice && <td>–</td>}
              <td>{won(t.accepted_total ?? 0)}</td>
            </tr>
          </tfoot>
        </table>

        {pay && (
          <table className="pprhead">
            <tbody>
              <tr>
                <th scope="row">검수 확정 공급가액</th>
                <td>{won(t.accepted_total ?? 0)}</td>
                <th scope="row">부가세</th>
                <td>{won(Math.round((t.accepted_total ?? 0) * 0.1))}</td>
              </tr>
              <tr>
                <th scope="row">지급 승인액</th>
                <td colSpan={3}>
                  {t.payable ? (
                    won(t.payable)
                  ) : (
                    <b className="bad">0원 — 명세가 발주·검수와 어긋나 지급을 막았습니다</b>
                  )}
                </td>
              </tr>
            </tbody>
          </table>
        )}

        {paper.gaps.length > 0 && (
          <section className="pprnote">
            <h2>검수에서 찾은 차이</h2>
            <ul>
              {paper.gaps.map((gap, at) => (
                <li key={at}>{gap}</li>
              ))}
            </ul>
          </section>
        )}
        {paper.review && (
          <section className="pprnote">
            <h2>에이전트 검수 의견</h2>
            <p>{paper.review.reason}</p>
          </section>
        )}

        <table className="pprsign">
          <tbody>
            <tr>
              <th scope="row">검수</th>
              <td />
              <th scope="row">승인</th>
              <td />
            </tr>
          </tbody>
        </table>
        <p className="pprfoot">
          이 서류는 BUILDWISE 어드민이 올라온 서류에서 읽은 값으로 만들었습니다
          {paper.draft && " · 아직 승인하지 않은 초안입니다"}
          {paper.decided_at && ` · 승인 ${paper.decided_at}`}
        </p>
      </article>
    </div>
  );
}
