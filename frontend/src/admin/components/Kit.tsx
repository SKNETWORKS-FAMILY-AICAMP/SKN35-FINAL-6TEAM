import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { formatDateTime } from "../format";
import { ActorMark, type Actor } from "./AdminParts";

/** 둘 이상 중 하나를 고르는 단추 묶음. 건수는 글자로 함께 보인다. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="adm-seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
          {option.count !== undefined && <span className="adm-num"> {option.count}</span>}
        </button>
      ))}
    </div>
  );
}

/** 되돌리기 어려운 일을 하기 전 한 번 더 묻는다. */
export function ConfirmBox({
  title,
  children,
  confirmLabel,
  danger = false,
  busy,
  onConfirm,
  onCancel,
}: {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const bodyId = useId();
  useEffect(() => {
    // 확인 상자가 누른 단추 자리를 대신하므로 초점을 상자 안으로 옮긴다
    box.current?.focus();
  }, []);
  return (
    <div
      ref={box}
      className="adm-confirm"
      role="alertdialog"
      aria-label={title}
      aria-describedby={bodyId}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !busy) onCancel();
      }}
    >
      <p className="adm-confirm-title">{title}</p>
      <div className="adm-confirm-body" id={bodyId}>
        {children}
      </div>
      <div className="adm-actions">
        <button
          type="button"
          className={danger ? "adm-button adm-danger" : "adm-button adm-primary"}
          disabled={busy}
          onClick={onConfirm}
        >
          {busy ? "처리 중" : confirmLabel}
        </button>
        <button type="button" className="adm-button" disabled={busy} onClick={onCancel}>
          취소
        </button>
      </div>
    </div>
  );
}

/**
 * 서버에 이 기능이 아직 없을 때. 무엇이 비어 있는지 글로 말하고,
 * 개발 서버에서는 같은 화면을 예시 데이터로 볼 수 있게 이어 준다.
 */
export function UnavailableNote({ what, hash }: { what: string; hash: string }) {
  return (
    <div className="adm-state adm-state-pending">
      <p>{what}</p>
      {import.meta.env.DEV && (
        <a className="adm-link" href={`?admin-preview${hash}`}>
          화면 견본(예시 데이터)으로 보기
        </a>
      )}
    </div>
  );
}

/** 가로 막대 목록. 값은 숫자 글자로도 함께 보인다. */
export function BarList({
  rows,
  label,
}: {
  rows: { key: string; label: string; value: number; display: string }[];
  label: string;
}) {
  const max = Math.max(1, ...rows.map((row) => row.value));
  if (!rows.length) return <p className="adm-state">아직 셀 값이 없습니다.</p>;
  return (
    <ul className="adm-barlist" aria-label={label}>
      {rows.map((row) => (
        <li key={row.key}>
          <span className="adm-barlist-label">{row.label}</span>
          <span className="adm-barlist-track" aria-hidden="true">
            <span style={{ width: `${Math.max(2, (row.value / max) * 100)}%` }} />
          </span>
          <span className="adm-num adm-barlist-value">{row.display}</span>
        </li>
      ))}
    </ul>
  );
}

/** 기간 막대 그래프. 막대에 초점을 두면 값이 보이고, 같은 값을 표로도 볼 수 있다. */
export function Columns({
  series,
  label,
  format,
}: {
  series: { label: string; value: number; partial?: boolean }[];
  label: string;
  format: (value: number) => string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(1, ...series.map((point) => point.value));
  const shown = active ?? series.length - 1;
  return (
    <figure className="adm-columns">
      <figcaption>
        {series[shown] && (
          <span>
            <strong>{series[shown].label}</strong> {format(series[shown].value)}
            {series[shown].partial ? " (집계 중)" : ""}
          </span>
        )}
      </figcaption>
      <div className="adm-columns-plot" role="list" aria-label={label}>
        {series.map((point, index) => (
          <button
            key={point.label}
            type="button"
            role="listitem"
            className={`adm-column${index === shown ? " adm-column-on" : ""}${point.partial ? " adm-column-partial" : ""}`}
            aria-label={`${point.label} ${format(point.value)}${point.partial ? " 집계 중" : ""}`}
            onMouseEnter={() => setActive(index)}
            onFocus={() => setActive(index)}
            onMouseLeave={() => setActive(null)}
          >
            <span style={{ height: `${Math.max(2, (point.value / max) * 100)}%` }} />
            <small>{point.label}</small>
          </button>
        ))}
      </div>
    </figure>
  );
}

export interface HistoryItem {
  at: string;
  actor: Actor;
  who: string;
  text: string;
}

/** 누가 언제 무엇을 했는지. 처리 주체는 모양과 글자로 나눈다. */
export function History({ lines }: { lines: HistoryItem[] }) {
  if (!lines.length) return <p className="adm-state">처리 이력이 없습니다.</p>;
  return (
    <ol className="adm-history">
      {[...lines].reverse().map((line, index) => (
        <li key={`${line.at}-${index}`}>
          <span className="adm-history-time">{formatDateTime(line.at)}</span>
          <ActorMark actor={line.actor} />
          <span>
            <strong>{line.who}</strong> {line.text}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string;
  children: (props: {
    id: string;
    "aria-invalid"?: boolean;
    "aria-describedby"?: string;
  }) => ReactNode;
}) {
  const id = useId();
  const note = `${id}-note`;
  return (
    <div className={`adm-field${error ? " adm-field-error" : ""}`}>
      <label htmlFor={id}>{label}</label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": hint || error ? note : undefined,
      })}
      {(error || hint) && (
        <small id={note} role={error ? "alert" : undefined}>
          {error ?? hint}
        </small>
      )}
    </div>
  );
}
