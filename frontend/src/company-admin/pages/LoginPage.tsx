// 기업 로그인 · 회원가입(아이디 · 비밀번호 · 기업 인증번호) — 판매자 화면 정리 1장
import { useState, type FormEvent } from "react";
import { api } from "../api";
import type { Staff } from "../types";

export function LoginPage({ onLogin }: { onLogin: (staff: Staff) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [form, setForm] = useState({
    login_id: "",
    password: "",
    display_name: "",
    invite_code: "",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [key]: e.target.value });

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const staff =
        mode === "login"
          ? await api.post<Staff>("/api/auth/login", {
              login_id: form.login_id,
              password: form.password,
            })
          : await api.post<Staff>("/api/auth/signup/staff", form);
      onLogin(staff);
    } catch (e) {
      setError(e instanceof Error ? e.message : "로그인하지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  async function demo(role: "ADMIN" | "AGENT") {
    setBusy(true);
    setError("");
    try {
      onLogin(await api.post<Staff>("/api/auth/demo", { role }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "시연 계정으로 들어가지 못했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="adm-root adm-login">
      <div className="adm-login-card">
        <div className="adm-brand is-large">
          <span className="adm-brand-mark">B</span>
          <span>
            BUILDWISE
            <small>고객센터 관리</small>
          </span>
        </div>
        <section className="adm-demo-entry" aria-label="빠른 시연">
          <p className="adm-demo-entry-title">입력 없이 바로 둘러보기</p>
          <div className="adm-demo-entry-buttons">
            <button
              type="button"
              className="adm-btn is-primary"
              disabled={busy}
              onClick={() => demo("ADMIN")}
            >
              관리자로 시연<small>모든 메뉴</small>
            </button>
            <button type="button" className="adm-btn" disabled={busy} onClick={() => demo("AGENT")}>
              상담원으로 시연<small>통계·문서·직원 🔒</small>
            </button>
          </div>
        </section>
        <div className="adm-divider">
          <span>또는 직원 계정으로</span>
        </div>
        <div className="adm-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={mode === "login" ? "is-active" : ""}
            onClick={() => setMode("login")}
          >
            로그인
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signup"}
            className={mode === "signup" ? "is-active" : ""}
            onClick={() => setMode("signup")}
          >
            직원 회원가입
          </button>
        </div>
        <form onSubmit={submit} className="adm-form">
          <label>
            아이디
            <input
              value={form.login_id}
              onChange={set("login_id")}
              autoComplete="username"
              required
              minLength={3}
            />
          </label>
          <label>
            비밀번호
            <input
              type="password"
              value={form.password}
              onChange={set("password")}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              required
              minLength={mode === "login" ? 4 : 8}
            />
          </label>
          {mode === "signup" && (
            <>
              <label>
                이름
                <input value={form.display_name} onChange={set("display_name")} required />
              </label>
              <label>
                기업 인증번호
                <input
                  value={form.invite_code}
                  onChange={set("invite_code")}
                  placeholder="관리자에게 받은 번호"
                  required
                />
              </label>
              <p className="adm-muted">인증번호로 소속 기업·역할·부서가 정해집니다.</p>
            </>
          )}
          {error && (
            <p className="adm-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="adm-btn is-primary is-block" disabled={busy}>
            {busy ? "확인 중…" : mode === "login" ? "로그인" : "가입하고 시작"}
          </button>
        </form>
        <a className="adm-back" href="/">
          ← 손님 상담 화면으로
        </a>
      </div>
    </div>
  );
}
