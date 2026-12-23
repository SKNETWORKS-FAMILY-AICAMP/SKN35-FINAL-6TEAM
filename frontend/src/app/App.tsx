/* TailAdmin (MIT) sidebar grouping adapted within the existing shell; pc-consult/THIRD_PARTY_NOTICES.md. */
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  consultationApi,
  customerChannel,
  customerOwner,
  getCustomerSession,
  logoutCustomer,
  parseCustomerStorefront,
  rememberTabOwner,
  tabOwner,
  type CustomerSession,
  type CustomerStorefront,
} from "../api/customerSession";
import type { ConnectionState } from "../events/eventStream";
import type { DisplayStatus, OfficeState } from "../features/office/officeState";
import { StartScreen } from "../features/pc-consult/components/StartScreen";
import { Modal } from "../features/pc-consult/components/ui";
import { IntegratedWorkspace, LiveWorkspace } from "../features/pc-consult/IntegratedWorkspace";
import { createCompanySource } from "../features/pc-consult/data/snapshotSource";
import { DEFAULT_COMPANY_POLICIES } from "../features/pc-consult/data/companyPolicy";
import { CompanyAdminFrame } from "../company-admin/CompanyAdminFrame";
import { clearDraft } from "../features/interior-consult/state";
import { apiSource } from "../features/interior-consult/data/apiSource";
import { snapshotSource } from "../features/interior-consult/data/snapshotSource";
import type { AdminDomain, AdminSession } from "../features/pc-consult/seller/adminSession";
import { mockIntervalFromSearch } from "./mockPace";
import { useConsultation } from "./useConsultation";

const SEARCH = new URLSearchParams(window.location.search);
const ACCOUNT_CHANGED =
  "다른 탭에서 다른 계정으로 로그인하여 기존 상담을 종료했습니다. 다시 로그인해 주세요.";
/** ?demo 면 처음부터 스냅샷 시연 데이터로 상담합니다. 기본은 상담 서버(부품 DB)에 붙습니다. */
const FORCE_DEMO = SEARCH.has("demo");
const PACE_MS = mockIntervalFromSearch(window.location.search);
const LINKED_STOREFRONT = parseCustomerStorefront(SEARCH.get("storefront"));
/** 예시 상품으로 둘러보는 가구 상담. 로그인 화면에서 열면 주소에 example 이 남아 새로고침해도 이어집니다. */
const START_INTERIOR = (FORCE_DEMO || SEARCH.has("example")) && LINKED_STOREFRONT === "interior";
const START_STOREFRONT = FORCE_DEMO || START_INTERIOR ? null : LINKED_STOREFRONT;
const InteriorConsult = lazy(() =>
  import("../features/interior-consult/InteriorConsult").then((module) => ({
    default: module.InteriorConsult,
  })),
);
/** 개발 서버 전용 음성 엔진 실험 화면. 빌드 결과에는 들어가지 않습니다. */
const VOICE_LAB = import.meta.env.DEV && SEARCH.has("voice-lab");
const VoiceLab = VOICE_LAB ? lazy(() => import("../features/chat/VoiceLab")) : null;
/** 개발 서버 전용 음성 측정 화면(실제 마이크로 시험 문장 읽기). 빌드 결과에는 들어가지 않습니다. */
const VOICE_EVAL = import.meta.env.DEV && SEARCH.has("voice-eval");
const VoiceEval = VOICE_EVAL ? lazy(() => import("../features/chat/VoiceEval")) : null;

const CONNECTION_LABEL = {
  connecting: "연결 중",
  open: "실시간 연결됨",
  reconnecting: "다시 연결 중",
  closed: "연결 끊김",
} as const;

/** 화면이 상단 띠에 올려 보내는 상태. key 가 지금 화면과 다르면 버립니다. */
interface ShellStatus {
  key: string;
  runStatus: DisplayStatus;
  records: number;
}

function adminDomainFor(section: string): AdminDomain | null {
  // 관리자 화면 안의 메뉴는 `#admin-pc/catalog` 처럼 뒤에 붙는다.
  const base = section.split("/")[0];
  if (base === "#admin-pc" || base === "#inventory") return "pc";
  if (base === "#admin-interior" || base === "#interior-admin") return "interior";
  return null;
}

