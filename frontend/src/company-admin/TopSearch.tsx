// 위쪽 바 검색 (Ctrl K): 고객 이름·아이디, 이슈 제목·번호(#12)
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { STATUS_LABEL } from "./format";
import type { SearchResult } from "./types";
import { TypeBadge } from "./ui";

export function TopSearch({
  onCustomer,
  onTicket,
  onError,
}: {
  onCustomer: (id: number) => void;
  onTicket: (id: number) => void;
  onError: (e: unknown) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<SearchResult | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    const text = q.trim();
    if (!text) return;
    const timer = window.setTimeout(() => {
      api
        .get<SearchResult>(`/api/admin/search?q=${encodeURIComponent(text)}`)
        .then(setResult)
        .catch(onError);
    }, 200);
    return () => window.clearTimeout(timer);
  }, [q, onError]);

  const pick = (fn: () => void) => {
    fn();
    setOpen(false);
    setQ("");
    setResult(null);
    input.current?.blur();
  };
  const shown = q.trim() ? result : null;
  const empty = shown && !shown.customers.length && !shown.tickets.length;

  return (
    <div className="adm-search">
      <input
        ref={input}
        type="search"
        value={q}
        placeholder="고객·이슈 검색"
        aria-label="고객과 이슈 검색"
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => e.key === "Escape" && input.current?.blur()}
      />
      <kbd>Ctrl K</kbd>
      {open && shown && (
        <div className="adm-search-pop" role="listbox">
          {empty && <p className="adm-muted">찾은 결과가 없습니다.</p>}
          {shown.customers.length > 0 && <p className="adm-search-group">고객</p>}
          {shown.customers.map((c) => (
            <button
              key={`c${c.user_id}`}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(() => onCustomer(c.user_id))}
            >
              <b>{c.display_name}</b>
              <small>
                {c.login_id}
                {c.status === "BLOCKED" ? " · 차단됨" : ""}
              </small>
            </button>
          ))}
          {shown.tickets.length > 0 && <p className="adm-search-group">이슈</p>}
          {shown.tickets.map((t) => (
            <button
              key={`t${t.ticket_id}`}
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(() => onTicket(t.ticket_id))}
            >
              <span>
                <TypeBadge type={t.type} />{" "}
                <b>
                  #{t.ticket_id} {t.title}
                </b>
              </span>
              <small>
                {t.customer} · {STATUS_LABEL[t.status]}
              </small>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
