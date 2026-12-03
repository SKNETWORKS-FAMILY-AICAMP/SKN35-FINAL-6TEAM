import { useCallback, useEffect, useState } from "react";
import {
  getAdminSession,
  isAdminAccessError,
  requestAdmin,
  type AdminDomain,
  type AdminSession,
} from "../../features/pc-consult/seller/adminSession";
import { StockList } from "../../features/pc-consult/seller/StockWorkspace";
import "../../features/pc-consult/seller/stockWorkspace.css";
import { ADMIN_DOMAINS, PREVIEW_DOMAINS } from "../domain/adminDomains";
import { isPreview, preparePreview } from "../api/transport";
import "../components/admin.css";
import "../components/admin-kit.css";
import { CatalogPage } from "./CatalogPage";
import { ConsultationsPage } from "./ConsultationsPage";
import { HandoffsPage } from "./HandoffsPage";
import { ApprovalsPage } from "./ApprovalsPage";
import { CustomersPage, FeedbackPage } from "./CustomerPages";
import { RunsPage, StaffPage } from "./OperationsPages";
import { QualityPage, VoicePage } from "./QualityPages";
import { OrdersPage, QuotesPage, SalesPage } from "./SalesPages";
import { DocumentsPage, PolicyPage } from "./SettingsPages";
import { TodayPage } from "./TodayPage";
import {
  MENU_GROUPS,
  detailFromHash,
  isConnected,
  pageFromHash,
  type AdminPage,
} from "./adminMenu";

const INCLUDE_TEST_KEY = "bw-admin-include-test";

/** 보는 사람 브라우저에만 남기는 편의 설정. 막혀 있으면 기본값(꺼짐)으로 둔다. */
function readIncludeTest() {
  try {
    return window.localStorage.getItem(INCLUDE_TEST_KEY) === "1";
  } catch {
    return false;
  }
}

function saveIncludeTest(value: boolean) {
  try {
    window.localStorage.setItem(INCLUDE_TEST_KEY, value ? "1" : "0");
  } catch {
    // 저장하지 못해도 이번 화면에서는 그대로 쓴다.
  }
}

interface AdminConsoleProps {
  domain: AdminDomain;
  initialSession?: AdminSession;
  onLoginRequired: (message?: string) => void;
  onLogout: () => void;
}

