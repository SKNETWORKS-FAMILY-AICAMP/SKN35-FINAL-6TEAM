import { useEffect, useState, type FormEvent } from "react";
import {
  authenticateCustomer,
  CUSTOMER_STOREFRONTS,
  CustomerRequestError,
  parseCustomerStorefront,
  type CustomerSession,
  type CustomerStorefront,
} from "../../../api/customerSession";
import type { AccountKind } from "../types";
import {
  ADMIN_COMPANIES,
  AdminRequestError,
  isAdminAccessError,
  loginAdmin,
  type AdminDomain,
  type AdminSession,
} from "../seller/adminSession";
import { DEMO_COMPANIES } from "../seller/mockData";
import type { SellerSession, SellerRole } from "../seller/types";
import { useTeamStage } from "./teamStage";
import { TeamField, WelcomeStage } from "./WelcomeStage";
import "./entryScreen.css";

function customerError(error: unknown, signup: boolean) {
  if (error instanceof CustomerRequestError) {
    switch (error.status) {
      case 401:
        return "아이디 또는 비밀번호를 확인해 주세요.";
      case 404:
        return "선택한 판매점을 찾을 수 없습니다.";
      case 409:
        return "이 판매점에 이미 등록된 아이디입니다.";
      case 422:
        return "아이디와 비밀번호 형식을 확인해 주세요.";
      case 429:
        return "요청이 많습니다. 잠시 후 다시 시도해 주세요.";
      case 503:
        return "고객 계정 서버에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.";
    }
  }
  return signup
    ? "회원가입에 실패했습니다. 잠시 후 다시 시도해 주세요."
    : "로그인에 실패했습니다. 잠시 후 다시 시도해 주세요.";
}

