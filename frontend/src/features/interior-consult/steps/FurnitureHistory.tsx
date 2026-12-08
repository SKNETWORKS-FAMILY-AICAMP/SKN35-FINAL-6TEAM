import { useEffect, useState } from "react";
import { Modal } from "../../pc-consult/components/ui";
import { SourceError, type Purchase, type InteriorSource } from "../data/source";
import { cm, won } from "../types";

export function FurnitureHistory({
  load,
  onExpired,
  onClose,
}: {
  load: NonNullable<InteriorSource["purchases"]>;
  onExpired: () => void;
  onClose: () => void;
}) {
  const [page, setPage] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [rows, setRows] = useState<Purchase[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setRows(null);
    setError("");
    load(page * 10, 11)
      .then((data) => {
        if (active) setRows(data);
      })
      .catch((failure: unknown) => {
        if (!active) return;
        if (failure instanceof SourceError && failure.status === 401) return onExpired();
        setError("구매 내역을 불러올 수 없습니다.");
      });
    return () => {
      active = false;
    };
  }, [load, onExpired, page, attempt]);
  return (
    <Modal title="마이페이지 · 구매 내역" onClose={onClose}>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button type="button" onClick={() => setAttempt((n) => n + 1)}>
            다시 시도
          </button>
        </p>
      ) : !rows ? (
        <p role="status">구매 내역을 불러오는 중입니다.</p>
      ) : (
        !rows.length && <p>아직 구매 내역이 없습니다.</p>
      )}
      {rows?.slice(0, 10).map((r) => (
        <section key={r.quote_id} className="pc-panel">
          <h3>
            가구 {r.items.reduce((sum, i) => sum + i.quantity, 0)}개 · {won(r.total_amount)}
          </h3>
          <p>
            <time dateTime={r.agreed_at}>{new Date(r.agreed_at).toLocaleString("ko-KR")}</time> · 방{" "}
            {cm(r.room_mm[0])} × {cm(r.room_mm[1])}cm
          </p>
          <small>견적 번호 {r.quote_id}</small>
          <ul>
            {r.items.map((i) => (
              <li key={i.sku}>
                {i.name} ·{" "}
                {i.quantity > 1 ? `${won(i.unit_price)} × ${i.quantity}` : won(i.unit_price)}
              </li>
            ))}
          </ul>
        </section>
      ))}
      {page > 0 && (
        <button type="button" onClick={() => setPage((p) => p - 1)}>
          이전
        </button>
      )}
      {rows && rows.length > 10 && (
        <button type="button" onClick={() => setPage((p) => p + 1)}>
          다음
        </button>
      )}
    </Modal>
  );
}