export function AdminConsole({
  domain,
  initialSession,
  onLoginRequired,
  onLogout,
}: AdminConsoleProps) {
  const [restoredSession, setRestoredSession] = useState<AdminSession | null>(null);
  const [restoreError, setRestoreError] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [accessLost, setAccessLost] = useState(false);
  const [page, setPage] = useState<AdminPage>(() => pageFromHash(window.location.hash));
  const [detailId, setDetailId] = useState<string | null>(() =>
    detailFromHash(window.location.hash),
  );
  const [includeTest, setIncludeTest] = useState(readIncludeTest);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [previewReady, setPreviewReady] = useState(() => !(import.meta.env.DEV && isPreview()));
  const preview = import.meta.env.DEV && isPreview();
  const config = preview ? PREVIEW_DOMAINS[domain] : ADMIN_DOMAINS[domain];
  const session = accessLost ? null : (initialSession ?? restoredSession);

  const loseAccess = useCallback(
    (status: number) => {
      setAccessLost(true);
      onLoginRequired(
        status === 403
          ? "이 기업의 관리자 화면을 볼 권한이 없습니다."
          : "로그인이 만료되었습니다. 다시 로그인해 주세요.",
      );
    },
    [onLoginRequired],
  );

  useEffect(() => {
    const sync = () => {
      setPage(pageFromHash(window.location.hash));
      setDetailId(detailFromHash(window.location.hash));
    };
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  useEffect(() => {
    if (previewReady) return;
    void preparePreview().then(() => setPreviewReady(true));
  }, [previewReady]);

  useEffect(() => {
    if (initialSession || !previewReady) return;
    const controller = new AbortController();
    async function restore() {
      try {
        const verified = await getAdminSession(domain, controller.signal);
        if (!controller.signal.aborted) setRestoredSession(verified);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isAdminAccessError(error)) {
          if (error.status === 401) onLoginRequired();
          else loseAccess(error.status);
        } else {
          setRestoreError(true);
        }
      }
    }
    void restore();
    return () => controller.abort();
  }, [domain, initialSession, loseAccess, onLoginRequired, restoreAttempt, previewReady]);

  function go(next: AdminPage, id: string | null) {
    setMenuOpen(false);
    setPage(next);
    setDetailId(id);
    const base = window.location.hash.split("/")[0] || `#admin-${domain}`;
    const target = next === "today" ? base : `${base}/${next}${id ? `/${id}` : ""}`;
    if (window.location.hash !== target) window.history.pushState(null, "", target);
  }

  function open(next: AdminPage) {
    go(next, null);
  }

  function openConsultation(id: string | null) {
    go("consultations", id);
  }

  function navigate(next: AdminPage, id?: string | null) {
    go(next, id ?? null);
  }

  async function logout() {
    if (loggingOut) return;
    setLogoutError(false);
    setLoggingOut(true);
    try {
      await requestAdmin(domain, "/session", { method: "DELETE" });
      onLogout();
    } catch (error) {
      if (isAdminAccessError(error)) loseAccess(error.status);
      else setLogoutError(true);
    } finally {
      setLoggingOut(false);
    }
  }

  if (!session) {
    return (
      <main className="adm-console adm-console-wait">
        {restoreError ? (
          <section className="adm-panel adm-state adm-state-error" aria-label="관리자 연결">
            <p role="alert">관리자 세션을 확인하지 못했습니다.</p>
            <button
              type="button"
              className="adm-button"
              onClick={() => {
                setRestoreError(false);
                setRestoreAttempt((previous) => previous + 1);
              }}
            >
              다시 시도
            </button>
          </section>
        ) : (
          <p className="adm-state" role="status">
            관리자 세션을 확인하고 있습니다.
          </p>
        )}
      </main>
    );
  }

  return (
    <div className="adm-console">
      <header className="adm-top">
        <div className="adm-brand">
          <span className="adm-brand-mark" aria-hidden="true">
            <svg viewBox="0 0 28 28" width="24" height="24" shapeRendering="crispEdges">
              <path d="M4 4h8v8H4Zm12 0h8v8h-8ZM4 16h8v8H4Z" fill="currentColor" />
              <path d="M16 16h4v4h4v4h-8Z" fill="#c5dcae" />
            </svg>
          </span>
          <span className="adm-wordmark">BUILDWISE</span>
          <h1>관리자 화면</h1>
        </div>
        <div className="adm-top-company">
          <strong>{session.company_name}</strong>
          <span>{config.label}</span>
        </div>
        {config.connected.consultations && (
          <button
            type="button"
            className="adm-toggle"
            aria-pressed={includeTest}
            onClick={() => {
              setIncludeTest(!includeTest);
              saveIncludeTest(!includeTest);
            }}
          >
            시험 기록 보기
          </button>
        )}
        <button
          type="button"
          className="adm-menu-toggle"
          aria-expanded={menuOpen}
          aria-controls="adm-nav"
          onClick={() => setMenuOpen(!menuOpen)}
        >
          메뉴
        </button>
        <button
          type="button"
          className="adm-button adm-logout"
          onClick={() => void logout()}
          disabled={loggingOut}
        >
          {loggingOut ? "로그아웃 중" : "로그아웃"}
        </button>
      </header>
      {preview && (
        <p className="adm-preview-band" role="note">
          <strong>화면 견본</strong> 예시 데이터입니다. 실제 기업·고객·판매가 아니고, 바꾼 값은 이
          탭에서만 남습니다. 개발 서버에서만 보입니다.{" "}
          <a href={window.location.pathname + window.location.hash}>실제 화면으로</a>
        </p>
      )}
      {logoutError && (
        <p className="adm-banner" role="alert">
          로그아웃을 확인하지 못했습니다. 다시 시도해 주세요.
        </p>
      )}
      <div className="adm-body">
        <nav
          id="adm-nav"
          className={`adm-nav${menuOpen ? " adm-nav-open" : ""}`}
          aria-label="관리자 메뉴"
        >
          {MENU_GROUPS.map((group) => (
            <div className="adm-nav-group" key={group.label ?? "home"}>
              {group.label && <p className="adm-nav-label">{group.label}</p>}
              <ul>
                {group.items.map((item) => {
                  const ready = preview || isConnected(item.id, config);
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        aria-current={page === item.id ? "page" : undefined}
                        onClick={() => open(item.id)}
                      >
                        {item.label}
                        {!ready && <span className="adm-nav-tag">연결 전</span>}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
        <main className="adm-main" id="adm-main">
          {page === "today" ? (
            <TodayPage
              domain={domain}
              config={config}
              session={session}
              includeTest={includeTest}
              onAccessLost={loseAccess}
              onOpen={open}
              onOpenConsultation={openConsultation}
            />
          ) : page === "consultations" ? (
            <ConsultationsPage
              domain={domain}
              config={config}
              includeTest={includeTest}
              selectedId={detailId}
              onSelect={openConsultation}
              onAccessLost={loseAccess}
            />
          ) : page === "handoffs" ? (
            <HandoffsPage
              domain={domain}
              includeTest={includeTest}
              onOpenConsultation={openConsultation}
              onAccessLost={loseAccess}
            />
          ) : page === "catalog" ? (
            <CatalogPage domain={domain} config={config} onAccessLost={loseAccess} />
          ) : page === "stock" ? (
            <div className="adm-page">
              <header className="adm-page-head">
                <h2>재고 관리</h2>
                <p>
                  수량을 고치면 저장 응답이 온 뒤에 바뀝니다. 다른 곳에서 먼저 바꿨으면 다시
                  읽습니다.
                </p>
              </header>
              <StockList domain={domain} onAccessLost={loseAccess} disabled={loggingOut} />
            </div>
          ) : page === "approvals" ? (
            <ApprovalsPage domain={domain} onAccessLost={loseAccess} onNavigate={navigate} />
          ) : page === "customers" ? (
            <CustomersPage domain={domain} onAccessLost={loseAccess} onNavigate={navigate} />
          ) : page === "feedback" ? (
            <FeedbackPage
              domain={domain}
              config={config}
              includeTest={includeTest}
              onAccessLost={loseAccess}
              onNavigate={navigate}
            />
          ) : page === "quotes" ? (
            <QuotesPage
              domain={domain}
              config={config}
              includeTest={includeTest}
              onAccessLost={loseAccess}
              onOpenConsultation={openConsultation}
            />
          ) : page === "sales" ? (
            <SalesPage
              domain={domain}
              config={config}
              onAccessLost={loseAccess}
              onNavigate={navigate}
            />
          ) : page === "orders" ? (
            <OrdersPage
              domain={domain}
              config={config}
              onAccessLost={loseAccess}
              onNavigate={navigate}
            />
          ) : page === "policy" ? (
            <PolicyPage domain={domain} config={config} onAccessLost={loseAccess} />
          ) : page === "documents" ? (
            <DocumentsPage domain={domain} onAccessLost={loseAccess} />
          ) : page === "staff" ? (
            <StaffPage
              domain={domain}
              config={config}
              includeTest={includeTest}
              onAccessLost={loseAccess}
            />
          ) : page === "runs" ? (
            <RunsPage
              domain={domain}
              config={config}
              includeTest={includeTest}
              onAccessLost={loseAccess}
              onOpenConsultation={openConsultation}
            />
          ) : page === "quality" ? (
            <QualityPage domain={domain} onAccessLost={loseAccess} />
          ) : (
            <VoicePage domain={domain} onAccessLost={loseAccess} />
          )}
        </main>
      </div>
    </div>
  );
}