function demoLabel(status: ShellStatus | null) {
  const run = status?.runStatus;
  const phase =
    run === "completed"
      ? "견적 확정"
      : run === "running"
        ? "팀 작업 중"
        : run === "needs_input"
          ? "선택을 기다려요"
          : "시연 준비";
  return `${phase} · 기록 ${status?.records ?? 0}건`;
}

export function App() {
  if (VoiceLab)
    return (
      <Suspense fallback={null}>
        <VoiceLab />
      </Suspense>
    );
  if (VoiceEval)
    return (
      <Suspense fallback={null}>
        <VoiceEval />
      </Suspense>
    );
  return <Shell />;
}

function Shell() {
  const [demoRun, setDemoRun] = useState(0);
  const [demo, setDemo] = useState(FORCE_DEMO);
  const [attempt, setAttempt] = useState(0);
  const [activeSection, setActiveSection] = useState(window.location.hash || "#workspace");
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [interiorExample, setInteriorExample] = useState(
    START_INTERIOR && window.location.hash !== "#login",
  );
  const [account, setAccount] = useState<"personal" | null>(interiorExample ? "personal" : null);
  const [storefront, setStorefront] = useState<CustomerStorefront>(
    START_INTERIOR ? "interior" : (START_STOREFRONT ?? "pc"),
  );
  const [customerEntry, setCustomerEntry] = useState<{
    storefront: CustomerStorefront;
    session: CustomerSession;
  } | null>(null);
  const [restoringCustomer, setRestoringCustomer] = useState(() =>
    !window.location.hash ||
    window.location.hash === "#login" ||
    adminDomainFor(window.location.hash)
      ? null
      : START_STOREFRONT,
  );
  const [customerMessage, setCustomerMessage] = useState("");
  const [logoutPending, setLogoutPending] = useState(false);
  const [sessionError, setSessionError] = useState("");
  const channelRef = useRef<BroadcastChannel | null>(null);
  const sessionCheck = useRef<AbortController | null>(null);
  const [verification, setVerification] = useState<"checking" | "failed" | null>(null);
  const [selectedCompany, setSelectedCompany] = useState<AdminDomain>(
    () => adminDomainFor(window.location.hash) ?? "pc",
  );
  const [adminLoginMessage, setAdminLoginMessage] = useState("");
  const [mobileMenu, setMobileMenu] = useState(false);
  const [companyAdminRole, setCompanyAdminRole] = useState<"ADMIN" | "AGENT">("ADMIN");
  const [companyAdminSource, setCompanyAdminSource] = useState<"demo" | "team">(() =>
    new URLSearchParams(window.location.search).has("admin-preview") ? "demo" : "team",
  );
  const policies = DEFAULT_COMPANY_POLICIES;
  const [personalCompany, setPersonalCompany] = useState("BW-1001");
  const personalPolicy = policies[personalCompany];
  const personalSource = useMemo(() => createCompanySource(personalPolicy), [personalPolicy]);
  const adminDomain = adminDomainFor(activeSection);
  const interior =
    account === "personal" && (customerEntry?.storefront === "interior" || interiorExample);
  const personalLive = account === "personal" && !demo && !interior;

  useEffect(() => {
    const updateSection = () => {
      const section = window.location.hash || "#workspace";
      setActiveSection(section);
      const domain = adminDomainFor(section);
      if (domain || section === "#login") setRestoringCustomer(null);
    };
    window.addEventListener("hashchange", updateSection);
    return () => window.removeEventListener("hashchange", updateSection);
  }, []);

  const workspaceKey = `${account ?? "entry"}:${demo ? "demo" : "live"}:${personalCompany}:${demoRun}`;
  const showOfficeStatus = useCallback(
    (office: OfficeState) => {
      setStatus({ key: workspaceKey, runStatus: office.runStatus, records: office.lastSeq });
    },
    [workspaceKey],
  );
  const resetAccount = useCallback(() => {
    sessionCheck.current?.abort();
    setVerification(null);
    setAccount(null);
    setInteriorExample(false);
    setCustomerEntry(null);
    setRestoringCustomer(null);
    setSessionError("");
    setStatus(null);
    setDemoRun((run) => run + 1);
    setDemo(FORCE_DEMO);
    setMobileMenu(false);
  }, []);
  const navigateCustomer = useCallback(
    (next: CustomerStorefront | null, section: "#workspace" | "#login", example = false) => {
      const url = new URL(window.location.href);
      if (example) url.searchParams.set("example", "");
      else url.searchParams.delete("example");
      if (next) url.searchParams.set("storefront", next);
      else url.searchParams.delete("storefront");
      url.hash = section;
      window.history.replaceState(window.history.state, "", url);
      setActiveSection(section);
    },
    [],
  );
  const showCustomerLogin = useCallback(
    (store: CustomerStorefront, message = "") => {
      resetAccount();
      setCustomerMessage(message);
      if (!adminDomainFor(window.location.hash)) navigateCustomer(store, "#login");
    },
    [resetAccount, navigateCustomer],
  );
  const expireCustomer = useCallback(() => {
    if (!customerEntry) return;
    showCustomerLogin(
      customerEntry.storefront,
      customerEntry.storefront === "interior"
        ? "로그인이 만료되었습니다. 다시 로그인하면 이어서 볼 수 있습니다."
        : "로그인이 만료되었습니다. 다시 로그인해 주세요.",
    );
  }, [customerEntry, showCustomerLogin]);

  useEffect(() => {
    if (!restoringCustomer) return;
    const controller = new AbortController();
    sessionCheck.current = controller;
    void getCustomerSession(restoringCustomer, controller.signal)
      .then((session) => {
        if (controller.signal.aborted) return;
        if (!session) {
          setCustomerMessage("로그인이 만료되었습니다. 다시 로그인해 주세요.");
        } else {
          // 쿠키는 탭끼리 공유되므로 새로고침 때 기존 탭의 계정을 바꾸지 않는다.
          const previous = tabOwner(restoringCustomer);
          if (previous && previous !== customerOwner(session)) {
            return showCustomerLogin(restoringCustomer, ACCOUNT_CHANGED);
          }
          rememberTabOwner(restoringCustomer, session);
          setCustomerEntry({ storefront: restoringCustomer, session });
          setAccount("personal");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setCustomerMessage("로그인 상태를 확인할 수 없습니다. 다시 로그인해 주세요.");
        }
      })
      .finally(() => {
        if (sessionCheck.current === controller) sessionCheck.current = null;
        if (!controller.signal.aborted) setRestoringCustomer(null);
      });
    return () => controller.abort();
  }, [restoringCustomer, showCustomerLogin]);

  // 음성 명령이나 이미 열린 결제 창에서도 확인 중인 계정으로 요청을 보내지 않는다.
  useLayoutEffect(() => {
    if (!customerEntry) return;
    const block = {
      onRequest() {
        if (sessionCheck.current || verification) {
          throw new Error("로그인 상태를 확인한 후 다시 시도해 주세요.");
        }
      },
    };
    consultationApi.use(block);
    return () => consultationApi.eject(block);
  }, [customerEntry, verification]);

  const checkCustomer = useCallback(
    async (status?: 401 | 404) => {
      if (!customerEntry) return;
      if (status === 401) return expireCustomer();
      // PC 상담만 만료된 경우에도 404가 오므로 고객 세션을 따로 확인한다.
      if (sessionCheck.current && status !== 404) return;
      sessionCheck.current?.abort();
      const controller = new AbortController();
      sessionCheck.current = controller;
      setVerification("checking");
      const { storefront, session } = customerEntry;
      try {
        const current = await getCustomerSession(storefront, controller.signal);
        if (controller.signal.aborted) return;
        if (!current) return expireCustomer();
        if (customerOwner(current) !== customerOwner(session)) {
          return showCustomerLogin(storefront, ACCOUNT_CHANGED);
        }
        setVerification(null);
      } catch {
        if (!controller.signal.aborted) setVerification("failed");
      } finally {
        if (sessionCheck.current === controller) sessionCheck.current = null;
      }
    },
    [customerEntry, expireCustomer, showCustomerLogin],
  );
  const live = useConsultation(
    personalLive ? (customerEntry ? "required" : "guest") : null,
    attempt,
    checkCustomer,
  );

  const sessionStore = customerEntry?.storefront ?? restoringCustomer;
  useEffect(() => {
    if (!sessionStore) return;
    const channel = customerChannel(sessionStore);
    channelRef.current = channel;
    if (channel) {
      channel.onmessage = ({ data }) => {
        if (data?.type === "login" && typeof data.owner === "string") {
          if (!customerEntry || data.owner !== customerOwner(customerEntry.session)) {
            showCustomerLogin(sessionStore, ACCOUNT_CHANGED);
          }
          return;
        }
        if (data !== "logout") return;
        rememberTabOwner(sessionStore, null);
        if (sessionStore === "interior") clearDraft();
        showCustomerLogin(sessionStore, "다른 탭에서 로그아웃했습니다.");
      };
    }
    const onReturn = (event: Event) => {
      if (document.hidden || event.type === "blur") {
        // 다시 돌아오기 전에 시작한 조회 결과로 새 계정의 잠금을 풀지 않는다.
        if (customerEntry) {
          sessionCheck.current?.abort();
          sessionCheck.current = null;
        }
      } else {
        void checkCustomer();
      }
    };
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("blur", onReturn);
    window.addEventListener("focus", onReturn);
    return () => {
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("blur", onReturn);
      window.removeEventListener("focus", onReturn);
      channel?.close();
      channelRef.current = null;
      sessionCheck.current?.abort();
      sessionCheck.current = null;
    };
  }, [sessionStore, customerEntry, checkCustomer, showCustomerLogin]);

  async function logout() {
    if (interiorExample) {
      clearDraft();
      showCustomerLogin("interior");
      return;
    }
    if (customerEntry) {
      if (logoutPending || sessionCheck.current || verification) return;
      const channel = channelRef.current;
      setLogoutPending(true);
      setSessionError("");
      try {
        await logoutCustomer(customerEntry.storefront);
        if (channel !== channelRef.current) return;
        rememberTabOwner(customerEntry.storefront, null);
        if (interior) clearDraft();
        channel?.postMessage("logout");
        showCustomerLogin(customerEntry.storefront);
      } catch {
        if (channel === channelRef.current) {
          setSessionError("로그아웃에 실패했습니다. 잠시 후 다시 시도해 주세요.");
        }
      } finally {
        setLogoutPending(false);
      }
      return;
    }
    resetAccount();
    window.location.hash = "login";
  }
  // 기업을 바꾸거나 다시 보기를 누른 직후에는 이전 화면의 상태를 보이지 않습니다.
  const shown = status?.key === workspaceKey ? status : null;
  const connection: { label: string; state: ConnectionState | "demo" } = interior
    ? interiorExample
      ? { label: demoLabel(shown), state: "demo" }
      : { label: "판매점에 로그인됨", state: "open" }
    : demo
      ? { label: demoLabel(shown), state: "demo" }
      : live.error
        ? { label: "연결 실패", state: "closed" }
        : !live.session
          ? { label: "연결 준비 중", state: "connecting" }
          : { label: CONNECTION_LABEL[live.connection], state: live.connection };

  // PC와 가구 기업의 관리자 화면은 사용자 어드민(v17)을 사용합니다.
  if (adminDomain) {
    return (
      <CompanyAdminFrame
        key={adminDomain}
        domain={adminDomain}
        source={companyAdminSource}
        role={companyAdminRole}
      />
    );
  }

  if (!account) {
    return (
      <main className="entry-shell">
        <section className="shell-entry pc-app" id="login" aria-label="계정 선택과 로그인">
          {restoringCustomer ? (
            <div className="pc-loading customer-account">
              <p role="status">로그인 상태를 확인하고 있습니다.</p>
              <button
                type="button"
                className="pc-button pc-secondary"
                onClick={() => {
                  setRestoringCustomer(null);
                  navigateCustomer(restoringCustomer, "#login");
                }}
              >
                로그인 화면으로 이동
              </button>
            </div>
          ) : (
            <StartScreen
              onEnter={() => {
                setAccount("personal");
                setCustomerMessage("");
                navigateCustomer(null, "#workspace");
              }}
              onBusinessEnter={(session) => {
                // 이 진입점은 로그인 없는 명시적 시연 버튼 전용입니다.
                setCompanyAdminRole(session.role === "agent" ? "AGENT" : "ADMIN");
                setCompanyAdminSource("demo");
                window.location.hash = "admin-pc";
              }}
              admin={{
                domain: selectedCompany,
                message: adminLoginMessage,
                onDomainChange: (domain) => {
                  setSelectedCompany(domain);
                  setAdminLoginMessage("");
                },
                onEnter: (domain, session) => {
                  setSelectedCompany(domain);
                  setAdminLoginMessage("");
                  const sessionRole = (session as AdminSession & { role?: string }).role;
                  setCompanyAdminRole(sessionRole === "agent" ? "AGENT" : "ADMIN");
                  setCompanyAdminSource("team");
                  window.location.hash = `admin-${domain}`;
                },
              }}
              customer={
                FORCE_DEMO
                  ? undefined
                  : {
                      storefront,
                      preferPersonal:
                        parseCustomerStorefront(
                          new URLSearchParams(window.location.search).get("storefront"),
                        ) !== null,
                      message: customerMessage,
                      onStorefrontChange: (next) => {
                        setStorefront(next);
                        setCustomerMessage("");
                      },
                      onEnter: (next, session) => {
                        setCustomerEntry({ storefront: next, session });
                        setCustomerMessage("");
                        setAccount("personal");
                        navigateCustomer(next, "#workspace");
                      },
                      onInteriorExample: () => {
                        setInteriorExample(true);
                        setCustomerMessage("");
                        setAccount("personal");
                        navigateCustomer("interior", "#workspace", true);
                      },
                    }
              }
            />
          )}
        </section>
      </main>
    );
  }

  const workspace = (
    <div className={`app-shell${account === "personal" ? " app-shell-personal" : ""}`}>
      <aside className={`app-rail${mobileMenu ? " rail-expanded" : ""}`} aria-label="화면 이동">
        <a className="brand" href="#workspace" aria-label="BUILDWISE 사무실로 가기">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 28 28" width="28" height="28" shapeRendering="crispEdges">
              <path d="M4 4h8v8H4Zm12 0h8v8h-8ZM4 16h8v8H4Z" fill="currentColor" />
              <path d="M16 16h4v4h4v4h-8Z" fill="#c5dcae" />
            </svg>
          </span>
        </a>
        <nav className="workspace-nav" aria-label="화면 바로가기">
          <a
            href="#workspace"
            aria-current={activeSection === "#workspace" ? "location" : undefined}
          >
            <NavigationIcon kind="office" />
            <span>{interior ? "방" : "사무실"}</span>
          </a>
          <a
            href="#conversation"
            aria-current={activeSection === "#conversation" ? "location" : undefined}
          >
            <NavigationIcon kind="voice" />
            <span>상담</span>
          </a>
          <a href="#results" aria-current={activeSection === "#results" ? "location" : undefined}>
            <NavigationIcon kind="results" />
            <span>{interior ? "가구 상담" : "PC 상담"}</span>
          </a>
        </nav>
      </aside>
      <main>
        <header className="top">
          <div className="brand-wordmark">
            <h1>BUILDWISE</h1>
            <span className="header-divider" aria-hidden="true" />
            <span className="header-context">{interior ? "가구 상담" : "AI 상담 직원 사무실"}</span>
          </div>
          <p
            className="connection"
            role="status"
            data-testid="connection"
            data-state={connection.state}
          >
            <i aria-hidden="true" />
            {connection.label}
          </p>
          {account && (
            <div className="shell-account">
              {customerEntry ? (
                <span className="shell-user">
                  <span>
                    <strong>{customerEntry.session.login_id}</strong>
                    <small>{customerEntry.session.company_name}</small>
                  </span>
                </span>
              ) : (
                <span>
                  {interior
                    ? "예시 상품으로 둘러보기"
                    : demo
                      ? "개인 상담 · 시연 데이터"
                      : "개인 상담"}
                </span>
              )}
              <button type="button" disabled={logoutPending} onClick={() => void logout()}>
                {logoutPending ? "로그아웃 중" : "로그아웃"}
              </button>
            </div>
          )}
          <span className="badge" data-testid="test-data-badge">
            <span aria-hidden="true" className="badge-dot" />
            {interior
              ? interiorExample
                ? "예시 상품 · 저장되지 않음"
                : "판매점 상품 · 상담 기록 저장"
              : demo
                ? "시연 데이터 · DB 미기록"
                : live.session
                  ? "부품 DB 연결"
                  : "상담 서버 연결 전"}
          </span>
          {account === "personal" && demo && !interior && (
            <label className="company">
              <span title="기업을 바꾸면 새 상담을 시작합니다.">상담 기업</span>
              <select
                aria-label="상담 기업"
                value={personalCompany}
                onChange={(event) => setPersonalCompany(event.target.value)}
              >
                {Object.values(policies).map((policy) => (
                  <option key={policy.companyCode} value={policy.companyCode}>
                    {policy.companyName} · 정책 {policy.version}
                  </option>
                ))}
              </select>
            </label>
          )}
        </header>
        {sessionError && <p role="alert">{sessionError}</p>}
        {interior ? (
          <Suspense
            fallback={
              <p className="pc-loading" role="status">
                가구 상담 화면을 여는 중입니다.
              </p>
            }
          >
            <InteriorConsult
              key={workspaceKey}
              source={customerEntry ? apiSource : snapshotSource}
              companyName={customerEntry?.session.company_name ?? "예시 가구점"}
              owner={customerEntry ? customerOwner(customerEntry.session) : "example"}
              onOffice={showOfficeStatus}
              onExpired={expireCustomer}
            />
          </Suspense>
        ) : demo ? (
          <IntegratedWorkspace
            key={workspaceKey}
            source={personalSource}
            policy={personalPolicy}
            sessionId={workspaceKey}
            intervalMs={PACE_MS}
            onOffice={showOfficeStatus}
          />
        ) : live.loginRequired && customerEntry ? (
          <section className="pc-empty" role="alert">
            <h2>로그인이 만료되었습니다.</h2>
            <button
              type="button"
              className="pc-button pc-primary"
              onClick={() => showCustomerLogin(customerEntry.storefront, "다시 로그인해 주세요.")}
            >
              다시 로그인
            </button>
          </section>
        ) : live.error ? (
          <section className="pc-empty" role="alert">
            <h2>상담 서버에 연결하지 못했습니다.</h2>
            <p>{live.error}</p>
            <div className="pc-actions">
              <button
                className="pc-button pc-primary"
                onClick={() => setAttempt((value) => value + 1)}
              >
                다시 시도
              </button>
              {!customerEntry && (
                <button className="pc-button pc-secondary" onClick={() => setDemo(true)}>
                  시연 데이터로 계속
                </button>
              )}
            </div>
          </section>
        ) : live.session ? (
          <LiveWorkspace
            onPurchaseHome={() => setAttempt((value) => value + 1)}
            key={live.session.id}
            session={live.session}
            onOffice={showOfficeStatus}
          />
        ) : (
          <p className="pc-loading" role="status">
            상담 서버에 연결하고 있습니다.
          </p>
        )}
        <footer className="workspace-footer">
          {interior
            ? `${interiorExample ? "IKEA 영국 가격을 원화로 바꾼 참고 금액" : "판매점 상품 가격"} · 고른 가구와 배치는 이 탭에만 남고, 대화는 새로고침하면 지워집니다`
            : demo
              ? "테스트 가격 · 스냅샷 시연 · DB에 기록되지 않습니다"
              : customerEntry
                ? "부품 DB 기록 가격(달러 환산 테스트 가격) · 고객 계정으로 상담 중"
                : "부품 DB 기록 가격(달러 환산 테스트 가격) · 견적은 상담 세션에만 보관"}
        </footer>
      </main>
    </div>
  );
  const notice =
    verification === "checking" ? (
      <span role="status">로그인 상태를 확인하고 있습니다.</span>
    ) : (
      <>
        <span role="alert">로그인 상태를 확인할 수 없습니다.</span>
        <button type="button" onClick={() => void checkCustomer()}>
          다시 확인
        </button>
      </>
    );
  return (
    <>
      {verification &&
        (document.querySelector("dialog[open]:modal") ? (
          <Modal title="로그인 상태 확인">
            <div className="customer-verification">{notice}</div>
          </Modal>
        ) : (
          <div className="customer-verification">{notice}</div>
        ))}
      <fieldset disabled={!!verification} style={{ display: "contents" }}>
        {workspace}
      </fieldset>
    </>
  );
}

function NavigationIcon({ kind }: { kind: "office" | "voice" | "results" }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {kind === "office" && <path d="M4 4h6v6H4Zm10 0h6v6h-6ZM4 14h6v6H4Zm10 0h6v6h-6Z" />}
      {kind === "voice" && (
        <>
          <rect x="9" y="3" width="6" height="12" rx="3" />
          <path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6" />
        </>
      )}
      {kind === "results" && (
        <>
          <path d="M6 3h8l4 4v14H6V3ZM14 3v5h4M9 12h6M9 16h6" />
        </>
      )}
    </svg>
  );
}
