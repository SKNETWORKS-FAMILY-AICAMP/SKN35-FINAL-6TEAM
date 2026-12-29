// 공통 화면 조각: 카드·배지·모달·차트(SVG, 패키지 추가 없음 — 설계 9장)
import { Children, Fragment, useEffect, type ReactNode } from "react";
import { PRIORITY_LABEL, TYPE_LABEL } from "./format";
import type { Priority, TicketType } from "./types";

export function Panel({
  title,
  action,
  children,
  className,
}: {
  title?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`adm-panel ${className ?? ""}`}>
      {(title || action) && (
        <header className="adm-panel-head">
          {title && <h2>{title}</h2>}
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function Kpi({
  label,
  value,
  hint,
  tone,
  onClick,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "warn" | "bad" | "ok";
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      className={`adm-kpi ${tone ? `is-${tone}` : ""}`}
      onClick={onClick}
      disabled={!onClick}
    >
      <span className="adm-kpi-label">{label}</span>
      <strong className="adm-kpi-value">{value}</strong>
      {hint && <span className="adm-kpi-hint">{hint}</span>}
    </button>
  );
}

export function TypeBadge({ type }: { type: TicketType }) {
  return <span className={`adm-badge type-${type.toLowerCase()}`}>{TYPE_LABEL[type]}</span>;
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span className={`adm-badge prio-${priority.toLowerCase()}`}>{PRIORITY_LABEL[priority]}</span>
  );
}

export function Badge({
  children,
  tone,
}: {
  children: ReactNode;
  tone?: "ok" | "warn" | "bad" | "muted" | "accent";
}) {
  return <span className={`adm-badge ${tone ? `is-${tone}` : ""}`}>{children}</span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="adm-empty">{children}</p>;
}

export function Modal({
  title,
  onClose,
  children,
  wide,
}: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="adm-modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className={`adm-modal ${wide ? "is-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="adm-modal-head">
          <h2>{title}</h2>
          <button type="button" className="adm-icon-btn" onClick={onClose} aria-label="닫기">
            ✕
          </button>
        </header>
        <div className="adm-modal-body">{children}</div>
      </div>
    </div>
  );
}

// ---------- 차트 ----------

const PALETTE = [
  "#15857d",
  "#3d7be0",
  "#e08a2e",
  "#8e5cd9",
  "#d4566b",
  "#4aa35a",
  "#c9a227",
  "#5c6f7a",
];

export function LineChart({
  points,
  format,
}: {
  points: { label: string; value: number }[];
  format: (v: number) => string;
}) {
  const width = 640;
  const height = 200;
  const pad = { l: 46, r: 12, t: 14, b: 26 };
  const max = Math.max(1, ...points.map((p) => p.value));
  const x = (i: number) => pad.l + (i * (width - pad.l - pad.r)) / Math.max(points.length - 1, 1);
  const y = (v: number) => pad.t + (1 - v / max) * (height - pad.t - pad.b);
  const path = points
    .map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`)
    .join(" ");
  const area = `${path} L${x(points.length - 1)},${height - pad.b} L${x(0)},${height - pad.b} Z`;
  const step = Math.ceil(points.length / 7);
  return (
    <svg className="adm-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="매출 추이">
      {[0, 0.5, 1].map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={width - pad.r} y1={y(max * t)} y2={y(max * t)} className="grid" />
          <text x={pad.l - 6} y={y(max * t) + 4} textAnchor="end" className="axis">
            {format(max * t)}
          </text>
        </g>
      ))}
      <path d={area} className="area" />
      <path d={path} className="line" />
      {points.map((p, i) => (
        <g key={p.label}>
          <circle cx={x(i)} cy={y(p.value)} r={3} className="dot">
            <title>{`${p.label}: ${format(p.value)}`}</title>
          </circle>
          {i % step === 0 && (
            <text x={x(i)} y={height - 8} textAnchor="middle" className="axis">
              {p.label}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

export function Donut({
  slices,
  center,
}: {
  slices: { label: string; value: number }[];
  center: ReactNode;
}) {
  const total = slices.reduce((s, x) => s + x.value, 0) || 1;
  let angle = -Math.PI / 2;
  const r = 70;
  const arcs = slices.map((s, i) => {
    const sweep = (s.value / total) * Math.PI * 2;
    const start = angle;
    angle += sweep;
    const large = sweep > Math.PI ? 1 : 0;
    const p = (a: number) =>
      `${(90 + r * Math.cos(a)).toFixed(2)},${(90 + r * Math.sin(a)).toFixed(2)}`;
    const d =
      slices.length === 1
        ? `M90,20 A70,70 0 1 1 89.99,20`
        : `M${p(start)} A${r},${r} 0 ${large} 1 ${p(angle)}`;
    return (
      <path key={s.label} d={d} stroke={PALETTE[i % PALETTE.length]} className="arc">
        <title>{`${s.label} ${((s.value / total) * 100).toFixed(1)}%`}</title>
      </path>
    );
  });
  return (
    <div className="adm-donut">
      <svg viewBox="0 0 180 180" role="img" aria-label="분야별 비중">
        {arcs}
      </svg>
      <div className="adm-donut-center">{center}</div>
      <ul className="adm-legend">
        {slices.map((s, i) => (
          <li key={s.label}>
            <i style={{ background: PALETTE[i % PALETTE.length] }} />
            {s.label}
            <b>{((s.value / total) * 100).toFixed(1)}%</b>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PairBars({ rows }: { rows: { label: string; a: number; b: number }[] }) {
  const max = Math.max(1, ...rows.flatMap((r) => [r.a, r.b]));
  return (
    <div className="adm-pairbars">
      <div className="adm-pairbars-legend">
        <span>
          <i className="is-a" />
          상담에서 원한 분야
        </span>
        <span>
          <i className="is-b" />
          실제 판매 수량
        </span>
      </div>
      {rows.map((r) => (
        <div className="adm-pairbar" key={r.label}>
          <span className="adm-pairbar-label">{r.label}</span>
          <div className="adm-pairbar-track">
            <span className="is-a" style={{ width: `${(r.a / max) * 100}%` }}>
              {r.a || ""}
            </span>
            <span className="is-b" style={{ width: `${(r.b / max) * 100}%` }}>
              {r.b || ""}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}

export function HBars({
  rows,
  format,
}: {
  rows: { label: string; value: number; sub?: string }[];
  format: (v: number) => string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ol className="adm-hbars">
      {rows.map((r, i) => (
        <li key={`${r.label}-${i}`}>
          <span className="adm-hbar-rank">{i + 1}</span>
          <div className="adm-hbar-body">
            <div className="adm-hbar-text">
              <span className="adm-hbar-label">{r.label}</span>
              {r.sub && <small>{r.sub}</small>}
            </div>
            <div className="adm-hbar-track">
              <span style={{ width: `${(r.value / max) * 100}%` }} />
            </div>
          </div>
          <b>{format(r.value)}</b>
        </li>
      ))}
    </ol>
  );
}

/** 여러 문장을 문장마다 줄을 바꿔 보여 준다. 안에 든 굵은 글씨 같은 요소는 그대로 둔다 */
export function Say({ children }: { children: ReactNode }) {
  return Children.map(children, (child) =>
    typeof child === "string"
      ? child.split(/(?<=[가-힣)'"][.?!]) +(?=\S)/).map((sentence, i) => (
          <Fragment key={i}>
            {i > 0 && <br />}
            {sentence}
          </Fragment>
        ))
      : child,
  );
}

/** "1) … 2) … 근거: [코드]"로 붙여 저장된 처리 제안을 한 줄에 하나씩 보여 준다. sources가 있으면 근거를 문서 이름으로 적는다 */
export function Suggestion({ text, sources }: { text: string; sources?: string[] }) {
  const [body, codes] = text.split(/ 근거: (?=\[)/);
  const steps = body
    .split(/(?:^|\s)\d+\) /)
    .map((s) => s.trim())
    .filter(Boolean);
  const names = [...new Set(sources)];
  return (
    <div className="suggestion">
      {steps.length > 1 ? (
        <ol>
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : (
        <p>
          <Say>{body}</Say>
        </p>
      )}
      {codes && !!names.length && <small>근거: {names.join(", ")}</small>}
    </div>
  );
}