export function StartScreen({
  onEnter,
  onBusinessEnter,
  admin,
  customer,
  demoCustomer,
}: {
  onEnter: (account: AccountKind) => void;
  onBusinessEnter: (session: SellerSession) => void;
  admin?: {
    domain: AdminDomain;
    message: string;
    onDomainChange: (domain: AdminDomain) => void;
    onEnter: (domain: AdminDomain, session: AdminSession) => void;
  };
  customer?: {
    storefront: CustomerStorefront;
    preferPersonal: boolean;
    message: string;
    onStorefrontChange: (storefront: CustomerStorefront) => void;
    onEnter: (storefront: CustomerStorefront, session: CustomerSession) => void;
    /** 로그인 없이 저장소에 담긴 예시 상품으로 가구 상담을 연다 */
    onInteriorExample: () => void;
  };
  /** 시연 모드의 개인 탭: 로그인 없이 판매점을 골라 예시로 들어간다 */
  demoCustomer?: {
    storefront: CustomerStorefront;
    preferPersonal: boolean;
    onStorefrontChange: (storefront: CustomerStorefront) => void;
    onInteriorExample: () => void;
  };
}) {
  const [account, setAccount] = useState<AccountKind>(
    (customer ?? demoCustomer)?.preferPersonal ? "personal" : "business",
  );
  const [signup, setSignup] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [companyCode, setCompanyCode] = useState<string>(DEMO_COMPANIES[0].code);
  const [stageOpen, setStageOpen] = useState(() => window.matchMedia("(min-width: 761px)").matches);
  const stage = useTeamStage();
  const accountLabel = account === "business" ? "기업용" : "개인용";
  const companyAdmin = account === "business" ? admin : undefined;
  const customerAccount = account === "personal" ? customer : undefined;
  const demoStore = account === "personal" && !customer ? demoCustomer : undefined;
  const store = customerAccount ?? demoStore;
  const realAccount = Boolean(companyAdmin || customerAccount);
  const interior = (companyAdmin?.domain ?? store?.storefront) === "interior";

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 761px)");
    const resize = (event: MediaQueryListEvent) => setStageOpen(event.matches);
    desktop.addEventListener("change", resize);
    return () => desktop.removeEventListener("change", resize);
  }, []);

  function enter(role: SellerRole = "admin", userName = "시연 사용자") {
    if (account === "business") {
      const company = DEMO_COMPANIES.find((item) => item.code === companyCode) ?? DEMO_COMPANIES[0];
      onBusinessEnter({ companyCode: company.code, companyName: company.name, userName, role });
    } else onEnter("personal");
  }
  function clearPassword(form: HTMLFormElement | null) {
    const passwordInput = form?.querySelector<HTMLInputElement>("[name=password]");
    if (passwordInput) passwordInput.value = "";
    setShowPassword(false);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const userId = String(values.get("userId") ?? "").trim();
    const password = String(values.get("password") ?? "");
    if (!userId || !password) {
      setError("아이디와 비밀번호를 모두 입력해 주세요.");
      form.querySelector<HTMLInputElement>(!userId ? "[name=userId]" : "[name=password]")?.focus();
      return;
    }
    if (customerAccount) {
      if (signup && Array.from(password).length < 12) {
        setError("비밀번호를 12자 이상 입력해 주세요.");
        form.querySelector<HTMLInputElement>("[name=password]")?.focus();
        return;
      }
      clearPassword(form);
      setError("");
      setPending(true);
      try {
        const session = await authenticateCustomer(
          customerAccount.storefront,
          signup,
          userId,
          password,
        );
        customerAccount.onEnter(customerAccount.storefront, session);
      } catch (failure) {
        setError(customerError(failure, signup));
      } finally {
        setPending(false);
      }
      return;
    }
    if (companyAdmin) {
      clearPassword(form);
      setError("");
      setPending(true);
      try {
        const session = await loginAdmin(companyAdmin.domain, userId, password);
        companyAdmin.onEnter(companyAdmin.domain, session);
      } catch (failure) {
        if (isAdminAccessError(failure)) {
          setError(
            failure.status === 403
              ? "이 기업의 관리자 권한이 없습니다."
              : "아이디 또는 비밀번호를 확인해 주세요.",
          );
        } else if (failure instanceof AdminRequestError && failure.status === 429) {
          setError("로그인 시도가 많습니다. 잠시 후 다시 시도해 주세요.");
        } else if (failure instanceof AdminRequestError && failure.status === 503) {
          setError("관리자 DB에 연결하지 못했습니다. 상담 서버와 DB 연결을 확인해 주세요.");
        } else if (failure instanceof AdminRequestError && failure.status === 404) {
          setError(
            "관리자 로그인 API를 찾을 수 없습니다. 최신 백엔드가 실행 중인지 확인해 주세요.",
          );
        } else {
          setError("관리자 로그인에 실패했습니다. 잠시 후 다시 시도해 주세요.");
        }
      } finally {
        setPending(false);
      }
      return;
    }
    if (signup) {
      if (account === "business") {
        const company = DEMO_COMPANIES.find(
          (item) => item.code === String(values.get("companyCode") ?? "").trim(),
        );
        if (!company) {
          setError("등록되지 않은 기업 인증번호입니다");
          form.querySelector<HTMLInputElement>("[name=companyCode]")?.focus();
          return;
        }
        setCompanyCode(company.code);
      }
      form.reset();
      setSignup(false);
      setShowPassword(false);
      setError("");
      setNotice(
        "시연 회원가입이 완료되었습니다. 실제 계정은 저장되지 않으며, 원하는 아이디로 시연 로그인할 수 있습니다.",
      );
    } else {
      form.reset();
      if (demoStore?.storefront === "interior") demoStore.onInteriorExample();
      else enter("admin", userId);
    }
  }
  function choose(kind: AccountKind) {
    setAccount(kind);
    setSignup(false);
    setNotice("");
    setError("");
    setShowPassword(false);
  }
  function changeMode() {
    setSignup(!signup);
    setNotice("");
    setError("");
    setShowPassword(false);
  }
  return (
    <div
      className="pc-start bw-entry"
      data-stage="login"
      data-account={account}
      data-team={stage.selected}
    >
      <section className="pc-hero" aria-labelledby="pc-welcome-title">
        <TeamField stage={stage} />
        <div className="bw-entry-brand">
          <span className="bw-entry-wordmark">
            <svg viewBox="0 0 32 32" fill="none" aria-hidden="true">
              <rect width="32" height="32" rx="9" fill="currentColor" />
              <path d="M7 7h7v7H7Zm11 0h7v7h-7ZM7 18h7v7H7Zm11 0h3v3h4v4h-7Z" fill="#f7f9ed" />
            </svg>
            BUILDWISE
          </span>
          {!realAccount && <span className="bw-entry-demo-tag">시연 공간</span>}
        </div>
        <div className="bw-entry-hero-copy">
          <h1 id="pc-welcome-title">
            일 잘하는 AI 팀,
            <br />
            <em>이제 우리 회사에.</em>
          </h1>
          <p className="pc-hero-copy">
            상품과 판매 정책을 연결하면, 상담부터 견적까지 함께하는 팀이 생깁니다.
          </p>
        </div>
        <details
          className="bw-entry-art"
          open={stageOpen}
          onToggle={(event) => setStageOpen(event.currentTarget.open)}
        >
          <summary>
            <span>어떤 팀이 함께하나요?</span>
            <span aria-hidden="true">＋</span>
          </summary>
          <div className="bw-entry-stage-wrap">
            <WelcomeStage domain={interior ? "interior" : "pc"} stage={stage} />
          </div>
        </details>
      </section>
      <section className="pc-login" aria-labelledby="pc-login-title">
        <div className="bw-entry-form-inner">
          <div className="bw-entry-form-heading">
            <h2 id="pc-login-title">{signup ? "처음 만나서 반가워요." : "함께 시작해 볼까요?"}</h2>
            <p>
              {customerAccount
                ? signup
                  ? "판매점을 선택하고 고객 계정을 만드세요."
                  : "가입한 판매점을 선택하고 로그인하세요."
                : signup
                  ? "실제 계정이 저장되지 않는 시연 회원가입입니다."
                  : companyAdmin
                    ? "기업을 선택하고 관리자 계정으로 로그인하세요."
                    : account === "business"
                      ? "우리 회사의 AI 상담팀을 만나보세요."
                      : interior
                        ? "방 치수부터 가구 배치와 견적까지, 함께 찾아드려요."
                        : "부품 교체부터 새 PC 조립까지, 함께 찾아드려요."}
            </p>
          </div>
          <div className="pc-account-tabs" role="group" aria-label="로그인 계정 유형">
            {(["business", "personal"] as const).map((kind) => (
              <button
                type="button"
                key={kind}
                aria-label={kind === "business" ? "기업용" : "개인용"}
                aria-pressed={account === kind}
                disabled={pending}
                onClick={() => choose(kind)}
              >
                <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
                  {kind === "business" ? (
                    <path d="M4 17V3h8v14M12 8h4v9M2 17h16M7 6h2M7 9h2M7 12h2" />
                  ) : (
                    <>
                      <circle cx="10" cy="6" r="3" />
                      <path d="M4 17v-1a6 6 0 0 1 12 0v1" />
                    </>
                  )}
                </svg>
                {kind === "business" ? "기업" : "개인"}
              </button>
            ))}
          </div>
          <form
            className="pc-form"
            onSubmit={(event) => void submit(event)}
            key={`${account}:${signup}`}
            aria-label={accountLabel + (signup ? " 회원가입" : " 로그인")}
            aria-busy={pending || undefined}
            noValidate
          >
            {companyAdmin && (
              <label className="pc-field">
                기업 선택
                <select
                  aria-label="기업 선택"
                  value={companyAdmin.domain}
                  disabled={pending}
                  onChange={(event) => {
                    const domain = event.target.value as AdminDomain;
                    companyAdmin.onDomainChange(domain);
                    clearPassword(event.currentTarget.form);
                    setError("");
                  }}
                >
                  {Object.entries(ADMIN_COMPANIES).map(([domain, name]) => (
                    <option key={domain} value={domain}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {store && (
              <label className="pc-field">
                판매점 선택
                <select
                  value={store.storefront}
                  disabled={pending}
                  onChange={(event) => {
                    const storefront = parseCustomerStorefront(event.currentTarget.value);
                    if (storefront) store.onStorefrontChange(storefront);
                    clearPassword(event.currentTarget.form);
                    setError("");
                  }}
                >
                  {Object.entries(CUSTOMER_STOREFRONTS).map(([storefront, name]) => (
                    <option key={storefront} value={storefront}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="pc-field">
              아이디
              <input
                name="userId"
                autoComplete={realAccount ? "username" : "off"}
                placeholder={realAccount ? undefined : "시연용 아이디"}
                maxLength={realAccount ? 191 : 50}
                disabled={pending}
                aria-invalid={error.includes("아이디") || undefined}
                aria-describedby={error.includes("아이디") ? "pc-login-error" : undefined}
              />
            </label>
            <div className="pc-field">
              <label htmlFor="pc-password">비밀번호</label>
              <div className="pc-password-field">
                <input
                  id="pc-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={
                    realAccount ? (signup ? "new-password" : "current-password") : "off"
                  }
                  placeholder={realAccount ? undefined : "시연용 비밀번호"}
                  maxLength={realAccount ? 256 : undefined}
                  disabled={pending}
                  aria-invalid={error.includes("비밀번호") || undefined}
                  aria-describedby={
                    error.includes("비밀번호")
                      ? "pc-login-error"
                      : customerAccount && signup
                        ? "pc-signup-password-help"
                        : undefined
                  }
                />
                <button
                  type="button"
                  className="bw-entry-password-toggle"
                  aria-label={showPassword ? "비밀번호 숨기기" : "비밀번호 보기"}
                  aria-pressed={showPassword}
                  disabled={pending}
                  onClick={() => setShowPassword(!showPassword)}
                >
                  <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
                    <path d="M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5Z" />
                    <circle cx="10" cy="10" r="2" />
                    {/* 사선이 그려진 눈은 숨김 상태, 사선이 없는 눈은 표시 상태 */}
                    {!showPassword && <path d="m3 3 14 14" />}
                  </svg>
                </button>
              </div>
              {customerAccount && signup && (
                <small id="pc-signup-password-help" className="pc-muted">
                  비밀번호는 12~256자입니다.
                </small>
              )}
            </div>
            {account === "business" &&
              !companyAdmin &&
              (signup ? (
                <label className="pc-field">
                  기업 인증번호
                  <input
                    name="companyCode"
                    aria-label="기업 인증번호"
                    placeholder="예: BW-1001"
                    autoComplete="off"
                    aria-invalid={error.includes("인증번호") || undefined}
                    aria-describedby={`pc-company-hint${error.includes("인증번호") ? " pc-login-error" : ""}`}
                  />
                  <small id="pc-company-hint" className="pc-muted">
                    시연 번호: BW-1001 (가상전자), BW-2002 (테스트컴퓨터)
                  </small>
                </label>
              ) : (
                <label className="pc-field">
                  시연 기업
                  <select
                    aria-label="시연 기업"
                    value={companyCode}
                    onChange={(event) => setCompanyCode(event.target.value)}
                  >
                    {DEMO_COMPANIES.map((company) => (
                      <option key={company.code} value={company.code}>
                        {company.name}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            {error && (
              <p id="pc-login-error" className="pc-error" role="alert">
                {error}
              </p>
            )}
            {(companyAdmin?.message || customerAccount?.message) && !error && !pending && (
              <p className="pc-notice" role="status">
                {companyAdmin?.message || customerAccount?.message}
              </p>
            )}
            {realAccount && pending && (
              <p className="pc-notice" role="status">
                {companyAdmin
                  ? "계정을 확인하고 있습니다. 서버 상태에 따라 몇 초 걸릴 수 있습니다."
                  : signup
                    ? "고객 계정을 만들고 있습니다."
                    : "계정을 확인하고 있습니다."}
              </p>
            )}
            <button
              className="pc-button pc-primary bw-entry-submit"
              type="submit"
              disabled={pending}
            >
              {signup ? (pending ? "회원가입 중" : "회원가입") : pending ? "로그인 중" : "로그인"}
              <span aria-hidden="true">→</span>
            </button>
          </form>
          {!companyAdmin && (
            <p className="bw-entry-switch-mode">
              <span>{signup ? "이미 둘러보셨나요?" : "BUILDWISE가 처음이신가요?"}</span>
              <button type="button" disabled={pending} onClick={changeMode}>
                {signup ? "로그인으로 돌아가기" : "회원가입"}
              </button>
            </p>
          )}
          {notice && (
            <p className="pc-notice" role="status">
              {notice}
            </p>
          )}
          {companyAdmin?.domain === "interior" ? (
            import.meta.env.DEV && (
              <div className="pc-login-demo">
                <p className="bw-entry-demo-divider">로그인 없이 둘러보기</p>
                <p className="pc-fineprint">
                  인테리어 기업은 가상 데이터 시연 화면이 없습니다. 개발 서버에서는 예시 데이터로
                  관리자 화면을 볼 수 있습니다.
                </p>
                <a className="pc-button pc-secondary" href="?admin-preview#admin-interior">
                  예시 데이터로 관리자 화면 보기 (개발 서버)
                </a>
              </div>
            )
          ) : store?.storefront === "interior" ? (
            <div className="pc-login-demo">
              <p className="bw-entry-demo-divider">게스트 상담</p>
              <button
                type="button"
                className="pc-button pc-secondary"
                disabled={pending}
                onClick={store.onInteriorExample}
              >
                로그인 없이 가구 상담 시작 <span aria-hidden="true">↗</span>
              </button>
            </div>
          ) : (
            <div className="pc-login-demo">
              <p className="bw-entry-demo-divider">
                {companyAdmin
                  ? "로그인 없이 가상 PC 기업으로 둘러보기"
                  : customerAccount
                    ? "게스트 상담"
                    : "입력 없이 빠르게 둘러보기"}
              </p>
              {account !== "business" ? (
                <button
                  type="button"
                  className="pc-button pc-secondary"
                  disabled={pending}
                  onClick={() => enter()}
                >
                  {customerAccount ? "로그인 없이 PC 상담 시작" : "개인용 시연으로 시작"}{" "}
                  <span aria-hidden="true">↗</span>
                </button>
              ) : (
                <div className="pc-role-buttons">
                  <button
                    type="button"
                    className="pc-button pc-secondary"
                    disabled={pending}
                    onClick={() => enter("admin", "가상관리")}
                  >
                    관리자로 시연 <span aria-hidden="true">↗</span>
                  </button>
                  <button
                    type="button"
                    className="pc-button pc-secondary"
                    disabled={pending}
                    onClick={() => enter("agent", "가상상담")}
                  >
                    상담원으로 시연 <span aria-hidden="true">↗</span>
                  </button>
                </div>
              )}
              {import.meta.env.DEV && companyAdmin && (
                <a className="pc-button pc-secondary" href="?admin-preview#admin-pc">
                  예시 데이터로 관리자 화면 보기 (개발 서버)
                </a>
              )}
            </div>
          )}
          {!realAccount && (
            <p className="pc-fineprint bw-entry-privacy">
              원하는 아이디와 비밀번호로 체험하세요.
              <br />
              비밀번호는 저장하거나 전송하지 않습니다.
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
