import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { formatClock, formatCount, percent } from "../format";
import { countOf, provenanceText, type CatalogHealth } from "./catalogText";
import { categoryLabel, categoryOrder, type AdminDomainConfig } from "../domain/adminDomains";

export function CatalogPage({
  domain,
  config,
  onAccessLost,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  onAccessLost: (status: number) => void;
}) {
  const { state, reload } = useAdminResource<CatalogHealth>(domain, "/catalog/health", {
    onAccessLost,
  });
  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>상품 데이터</h2>
        <p>
          AI 상담원이 추천과 견적에 쓰는 {config.itemNoun} 데이터가 얼마나 채워져 있는지 봅니다.
        </p>
      </header>
      <ResourceView
        state={state}
        onRetry={reload}
        unavailable={<p>이 업종의 상품 데이터 상태는 아직 연결되지 않았습니다.</p>}
      >
        {(data) => <CatalogBody data={data} config={config} />}
      </ResourceView>
    </div>
  );
}

function CatalogBody({ data, config }: { data: CatalogHealth; config: AdminDomainConfig }) {
  const testPrices = countOf(data.price_status, "test");
  const unverified = countOf(data.data_status, "unverified");
  const reviewKnown = data.categories.every((item) => item.reviewed !== null);
  const reviewed = data.categories.reduce((sum, item) => sum + (item.reviewed ?? 0), 0);
  const categories = [...data.categories].sort(
    (a, b) => categoryOrder(config, a.category) - categoryOrder(config, b.category),
  );
  const fxDate =
    data.fx_date_min === data.fx_date_max
      ? data.fx_date_min
      : `${data.fx_date_min} ~ ${data.fx_date_max}`;
  return (
    <>
      <dl className="adm-facts" aria-label="상품 데이터 요약">
        <div>
          <dt>연결된 {config.itemNoun}</dt>
          <dd className="adm-num">{formatCount(data.total)}개</dd>
        </div>
        <div>
          <dt>가격 기준</dt>
          <dd>
            {data.price_basis.map((item) => provenanceText(item.value)).join(", ") || "기록 없음"}
          </dd>
        </div>
        <div>
          <dt>환율 기준일</dt>
          <dd>{fxDate ?? "기록 없음"}</dd>
        </div>
        <div>
          <dt>출처</dt>
          <dd>{data.source}</dd>
        </div>
        <div>
          <dt>확인한 때</dt>
          <dd>{formatClock(data.checked_at)}</dd>
        </div>
      </dl>
      {data.provenance_note && <p className="adm-small">{data.provenance_note}</p>}
      {(testPrices > 0 || unverified > 0) && (
        <div className="adm-callout" role="note">
          <StatusText tone="attn">실제 판매가로 쓰기 전에 확인이 필요합니다</StatusText>
          <ul>
            {testPrices > 0 && (
              <li>
                가격 {formatCount(testPrices)}개가 시험 가격입니다. 달러 참고가를 환율로 바꾼 값이라
                매장 판매가와 다를 수 있습니다.
              </li>
            )}
            {unverified > 0 && (
              <li>
                {formatCount(unverified)}개가 미검증 상태입니다.{" "}
                {reviewKnown
                  ? `사람이 확인한 칸이 있는 ${config.itemNoun}은 ${formatCount(reviewed)}개입니다.`
                  : `${config.itemNoun}마다 사람이 확인한 기록은 저장돼 있지 않습니다.`}
              </li>
            )}
          </ul>
        </div>
      )}
      <Panel title="분류별 채움 상태" meta={`${categories.length}개 분류`}>
        <div className="adm-table-wrap" tabIndex={0} role="region" aria-label="분류별 채움 상태">
          <table className="adm-table" aria-label="분류별 채움 상태">
            <thead>
              <tr>
                <th scope="col">분류</th>
                <th scope="col" className="adm-num">
                  {config.itemNoun} 수
                </th>
                <th scope="col" className="adm-num">
                  가격
                </th>
                <th scope="col" className="adm-num">
                  재고 확인
                </th>
                <th scope="col" className="adm-num">
                  재고 있음
                </th>
                <th scope="col" className="adm-num">
                  이미지
                </th>
                <th scope="col" className="adm-num">
                  사람 확인
                </th>
              </tr>
            </thead>
            <tbody>
              {categories.map((item) => (
                <tr key={item.category}>
                  <th scope="row">{categoryLabel(config, item.category)}</th>
                  <td className="adm-num">{formatCount(item.total)}</td>
                  <td className="adm-num">{percent(item.priced, item.total)}</td>
                  <td className="adm-num">{percent(item.stock_known, item.total)}</td>
                  <td className="adm-num">{percent(item.in_stock, item.total)}</td>
                  <td className="adm-num">{percent(item.with_image, item.total)}</td>
                  <td className="adm-num">
                    {item.reviewed === null ? "기록 없음" : formatCount(item.reviewed)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      {(data.compatibility.length > 0 || data.revisions.length > 0) && (
        <div className="adm-two">
          <Panel title="호환 근거" meta={`${config.itemNoun} 두 개 사이의 확인 기록`}>
            {data.compatibility.length === 0 ? (
              <p className="adm-state">이 업종은 호환 근거를 쓰지 않습니다.</p>
            ) : (
              <ul className="adm-bars">
                {data.compatibility.map((item) => (
                  <li key={item.value ?? "none"}>
                    <span>{provenanceText(item.value)}</span>
                    <span className="adm-num">{formatCount(item.count)}건</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="데이터 판" meta="같은 판이면 같은 수집 결과">
            {data.revisions.length === 0 ? (
              <p className="adm-state">판 기록이 없습니다.</p>
            ) : (
              <ul className="adm-bars">
                {data.revisions.map((item) => (
                  <li key={item.value ?? "none"}>
                    <code>{item.value ? item.value.slice(0, 12) : "기록 없음"}</code>
                    <span className="adm-num">{formatCount(item.count)}개</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      )}
    </>
  );
}
