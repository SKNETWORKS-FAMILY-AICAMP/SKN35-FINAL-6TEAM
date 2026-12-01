import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { components } from "../../../api/pcSchema";
import "./stockWorkspace.css";

type AdminSession = components["schemas"]["PcAdminSessionOut"];
type StockPart = components["schemas"]["PcStockPart"];
type StockPage = components["schemas"]["PcStockPage"];
type StockUpdate = components["schemas"]["PcStockUpdate"];

const PREFIX = "/api/pc-admin";
const PAGE_SIZE = 25;
const MAX_QUANTITY = 4_294_967_295;

class StockRequestError extends Error {
  constructor(readonly status: number) {
    super(`Stock request failed (${status})`);
  }
}

async function request(
  path: string,
  {
    method = "GET",
    body,
    signal,
  }: { method?: "GET" | "POST" | "PATCH" | "DELETE"; body?: object; signal?: AbortSignal } = {},
) {
  const headers = new Headers();
  if (method !== "GET") headers.set("X-PC-Admin-Request", "1");
  if (body) headers.set("Content-Type", "application/json");
  const response = await fetch(PREFIX + path, {
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!response.ok) throw new StockRequestError(response.status);
  return response;
}

type Access =
  | { state: "checking" }
  | { state: "login"; message?: string }
  | { state: "denied" }
  | { state: "ready"; session: AdminSession };

function isAccessError(error: unknown): error is StockRequestError {
  return error instanceof StockRequestError && (error.status === 401 || error.status === 403);
}

export function StockWorkspace({ onBack }: { onBack: () => void }) {
  const [access, setAccess] = useState<Access>({ state: "checking" });
  const [pending, setPending] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function checkSession() {
      try {
        const response = await request("/session", { signal: controller.signal });
        const session: AdminSession = await response.json();
        if (!controller.signal.aborted) setAccess({ state: "ready", session });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isAccessError(error)) {
          setAccess({ state: error.status === 401 ? "login" : "denied" });
        } else {
          setAccess({ state: "login", message: "재고 관리 서버에 연결하지 못했습니다." });
        }
      }
    }
    void checkSession();
    return () => controller.abort();
  }, []);

  const loseAccess = useCallback((status: number) => {
    setErrorMessage("");
    setAccess(
      status === 403
        ? { state: "denied" }
        : { state: "login", message: "로그인이 만료되었습니다. 다시 로그인해 주세요." },
    );
  }, []);

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const loginId = String(values.get("login_id") ?? "").trim();
    const password = String(values.get("password") ?? "");
    if (!loginId || !password) {
      setErrorMessage("관리자 아이디와 비밀번호를 모두 입력해 주세요.");
      return;
    }
    const passwordInput = form.elements.namedItem("password") as HTMLInputElement;
    passwordInput.value = "";
    setAccess({ state: "login" });
    setErrorMessage("");
    setPending(true);
    try {
      const response = await request("/session", {
        method: "POST",
        body: { login_id: loginId, password },
      });
      const session: AdminSession = await response.json();
      setAccess({ state: "ready", session });
    } catch (error) {
      if (isAccessError(error) && error.status === 403) loseAccess(error.status);
      else if (isAccessError(error)) setErrorMessage("아이디 또는 비밀번호를 확인해 주세요.");
      else setErrorMessage("관리자 로그인에 실패했습니다. 잠시 후 다시 시도해 주세요.");
    } finally {
      setPending(false);
    }
  }

  async function logout() {
    if (pending) return;
    setErrorMessage("");
    setPending(true);
    try {
      await request("/session", { method: "DELETE" });
      setAccess({ state: "login" });
    } catch (error) {
      if (isAccessError(error)) loseAccess(error.status);
      else setErrorMessage("로그아웃을 확인하지 못했습니다. 다시 시도해 주세요.");
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="stock-workspace">
      <header className="stock-heading">
        <div>
          <button className="stock-back" type="button" onClick={onBack} disabled={pending}>
            ← 시작 화면
          </button>
          <h1>재고 관리</h1>
          {access.state === "ready" && <p>{access.session.company_name}</p>}
        </div>
        {access.state === "ready" && (
          <button type="button" onClick={() => void logout()} disabled={pending}>
            {pending ? "로그아웃 중" : "로그아웃"}
          </button>
        )}
      </header>
      {errorMessage && (
        <p className="stock-alert" role="alert">
          {errorMessage}
        </p>
      )}
      {access.state === "checking" && <p role="status">관리자 세션을 확인하고 있습니다.</p>}
      {access.state === "denied" && (
        <p className="stock-alert" role="alert">
          재고를 관리할 권한이 없습니다.
        </p>
      )}
      {access.state === "login" && (
        <section className="stock-card stock-login" aria-labelledby="stock-login-heading">
          <h2 id="stock-login-heading">관리자 로그인</h2>
          {access.message && <p role="status">{access.message}</p>}
          <form onSubmit={(event) => void login(event)}>
            <label>
              관리자 아이디
              <input name="login_id" autoComplete="username" required maxLength={191} />
            </label>
            <label>
              비밀번호
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                required
                maxLength={256}
              />
            </label>
            <button className="stock-primary" type="submit" disabled={pending}>
              {pending ? "로그인 중" : "로그인"}
            </button>
          </form>
        </section>
      )}
      {access.state === "ready" && <StockList onAccessLost={loseAccess} disabled={pending} />}
    </main>
  );
}

