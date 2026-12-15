import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "../../../api/pcSchema";
import {
  AdminRequestError,
  getAdminSession,
  isAdminAccessError,
  requestAdmin,
  type AdminDomain,
  type AdminSession,
} from "./adminSession";
import "./stockWorkspace.css";

type StockPart = components["schemas"]["PcStockPart"];
type StockPage = components["schemas"]["PcStockPage"];
type StockUpdate = components["schemas"]["PcStockUpdate"];
type WorkspaceTab = "overview" | "inventory";

const STOCK_PATHS = { pc: "/parts", interior: "/items" } as const;
const PAGE_SIZE = 25;
const MAX_QUANTITY = 4_294_967_295;
const WORKSPACE_TABS = [
  { id: "overview", label: "개요" },
  { id: "inventory", label: "재고 관리" },
] as const;

interface StockWorkspaceProps {
  domain: AdminDomain;
  initialSession?: AdminSession;
  onLoginRequired: (message?: string) => void;
  onLogout: () => void;
}

export function StockWorkspace({
  domain,
  initialSession,
  onLoginRequired,
  onLogout,
}: StockWorkspaceProps) {
  const [restoredSession, setRestoredSession] = useState<AdminSession | null>(null);
  const [restoreError, setRestoreError] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [accessLost, setAccessLost] = useState(false);
  const [tab, setTab] = useState<WorkspaceTab>("overview");
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState(false);
  const session = accessLost ? null : (initialSession ?? restoredSession);

  const loseAccess = useCallback(
    (status: number) => {
      setAccessLost(true);
      onLoginRequired(
        status === 403
          ? "이 기업의 재고를 관리할 권한이 없습니다."
          : "로그인이 만료되었습니다. 다시 로그인해 주세요.",
      );
    },
    [onLoginRequired],
  );

  useEffect(() => {
    if (initialSession) return;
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
  }, [domain, initialSession, loseAccess, onLoginRequired, restoreAttempt]);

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
      <main className="stock-workspace">
        {restoreError ? (
          <section className="stock-card stock-state" aria-label="관리자 연결">
            <p className="stock-alert" role="alert">
              관리자 세션을 확인하지 못했습니다.
            </p>
            <button
              type="button"
              onClick={() => {
                setRestoreError(false);
                setRestoreAttempt((previous) => previous + 1);
              }}
            >
              다시 시도
            </button>
          </section>
        ) : (
          <p role="status">관리자 세션을 확인하고 있습니다.</p>
        )}
      </main>
    );
  }

  const itemCount =
    domain === "interior" &&
    "catalog_item_count" in session &&
    typeof session.catalog_item_count === "number"
      ? session.catalog_item_count
      : null;

  return (
    <main className="stock-workspace">
      <header className="stock-heading">
        <div>
          <h1>관리자 화면</h1>
          <p>{session.company_name}</p>
        </div>
        <button type="button" onClick={() => void logout()} disabled={loggingOut}>
          {loggingOut ? "로그아웃 중" : "로그아웃"}
        </button>
      </header>
      {logoutError && (
        <p className="stock-alert" role="alert">
          로그아웃을 확인하지 못했습니다. 다시 시도해 주세요.
        </p>
      )}
      <nav className="stock-tabs" aria-label="관리자 메뉴">
        {WORKSPACE_TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            aria-current={tab === id ? "page" : undefined}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </nav>
      {tab === "overview" ? (
        <section className="stock-card" aria-labelledby="stock-overview-title">
          <h2 id="stock-overview-title">카탈로그 개요</h2>
          <dl className="stock-summary">
            <div>
              <dt>상품 유형</dt>
              <dd>{domain === "pc" ? "PC 부품" : "가구 상품"}</dd>
            </div>
            {itemCount !== null && (
              <div>
                <dt>등록 상품</dt>
                <dd>{itemCount.toLocaleString("ko-KR")}개</dd>
              </div>
            )}
          </dl>
        </section>
      ) : (
        <StockList domain={domain} onAccessLost={loseAccess} disabled={loggingOut} />
      )}
    </main>
  );
}

