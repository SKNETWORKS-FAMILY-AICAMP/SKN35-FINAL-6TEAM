import { requestAdmin } from "../features/pc-consult/seller/adminSession";
// 어드민 입구 (/admin). 설계 5-2 공통 틀: 사이드바 · 위쪽 바 · 본문 · 알림 토스트
import { useCallback, useEffect, useState } from "react";
import { adminStorefront, adminMode, api, ApiError } from "./api";
import { countRuns, type WorkRun } from "./homeData";
import { DEPT_SHORT } from "./format";
import type { AdminEvent, Dashboard, Staff } from "./types";
import { useAdminEvents } from "./useAdminEvents";
import { LoginPage } from "./pages/LoginPage";
import { CenterPage } from "./pages/CenterPage";
import { CompanyHome } from "./pages/CompanyHome";
import { PendingPage } from "./pages/PendingPage";
import { ApprovePage } from "./pages/ApprovePage";
import { AgentPage } from "./pages/AgentPage";
import { PurchasesPage } from "./pages/PurchasesPage";
import { StockPage } from "./pages/StockPage";
import { OrdersPage } from "./pages/OrdersPage";
import { FeedbackPage } from "./pages/FeedbackPage";
import { RunsPage } from "./pages/RunsPage";
import { CustomersPage } from "./pages/CustomersPage";
import { SalesPage } from "./pages/SalesPage";
import { IssuesPage } from "./pages/IssuesPage";
import { DepartmentsPage } from "./pages/DepartmentsPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { StaffPage } from "./pages/StaffPage";
import { OfficePage } from "./pages/OfficePage";
import { TicketModal } from "./pages/IssuesPage";
import { TopSearch } from "./TopSearch";
import { findMenu, MENU_GROUPS, pageFromPath, type MenuItem, type PageKey } from "./menu";
import "./admin.css";
import "./shell.css";
import "./views.css";

export type { PageKey } from "./menu";

interface Toast {
  id: number;
  text: string;
  tone: "info" | "warn" | "bad";
}