type ListResult = { key: string } & ({ page: StockPage } | { error: string });

function StockList({
  onAccessLost,
  disabled,
}: {
  onAccessLost: (status: number) => void;
  disabled: boolean;
}) {
  const [query, setQuery] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<ListResult | null>(null);
  const after = cursors.at(-1) ?? null;
  const key = JSON.stringify([query, after, revision]);
  const current = result?.key === key ? result : null;
  const page = current && "page" in current ? current.page : null;

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (query) params.set("query", query);
    if (after) params.set("after", after);
    async function loadParts() {
      try {
        const response = await request(`/parts?${params}`, { signal: controller.signal });
        const page: StockPage = await response.json();
        if (!controller.signal.aborted) setResult({ key, page });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isAccessError(error)) onAccessLost(error.status);
        else setResult({ key, error: "상품 목록을 불러오지 못했습니다." });
      }
    }
    void loadParts();
    return () => controller.abort();
  }, [query, after, key, onAccessLost]);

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
    <section className="stock-card stock-list" aria-label="상품 재고">
      <form className="stock-search" role="search" onSubmit={search}>
        <label>
          상품 검색
          <input type="search" name="query" maxLength={150} placeholder="부품명 또는 브랜드" />
        </label>
        <button className="stock-primary" type="submit" disabled={disabled}>
          검색
        </button>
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
                <th scope="col">상품명</th>
                <th scope="col">현재 재고</th>
                <th scope="col">재고 수량 수정</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((part) => (
                <StockRow
                  key={part.part_id}
                  part={part}
                  onSaved={updateRow}
                  onAccessLost={onAccessLost}
                  onReload={reload}
                  disabled={disabled}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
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
    </section>
  );
}

function StockRow({
  part,
  onSaved,
  onAccessLost,
  onReload,
  disabled,
}: {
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
  const number = Number(draft);
  const quantity = /^[0-9]{1,10}$/.test(draft) && number <= MAX_QUANTITY ? number : null;
  const invalid = draft !== "" && quantity === null;
  const locked = disabled || pending || stale;
  const canSave = !locked && quantity !== null && quantity !== part.stock_quantity;

  function changeDraft(value: string) {
    setDraft(value);
    setMessage(null);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSave) return;
    setPending(true);
    setMessage(null);
    const body: StockUpdate = {
      stock_quantity: quantity,
      expected_stock_quantity: part.stock_quantity,
    };
    try {
      const response = await request(`/parts/${encodeURIComponent(part.part_id)}/stock`, {
        method: "PATCH",
        body,
      });
      const updated: StockPart = await response.json();
      setDraft(updated.stock_quantity?.toString() ?? "");
      onSaved(updated);
      setMessage({ text: "저장했습니다." });
    } catch (error) {
      if (isAccessError(error)) onAccessLost(error.status);
      else if (error instanceof StockRequestError && error.status === 409) {
        setStale(true);
        setMessage({ text: "다른 곳에서 재고를 수정했습니다. 다시 불러와 주세요.", error: true });
      } else {
        setMessage({ text: "재고를 저장하지 못했습니다. 다시 시도해 주세요.", error: true });
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <tr>
      <th scope="row">{part.name}</th>
      <td>
        {part.stock_quantity === null
          ? "미확인"
          : `${part.stock_quantity.toLocaleString("ko-KR")}개`}
      </td>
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
    </tr>
  );
}
