import { useEffect, useRef, useState } from "react";
import { PURPOSE_LABELS } from "../data/demoRules";
import { CATEGORY_LABELS, won, type Purchase, type Survey } from "../types";
import { Modal } from "./ui";

const PAGE_SIZE = 10;

type Load = (offset: number, limit: number) => Promise<Purchase[]>;

export function PurchaseHistory({
  load,
  onClose,
  onUse,
}: {
  load: Load;
  onClose: () => void;
  onUse: (owned: Survey["owned"]) => void;
}) {
  return (
    <Modal title="구매 내역" onClose={onClose}>
      <PurchaseList load={load} onUse={onUse} />
    </Modal>
  );
}

export function PurchaseList({
  load,
  onUse,
  onExpired,
}: {
  load: Load;
  /** 상담 중에 열었을 때만 지난 구성을 가져다 쓴다 */
  onUse?: (owned: Survey["owned"]) => void;
  /** 로그인이 끝났다는 답을 받으면 부른다. 없으면 안내 문구만 보인다 */
  onExpired?: () => void;
}) {
  const [page, setPage] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [rows, setRows] = useState<Purchase[] | null>(null);
  const [error, setError] = useState("");
  const [expired, setExpired] = useState(false);
  const expiredHandler = useRef(onExpired);
  expiredHandler.current = onExpired;
  useEffect(() => {
    let active = true;
    setRows(null);
    setError("");
    setExpired(false);
    load(page * PAGE_SIZE, PAGE_SIZE + 1).then(
      (data) => {
        if (active) setRows(data);
      },
      (failure: unknown) => {
        if (!active) return;
        if ((failure as { status?: number } | null)?.status === 401) {
          if (expiredHandler.current) expiredHandler.current();
          else setExpired(true);
          return;
        }
        setError(failure instanceof Error ? failure.message : "구매 내역을 불러오지 못했습니다.");
      },
    );
    return () => {
      active = false;
    };
  }, [load, page, attempt]);
  return (
    <>
      {expired ? (
        <p role="alert">로그인이 끝났습니다. 다시 로그인해 주세요.</p>
      ) : error ? (
        <div role="alert">
          {error}{" "}
          <button type="button" onClick={() => setAttempt((v) => v + 1)}>
            다시 시도
          </button>
        </div>
      ) : !rows ? (
        <p role="status">구매 내역을 불러오는 중입니다.</p>
      ) : !rows.length ? (
        <p>아직 구매 내역이 없습니다.</p>
      ) : null}
      {rows?.slice(0, PAGE_SIZE).map((row) => (
        <section className="pc-panel" key={row.quote_id}>
          <h3>
            {row.survey.mode === "new" ? "신규 조립" : "부품 교체"} · {won(row.total_amount)}
          </h3>
          <p>
            구매 동의{" "}
            <time dateTime={row.agreed_at}>{new Date(row.agreed_at).toLocaleString("ko-KR")}</time>
          </p>
          <small>견적 번호 {row.quote_id}</small>
          <p>
            상담 예산 {won(row.survey.budget)} ·{" "}
            {row.survey.purposes.map((p) => PURPOSE_LABELS[p]).join(" · ")}
          </p>
          <ul className="pc-summary-list">
            {row.items.map((item) => (
              <li key={item.source_key}>
                <span>
                  {CATEGORY_LABELS[item.category]} · {item.part_name_snapshot} × {item.quantity}
                </span>
                <strong>{won(item.unit_price * item.quantity)}</strong>
              </li>
            ))}
          </ul>
          {onUse && (
            <button
              className="pc-button pc-secondary"
              type="button"
              onClick={() =>
                onUse(
                  Object.fromEntries(
                    Object.entries(row.configuration).map(([category, item]) => [
                      category,
                      { ...item, part: null },
                    ]),
                  ),
                )
              }
            >
              이 구성으로 부품 교체 상담
            </button>
          )}
        </section>
      ))}
      <div className="pc-actions">
        {page > 0 && (
          <button type="button" onClick={() => setPage((p) => p - 1)}>
            이전
          </button>
        )}
        {rows && rows.length > PAGE_SIZE && (
          <button type="button" onClick={() => setPage((p) => p + 1)}>
            다음
          </button>
        )}
      </div>
    </>
  );
}
