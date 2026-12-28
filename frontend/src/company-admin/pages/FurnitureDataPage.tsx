import { Say } from "../ui";
import { adminMode, api } from "../api";
import { useData } from "../useData";
import type { PageProps } from "../AdminApp";

type Row = {
  catalog_item_id?: number;
  name?: string;
  sku?: string;
  category?: string;
  price?: number;
  stock?: number;
  request_id?: string;
  quote_id?: string;
  status?: string;
  total_amount?: number;
  requested_at?: string;
};
export function FurnitureDataPage({
  kind,
  tick,
  onError,
}: PageProps & { kind: "catalog" | "purchases" }) {
  const { data } = useData(
    () => api.get<Row[]>(`/api/admin/interior/${kind}`),
    [kind, tick],
    onError,
  );
  // 팀 모드의 재고 숫자는 사본이라 방금 고친 값과 다를 수 있다. 가구 재고 탭에서만 보여 준다.
  const showStock = adminMode !== "team";
  return (
    <section className="adm-panel">
      <h2>
        {kind === "purchases" ? "가구 구매 요청" : showStock ? "가구 상품·재고" : "가구 상품 정보"}
      </h2>
      <p>
        <Say>
          가구 도메인에서 기록한 자료입니다.
          {kind === "purchases" && " 구매 요청 상태이며 결제 완료를 뜻하지 않습니다."}
        </Say>
      </p>
      {data === null ? (
        <p>불러오는 중…</p>
      ) : !data?.length ? (
        <p>기록된 자료가 없습니다.</p>
      ) : (
        <>
          <p>총 {data.length.toLocaleString()}건</p>
          <table>
            <thead>
              <tr>
                {(kind === "catalog"
                  ? ["상품", "SKU", "분류", "가격", ...(showStock ? ["재고"] : [])]
                  : ["요청 번호", "견적 번호", "상태", "견적 금액", "요청 시각"]
                ).map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.catalog_item_id ?? row.request_id}>
                  {(kind === "catalog"
                    ? [
                        row.name,
                        row.sku,
                        row.category,
                        row.price?.toLocaleString(),
                        ...(showStock ? [row.stock] : []),
                      ]
                    : [
                        row.request_id,
                        row.quote_id,
                        row.status,
                        row.total_amount?.toLocaleString(),
                        row.requested_at,
                      ]
                  ).map((v, i) => (
                    <td key={i}>{v ?? "—"}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