type ListResult = { key: string } & ({ page: StockPage } | { error: string });

export function StockList({
  domain,
  onAccessLost,
  disabled,
  readOnly = false,
}: {
  domain: AdminDomain;
  onAccessLost: (status: number) => void;
  disabled: boolean;
  readOnly?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<ListResult | null>(null);
  const after = cursors.at(-1) ?? null;
  const key = JSON.stringify([domain, query, after, revision]);
  const current = result?.key === key ? result : null;
  const page = current && "page" in current ? current.page : null;

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (query) params.set("query", query);
    if (after) params.set("after", after);
    async function loadStock() {
      try {
        const response = await requestAdmin(domain, `${STOCK_PATHS[domain]}?${params}`, {
          signal: controller.signal,
        });
        const page: StockPage = await response.json();
        if (!controller.signal.aborted) setResult({ key, page });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isAdminAccessError(error)) onAccessLost(error.status);
        else setResult({ key, error: "상품 목록을 불러오지 못했습니다." });
      }
    }
    void loadStock();
    return () => controller.abort();
  }, [domain, query, after, key, onAccessLost]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setQuery(String(values.get("query") ?? "").trim());
    setCursors([null]);
    reload();
  }

  function reload() {
    setRevision((previous) => previous + 1);
  }

  function updateRow(updated: StockPart) {
    setResult((previous) => {
      if (previous?.key !== key || !("page" in previous)) return previous;
      const items = previous.page.items.map((part) =>
        part.part_id === updated.part_id ? updated : part,
      );
      return { key, page: { ...previous.page, items } };
    });
  }

  return (
    <section className="stock-card" aria-labelledby="stock-list-title">
      <h2 id="stock-list-title">재고 목록</h2>
      <form className="stock-search" role="search" onSubmit={search}>
        <label>
          상품 검색
          <input
            type="search"
            name="query"
            maxLength={150}
            placeholder={domain === "pc" ? "부품명 또는 브랜드" : "상품명, 색상, SKU"}
          />
        </label>
        <button className="stock-primary" type="submit" disabled={disabled}>
          검색
        </button>
        {readOnly && (
          <button type="button" onClick={reload} disabled={disabled || !current}>
            새로고침
          </button>
        )}
      </form>
      {!current && <p role="status">상품을 불러오고 있습니다.</p>}
      {current && "error" in current && (
        <div className="stock-load-error">
          <p className="stock-alert" role="alert">
            {current.error}
          </p>
          <button type="button" onClick={reload} disabled={disabled}>
            다시 시도
          </button>
        </div>
      )}
      {page?.items.length === 0 && <p role="status">검색 조건에 맞는 상품이 없습니다.</p>}
      {!!page?.items.length && (
        <div className="stock-table-wrap" tabIndex={0} role="region" aria-label="상품 재고 목록">
          <table aria-label="상품 재고 목록">
            <thead>
              <tr>
                {readOnly && <th scope="col">부품 번호</th>}
                <th scope="col">상품명</th>
                <th scope="col">현재 재고</th>
                {!readOnly && <th scope="col">재고 수량 수정</th>}
              </tr>
            </thead>
            <tbody>
              {page.items.map((part) => (
                <tr key={part.part_id}>
                  {readOnly && <td>{part.part_id}</td>}
                  <th scope="row">{part.name}</th>
                  <td>
                    {part.stock_quantity === null
                      ? "미확인"
                      : `${part.stock_quantity.toLocaleString("ko-KR")}개`}
                  </td>
                  {!readOnly && (
                    <StockEditor
                      domain={domain}
                      part={part}
                      onSaved={updateRow}
                      onAccessLost={onAccessLost}
                      onReload={reload}
                      disabled={disabled}
                    />
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(cursors.length > 1 || page?.next_after) && (
        <nav className="stock-pagination" aria-label="상품 목록 페이지">
          <button
            type="button"
            disabled={disabled || cursors.length === 1}
            onClick={() => setCursors((previous) => previous.slice(0, -1))}
          >
            이전
          </button>
          <span>{cursors.length} 페이지</span>
          <button
            type="button"
            disabled={disabled || !page?.next_after}
            onClick={() => {
              if (page?.next_after) setCursors([...cursors, page.next_after]);
            }}
          >
            다음
          </button>
        </nav>
      )}
    </section>
  );
}

function StockEditor({
  domain,
  part,
  onSaved,
  onAccessLost,
  onReload,
  disabled,
}: {
  domain: AdminDomain;
  part: StockPart;
  onSaved: (part: StockPart) => void;
  onAccessLost: (status: number) => void;
  onReload: () => void;
  disabled: boolean;
}) {
  const [draft, setDraft] = useState(part.stock_quantity?.toString() ?? "");
  const [pending, setPending] = useState(false);
  const [stale, setStale] = useState(false);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const saveRequest = useRef<AbortController | null>(null);
  const number = Number(draft);
  const quantity = /^[0-9]{1,10}$/.test(draft) && number <= MAX_QUANTITY ? number : null;
  const invalid = draft !== "" && quantity === null;
  const locked = disabled || pending || stale;
  const canSave = !locked && quantity !== null && quantity !== part.stock_quantity;

  useEffect(() => () => saveRequest.current?.abort(), []);

  function changeDraft(value: string) {
    setDraft(value);
    setMessage(null);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave || saveRequest.current) return;
    const controller = new AbortController();
    saveRequest.current = controller;
    setPending(true);
    setMessage(null);
    const body: StockUpdate = {
      stock_quantity: quantity,
      expected_stock_quantity: part.stock_quantity,
    };
    try {
      const response = await requestAdmin(
        domain,
        `${STOCK_PATHS[domain]}/${encodeURIComponent(part.part_id)}/stock`,
        { method: "PATCH", body, signal: controller.signal },
      );
      const updated: StockPart = await response.json();
      if (controller.signal.aborted) return;
      setDraft(updated.stock_quantity?.toString() ?? "");
      onSaved(updated);
      setMessage({ text: "저장했습니다." });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (isAdminAccessError(error)) onAccessLost(error.status);
      else if (error instanceof AdminRequestError && error.status === 409) {
        setStale(true);
        setMessage({ text: "다른 곳에서 재고를 수정했습니다. 다시 불러와 주세요.", error: true });
      } else {
        setMessage({ text: "재고를 저장하지 못했습니다. 다시 시도해 주세요.", error: true });
      }
    } finally {
      saveRequest.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return (
    <td>
      <form className="stock-edit" onSubmit={(event) => void save(event)}>
        <button
          type="button"
          aria-label={`${part.name} 재고 1개 감소`}
          disabled={locked || quantity === null || quantity === 0}
          onClick={() => quantity !== null && changeDraft(String(quantity - 1))}
        >
          −1
        </button>
        <input
          aria-label={`${part.name} 재고 수량`}
          aria-invalid={invalid || undefined}
          inputMode="numeric"
          maxLength={10}
          value={draft}
          placeholder="미확인"
          onChange={(event) => changeDraft(event.target.value)}
          disabled={locked}
        />
        <button
          type="button"
          aria-label={`${part.name} 재고 1개 증가`}
          disabled={locked || quantity === null || quantity === MAX_QUANTITY}
          onClick={() => quantity !== null && changeDraft(String(quantity + 1))}
        >
          +1
        </button>
        <button className="stock-primary" type="submit" disabled={!canSave}>
          {pending ? "저장 중" : "저장"}
        </button>
      </form>
      {invalid && (
        <p className="stock-validation" role="alert">
          0부터 4,294,967,295까지 정수를 입력해 주세요.
        </p>
      )}
      {message && (
        <p
          className={message.error ? "stock-validation" : "stock-success"}
          role={message.error ? "alert" : "status"}
        >
          {message.text}
        </p>
      )}
      {stale && (
        <button className="stock-reload" type="button" disabled={disabled} onClick={onReload}>
          재고 다시 불러오기
        </button>
      )}
    </td>
  );
}
