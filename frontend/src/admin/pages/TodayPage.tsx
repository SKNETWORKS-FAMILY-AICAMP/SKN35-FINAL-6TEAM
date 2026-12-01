import { useEffect, useState } from "react";
import type { AdminDomain, AdminSession } from "../../features/pc-consult/seller/adminSession";
import { useAdminResource } from "../api/useAdminResource";
import { Panel, ResourceView, StatusText } from "../components/AdminParts";
import { formatClock, formatCount } from "../format";
import type { AdminDomainConfig } from "../domain/adminDomains";
import type { AdminPage } from "./adminMenu";
import { countOf, provenanceText, type CatalogHealth } from "./catalogText";

type ServerHealth = { status: "ok" | "degraded"; database: string } | "unreachable" | null;

/** 로그인 없이 열리는 서버 상태 확인. 관리자 세션과 무관하다. */
function useServerHealth() {
  const [health, setHealth] = useState<{ value: ServerHealth; at: number }>({
    value: null,
    at: 0,
  });
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/health", { cache: "no-store", signal: controller.signal })
      .then((response) => (response.ok ? response.json() : "unreachable"))
      .then((value) => setHealth({ value, at: Date.now() }))
      .catch(() => {
        if (!controller.signal.aborted) setHealth({ value: "unreachable", at: Date.now() });
      });
    return () => controller.abort();
  }, []);
  return health;
}

export function TodayPage({
  domain,
  config,
  session,
  onAccessLost,
  onOpen,
}: {
  domain: AdminDomain;
  config: AdminDomainConfig;
  session: AdminSession;
  onAccessLost: (status: number) => void;
  onOpen: (page: AdminPage) => void;
}) {
  const server = useServerHealth();
  const catalog = useAdminResource<CatalogHealth>(
    domain,
    config.connected.catalogHealth ? "/catalog/health" : null,
    { onAccessLost },
  );
  const summary = useAdminResource<unknown>(
    domain,
    config.connected.consultations ? "/consultations/summary" : null,
    { onAccessLost, pollMs: 15_000 },
  );
  const today = new Date().toLocaleDateString("ko-KR", {
    month: "long",
    day: "numeric",
    weekday: "short",
  });
  const recorderOff = !config.connected.consultations || summary.state.status === "unavailable";
  const itemCount =
    "catalog_item_count" in session && typeof session.catalog_item_count === "number"
      ? session.catalog_item_count
      : null;

  return (
    <div className="adm-page">
      <header className="adm-page-head">
        <h2>오늘 처리할 일</h2>
        <p>
          {today} · {config.label}
        </p>
      </header>
      <div className="adm-desk">
        <div className="adm-desk-main">
          <Panel title="지금 사람이 처리할 일" className="adm-queue">
            {recorderOff ? (
              <div className="adm-state adm-state-pending">
                <p>
                  {config.connected.consultations
                    ? "처리할 일을 모으려면 상담 기록 저장이 켜져 있어야 합니다. 지금 상담은 서버 메모리에만 남아 이 화면에서 셀 수 없습니다."
                    : "이 업종은 아직 AI 상담이 연결되지 않아 사람에게 넘어오는 일이 생기지 않습니다."}
                </p>
                <p>
                  발주 확정, 고객 차단, 견적 합계 불일치처럼 사람이 정할 일은 AI 가 스스로 확정하지
                  않고 승인함으로 보냅니다.
                </p>
                <div className="adm-actions">
                  <button type="button" className="adm-button" onClick={() => onOpen("handoffs")}>
                    인계·이슈 보기
                  </button>
                  <button type="button" className="adm-button" onClick={() => onOpen("approvals")}>
                    승인함 보기
                  </button>
                </div>
              </div>
            ) : (
              <ResourceView state={summary.state} onRetry={summary.reload} unavailable={null}>
                {() => <p className="adm-state">처리할 일이 없습니다.</p>}
              </ResourceView>
            )}
          </Panel>
          <Panel title="AI 가 한 일" meta="오늘 기록된 실행 기준">
            {recorderOff ? (
              <p className="adm-state adm-state-pending">
                {config.connected.consultations
                  ? "실행 기록이 아직 저장되지 않아 오늘 처리한 상담·검증·견적 수를 셀 수 없습니다. 0건이 아니라 미측정입니다."
                  : "이 업종에는 아직 AI 상담 실행이 없습니다."}
              </p>
            ) : (
              <ResourceView state={summary.state} onRetry={summary.reload} unavailable={null}>
                {() => null}
              </ResourceView>
            )}
          </Panel>
        </div>
        <aside className="adm-desk-side" aria-label="서비스와 데이터 상태">
          <Panel title="서비스 상태">
            <ul className="adm-checks">
              <li>
                <span>상품 DB</span>
                {server.value === null ? (
                  <StatusText tone="run">확인 중</StatusText>
                ) : server.value === "unreachable" ? (
                  <StatusText tone="fail">서버 응답 없음</StatusText>
                ) : server.value.database === "ok" ? (
                  <StatusText tone="ok">연결됨</StatusText>
                ) : (
                  <StatusText tone="fail">연결 안 됨</StatusText>
                )}
                {server.at > 0 && <small>{formatClock(server.at)}</small>}
              </li>
              <li>
                <span>상담 기록 저장</span>
                {!config.connected.consultations ? (
                  <StatusText tone="idle">상담 연결 전</StatusText>
                ) : recorderOff ? (
                  <StatusText tone="idle">꺼짐</StatusText>
                ) : summary.state.status === "ready" ? (
                  <StatusText tone="ok">켜짐</StatusText>
                ) : (
                  <StatusText tone="run">확인 중</StatusText>
                )}
              </li>
              <li>
                <span>승인 처리</span>
                <StatusText tone="idle">연결 전</StatusText>
              </li>
            </ul>
          </Panel>
          <Panel
            title="상품 데이터"
            meta={
              <button type="button" className="adm-link" onClick={() => onOpen("catalog")}>
                자세히
              </button>
            }
          >
            {config.connected.catalogHealth ? (
              <ResourceView state={catalog.state} onRetry={catalog.reload} unavailable={null}>
                {(data) => (
                  <dl className="adm-mini">
                    <div>
                      <dt>{config.itemNoun}</dt>
                      <dd className="adm-num">{formatCount(data.total)}개</dd>
                    </div>
                    <div>
                      <dt>가격</dt>
                      <dd>
                        {data.price_status
                          .map((item) => `${provenanceText(item.value)} ${formatCount(item.count)}`)
                          .join(", ")}
                      </dd>
                    </div>
                    <div>
                      <dt>검증</dt>
                      <dd>
                        {countOf(data.data_status, "unverified") > 0
                          ? `미검증 ${formatCount(countOf(data.data_status, "unverified"))}`
                          : "미검증 없음"}
                      </dd>
                    </div>
                    <div>
                      <dt>환율 기준일</dt>
                      <dd>{data.fx_date_max ?? "기록 없음"}</dd>
                    </div>
                  </dl>
                )}
              </ResourceView>
            ) : (
              <dl className="adm-mini">
                <div>
                  <dt>등록 {config.itemNoun}</dt>
                  <dd className="adm-num">
                    {itemCount === null ? "미측정" : `${formatCount(itemCount)}개`}
                  </dd>
                </div>
              </dl>
            )}
          </Panel>
        </aside>
      </div>
    </div>
  );
}