export function AdminApp() {
  const isTeamMode = adminMode === "team";
  const [staff, setStaff] = useState<Staff | null>(null);
  const [teamAuthError, setTeamAuthError] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const [checking, setChecking] = useState(true);
  const [page, setPage] = useState<PageKey>(() => pageFromPath(window.location.pathname));
  const [tick, setTick] = useState(0);
  const [dots, setDots] = useState<Partial<Record<PageKey, boolean>>>({});
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [openGroups, setOpenGroups] = useState<string[]>(() =>
    MENU_GROUPS.filter((g) => g.open).map((g) => g.title),
  );
  const [navKey, setNavKey] = useState(0);
  const [inbox, setInbox] = useState(0);
  const [openTicket, setOpenTicket] = useState<number | null>(null);

  useEffect(() => {
    // 팀 화면에서 넘어온 경우(?demo=ADMIN|AGENT): 로그인 화면 없이 시연 계정으로 바로 입장
    // ?mode=team: 팀 관리자 로그인 상태로 들어와 팀 TiDB 를 읽어 채운 화면을 쓴다.
    const demo = new URLSearchParams(window.location.search).get("demo");
    const enter = isTeamMode
      ? api.post<Staff>(
          `/api/${adminStorefront === "interior" ? "interior" : "pc"}-admin/company-admin-session`,
        )
      : demo === "ADMIN" || demo === "AGENT"
        ? api.post<Staff>("/api/auth/demo", { role: demo })
        : api.get<Staff>("/api/auth/me");
    enter
      .then(setStaff)
      .catch((error: unknown) => {
        if (isTeamMode) {
          setTeamAuthError(
            error instanceof ApiError ? error.message : "팀 로그인 확인 중 오류가 발생했습니다.",
          );
          return;
        }
        setStaff(null);
      })
      .finally(() => setChecking(false));
    const onPop = () => setPage(pageFromPath(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [isTeamMode]);

  const go = useCallback((next: PageKey, query = "") => {
    const url = new URL(
      `${next === "home" ? "/admin" : `/admin/${next}`}${query}`,
      window.location.origin,
    );
    url.searchParams.set("storefront", adminStorefront);
    if (adminMode === "team") url.searchParams.set("mode", "team");
    window.history.pushState(null, "", url.pathname + url.search);
    setPage(next);
    setNavKey((k) => k + 1);
    setDots((d) => ({ ...d, [next]: false }));
    const group = MENU_GROUPS.find((g) => g.items.some((m) => m.key === next))?.title;
    if (group) setOpenGroups((list) => (list.includes(group) ? list : [...list, group]));
  }, []);

  const toast = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list.slice(-3), { id, text, tone }]);
    window.setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 5200);
  }, []);

  const onEvent = useCallback(
    (event: AdminEvent) => {
      setTick((t) => t + 1);
      const where = event.department ? `${DEPT_SHORT[event.department]} · ` : "";
      if (event.type === "abuse.flagged") {
        toast(`⚠ ${event.message}`, "bad");
        setDots((d) => ({ ...d, customers: page !== "customers" }));
      } else if (event.type === "ticket.created" || event.type === "ticket.classified") {
        toast(
          `${where}${event.message}`,
          event.type === "ticket.classified" && /URGENT|HIGH/.test(event.message) ? "warn" : "info",
        );
        setDots((d) => ({ ...d, issues: page !== "issues" }));
      } else if (
        event.type === "handoff.created" ||
        event.type === "quote.paid" ||
        event.type === "customer.blocked"
      ) {
        toast(`${where}${event.message}`);
      }
    },
    [page, toast],
  );
  const stream = useAdminEvents(Boolean(staff), onEvent);

  const onAccessLost = useCallback((status: number) => {
    setTeamAuthError(
      status === 403 ? "이 기업의 재고를 관리할 권한이 없습니다." : "기업 로그인이 만료되었습니다.",
    );
    setStaff(null);
  }, []);

  const onError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) setStaff(null);
      else toast(error instanceof Error ? error.message : "요청이 실패했습니다.", "bad");
    },
    [toast],
  );

  // 승인함 옆 숫자: 사람이 정해야 하는 것(발주 승인 · 견적 확인 · 비속어 검토 · 에이전트 이용 정지)
  useEffect(() => {
    if (!staff) return;
    Promise.all([
      api.get<Dashboard>("/api/admin/dashboard"),
      api.get<WorkRun[]>("/api/admin/work/runs"),
      // 에이전트 승인 대기(이용 정지 후보 등). 에이전트 표가 없으면 0으로 본다.
      api.get<{ pending: unknown[] }>("/api/admin/agent/overview").catch(() => ({ pending: [] })),
    ])
      .then(([d, runs, agent]) => {
        const c = countRuns(runs);
        setInbox(c.waiting + c.escalated + d.cards.abuse_open + agent.pending.length);
      })
      .catch(() => undefined);
  }, [staff, tick]);

  async function logout() {
    setLoggingOut(true);
    setLogoutError("");
    try {
      // 기업 세션이 먼저 종료되어야 직원 세션을 다시 발급하지 않는다.
      if (isTeamMode) await requestAdmin(adminStorefront, "/session", { method: "DELETE" });
      await api.post("/api/auth/logout");
    } catch {
      setLogoutError("로그아웃을 완료하지 못했습니다. 다시 시도해 주세요.");
      setLoggingOut(false);
      return;
    }
    if (window.parent !== window) {
      window.parent.location.hash = "login";
      return;
    }
    if (isTeamMode) {
      window.location.replace("/#login");
      return;
    }
    setLoggingOut(false);
    setStaff(null);
    setPage("home");
    window.history.pushState(null, "", "/admin");
  }

  if (checking) return <div className="adm-root adm-center">불러오는 중…</div>;
  if (!staff && isTeamMode) {
    return (
      <div className="adm-root adm-login">
        <div className="adm-login-card">
          <h1>BUILDWISE</h1>
          <p role="alert">{teamAuthError ?? "팀 로그인 확인 중 오류가 발생했습니다."}</p>
          <button
            type="button"
            className="adm-btn is-primary"
            onClick={() => {
              if (window.parent !== window) window.parent.location.hash = "login";
              else window.location.assign("/#login");
            }}
          >
            팀 로그인 화면으로 돌아가기
          </button>
        </div>
      </div>
    );
  }
  if (!staff) return <LoginPage onLogin={setStaff} />;

  const isAdmin = staff.role === "ADMIN";
  const menu = findMenu(page);
  const locked = menu.adminOnly && !isAdmin;
  const refresh = () => setTick((t) => t + 1);
  const props = { staff, tick, go, toast, onError, refresh, onAccessLost };
  const link = (m: MenuItem) => (
    <button
      key={m.key}
      type="button"
      className={`navlink${page === m.key ? " cur" : ""}`}
      onClick={() => go(m.key)}
      aria-current={page === m.key ? "page" : undefined}
    >
      <span>
        {m.label}
        {m.adminOnly && !isAdmin ? " 🔒" : ""}
      </span>
      {m.key === "approve" && inbox > 0 && <span className="n">{inbox}</span>}
      {dots[m.key] && <span className="newdot" aria-label="새 알림" />}
    </button>
  );

  return (
    <div className="adm-root bw">
      <header>
        <div className="brand">
          <span>BUILDWISE</span> 관리센터
        </div>
        <span className={`live is-${stream}`}>
          {stream === "live" ? "실시간 연결" : stream === "connecting" ? "연결 중" : "다시 연결 중"}
        </span>
        <div className="right">
          <span>
            {staff.display_name} · {isAdmin ? "관리자" : "상담원"}
          </span>
          {logoutError && <span role="alert">{logoutError}</span>}
          <button type="button" className="soft" onClick={logout} disabled={loggingOut}>
            {loggingOut ? "로그아웃 중" : "로그아웃"}
          </button>
        </div>
      </header>
      <div className="shell">
        <aside>
          <div className="me">
            <b>{staff.company_name}</b>
            <p>{adminStorefront === "interior" ? "가구·인테리어" : "PC 하드웨어"}</p>
            <TopSearch
              onError={onError}
              onTicket={setOpenTicket}
              onCustomer={(id) => go("customers", `?customer=${id}`)}
            />
          </div>
          <nav id="menu" aria-label="어드민 메뉴">
            {MENU_GROUPS.map((g) => {
              if (!g.title) return g.items.map(link);
              const open = openGroups.includes(g.title);
              return (
                <div key={g.title} className={`g${open ? " open" : ""}`}>
                  <button
                    type="button"
                    aria-expanded={open}
                    onClick={() =>
                      setOpenGroups((list) =>
                        open ? list.filter((t) => t !== g.title) : [...list, g.title],
                      )
                    }
                  >
                    {g.title}
                    <i aria-hidden="true" />
                  </button>
                  <div className="sub">{g.items.map(link)}</div>
                </div>
              );
            })}
          </nav>
        </aside>

        <main className="adm-content" key={navKey}>
          {locked ? (
            <div className="adm-locked">
              <p>
                🔒 <b>{menu.label}</b>은(는) 관리자만 볼 수 있습니다.
              </p>
              <p className="adm-muted">권한은 화면과 API 양쪽에서 막혀 있습니다(API는 403).</p>
            </div>
          ) : menu.pending ? (
            <PendingPage menu={menu} />
          ) : page === "home" ? (
            <CompanyHome {...props} />
          ) : page === "center" ? (
            <CenterPage {...props} />
          ) : page === "agent" ? (
            <AgentPage {...props} />
          ) : page === "approve" ? (
            <ApprovePage {...props} />
          ) : page === "quotes" ? (
            <PurchasesPage {...props} />
          ) : page === "stock" ? (
            <StockPage {...props} />
          ) : page === "orders" ? (
            <OrdersPage {...props} />
          ) : page === "feedback" ? (
            <FeedbackPage {...props} />
          ) : page === "customers" ? (
            <CustomersPage {...props} />
          ) : page === "issues" ? (
            <IssuesPage {...props} />
          ) : page === "departments" ? (
            <DepartmentsPage {...props} />
          ) : page === "office" ? (
            <OfficePage {...props} />
          ) : page === "sales" ? (
            <SalesPage {...props} />
          ) : page === "documents" ? (
            <DocumentsPage {...props} />
          ) : page === "runs" ? (
            <RunsPage {...props} />
          ) : (
            <StaffPage {...props} />
          )}
        </main>
      </div>

      {openTicket && (
        <TicketModal
          id={openTicket}
          staff={staff}
          onClose={() => setOpenTicket(null)}
          onError={onError}
          toast={toast}
          onChanged={() => setTick((t) => t + 1)}
        />
      )}

      <div className="adm-toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`adm-toast is-${t.tone}`}>
            {t.text}
          </div>
        ))}
      </div>
    </div>
  );
}

export interface PageProps {
  staff: Staff;
  tick: number;
  go: (page: PageKey, query?: string) => void;
  toast: (text: string, tone?: "info" | "warn" | "bad") => void;
  onError: (error: unknown) => void;
  onAccessLost: (status: number) => void;
  /** 결정·재처리 뒤에 목록과 승인함 숫자를 다시 불러온다 */
  refresh: () => void;
}
