import type { ReactNode } from "react";
import type { ResourceState } from "../api/useAdminResource";
import { formatClock } from "../format";

/** 업무 판 하나. 제목 줄 오른쪽에 출처·시각 같은 보조 정보를 둔다. */
export function Panel({
  title,
  meta,
  children,
  className = "",
  labelledBy,
}: {
  title: string;
  meta?: ReactNode;
  children: ReactNode;
  className?: string;
  labelledBy?: string;
}) {
  const id = labelledBy ?? `panel-${title.replace(/\s+/g, "-")}`;
  return (
    <section className={`adm-panel ${className}`} aria-labelledby={id}>
      <header className="adm-panel-head">
        <h3 id={id}>{title}</h3>
        {meta && <div className="adm-panel-meta">{meta}</div>}
      </header>
      <div className="adm-panel-body">{children}</div>
    </section>
  );
}

export type Actor = "ai" | "rule" | "tool" | "human";

const ACTOR_TEXT: Record<Actor, string> = {
  ai: "AI 호출",
  rule: "규칙",
  tool: "조회 도구",
  human: "사람",
};

/** 누가 처리했는지. 색만이 아니라 모양과 글자로 구분한다. */
export function ActorMark({ actor }: { actor: Actor }) {
  return (
    <span className={`adm-actor adm-actor-${actor}`}>
      <span className="adm-actor-shape" aria-hidden="true" />
      {ACTOR_TEXT[actor]}
    </span>
  );
}

export type Tone = "ok" | "attn" | "fail" | "idle" | "run";

const TONE_SHAPE: Record<Tone, string> = { ok: "✓", attn: "!", fail: "×", idle: "–", run: "…" };

export function StatusText({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`adm-status adm-status-${tone}`}>
      <span className="adm-status-shape" aria-hidden="true">
        {TONE_SHAPE[tone]}
      </span>
      {children}
    </span>
  );
}

/** 불러오기·연결 전·오류를 같은 자리에서 보인다. 준비됐을 때만 children 을 그린다. */
export function ResourceView<T>({
  state,
  onRetry,
  unavailable,
  children,
}: {
  state: ResourceState<T>;
  onRetry: () => void;
  unavailable: ReactNode;
  children: (data: T, info: { loadedAt: number; refreshFailed: boolean }) => ReactNode;
}) {
  if (state.status === "loading")
    return (
      <p className="adm-state" role="status">
        불러오고 있습니다.
      </p>
    );
  if (state.status === "unavailable")
    return <div className="adm-state adm-state-pending">{unavailable}</div>;
  if (state.status === "error")
    return (
      <div className="adm-state adm-state-error">
        <p role="alert">
          서버에서 읽지 못했습니다{state.httpStatus ? ` (응답 ${state.httpStatus})` : ""}.
        </p>
        <button type="button" className="adm-button" onClick={onRetry}>
          다시 읽기
        </button>
      </div>
    );
  return (
    <>
      {state.refreshFailed && (
        <p className="adm-stale" role="status">
          새로 읽지 못해 {formatClock(state.loadedAt)} 기준 값을 보이고 있습니다.
        </p>
      )}
      {children(state.data, state)}
    </>
  );
}
