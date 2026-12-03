import { formatClock } from "../format";
import { ActorMark, type Actor } from "./AdminParts";

export interface ThreadMessage {
  message_id: number;
  author: string;
  channel: string;
  content: string;
  created_at: string;
}

/** 고객이 실제로 한 말과 상담이 낸 답을 글자로 나눠 보인다. 요약이 아니라 기록 그대로다. */
export function MessageThread({
  messages,
  answeredBy,
}: {
  messages: ThreadMessage[];
  answeredBy: string;
}) {
  if (!messages.length) return <p className="adm-state">이 상담에는 주고받은 메시지가 없습니다.</p>;
  return (
    <ol className="adm-thread">
      {messages.map((message) => {
        const customer = message.author === "customer";
        return (
          <li
            key={message.message_id}
            className={customer ? "adm-msg adm-msg-customer" : "adm-msg adm-msg-ai"}
          >
            <div className="adm-msg-head">
              <strong>{customer ? "고객 원문" : answeredBy}</strong>
              <span>
                {message.channel === "voice" ? "음성 · " : ""}
                {formatClock(message.created_at)}
              </span>
            </div>
            <p>{message.content}</p>
          </li>
        );
      })}
    </ol>
  );
}

export interface TimelineRun {
  run_id: string;
  status: string;
  started_at: string;
  finished_at: string | null;
}

export interface TimelineEvent {
  seq: number;
  run_id: string | null;
  team: string | null;
  type: string;
  status: string;
  occurred_at: string;
  message: string;
  error?: { [key: string]: unknown } | null;
  artifact_kind: string | null;
}

export interface TeamLabel {
  label: string;
  actor: Actor;
}

const RUN_STATUS: Record<string, { text: string; tone: string }> = {
  running: { text: "진행 중", tone: "run" },
  needs_input: { text: "고객 입력 대기", tone: "idle" },
  needs_revision: { text: "수정 필요", tone: "attn" },
  completed: { text: "완료", tone: "ok" },
  failed: { text: "실패", tone: "fail" },
  cancelled: { text: "취소", tone: "idle" },
  superseded: { text: "새 요청으로 대체", tone: "idle" },
};

function seconds(from: string, to: string | null) {
  if (!to) return null;
  return Math.max(0, (new Date(to).getTime() - new Date(from).getTime()) / 1000);
}

/**
 * 실행마다 한 줄. 막대 길이는 이 상담에서 가장 오래 걸린 실행 대비 걸린 시간이다.
 * 펼치면 그 실행 안의 사건을 처리 주체(AI 호출·규칙)와 함께 보인다.
 */
export function RunTimeline({
  runs,
  events,
  team,
}: {
  runs: TimelineRun[];
  events: TimelineEvent[];
  team: (code: string | null) => TeamLabel | null;
}) {
  if (!runs.length) return <p className="adm-state">기록된 실행이 없습니다.</p>;
  const longest = Math.max(1, ...runs.map((run) => seconds(run.started_at, run.finished_at) ?? 0));
  return (
    <ol className="adm-runs">
      {runs.map((run) => {
        const own = events.filter((event) => event.run_id === run.run_id);
        const label = own.find((event) => event.type === "run.started")?.message ?? "실행";
        const teamCode = own.find((event) => event.team)?.team ?? null;
        const owner = team(teamCode);
        const took = seconds(run.started_at, run.finished_at);
        const status = RUN_STATUS[run.status] ?? { text: run.status, tone: "idle" };
        const failure = own.find((event) => event.type === "run.failed");
        return (
          <li key={run.run_id} className={`adm-run adm-run-${status.tone}`}>
            <details>
              <summary>
                <span className="adm-run-time">{formatClock(run.started_at)}</span>
                <span className="adm-run-label">
                  {label}
                  {owner && <ActorMark actor={owner.actor} />}
                </span>
                <span className="adm-run-bar" aria-hidden="true">
                  <span
                    style={{ width: `${took === null ? 4 : Math.max(4, (took / longest) * 100)}%` }}
                  />
                </span>
                <span className="adm-num adm-run-took">
                  {took === null ? "–" : `${took < 10 ? took.toFixed(1) : Math.round(took)}초`}
                </span>
                <span className={`adm-run-status adm-status-${status.tone}`}>{status.text}</span>
              </summary>
              {failure && <p className="adm-run-error">실패 사유: {failure.message}</p>}
              <ol className="adm-run-events">
                {own.map((event) => {
                  const who = team(event.team);
                  return (
                    <li key={event.seq}>
                      <span className="adm-num">#{event.seq}</span>
                      <span>{who ? who.label : "실행"}</span>
                      <span>{event.message}</span>
                      {event.artifact_kind && <span className="adm-tag">결과물 저장</span>}
                    </li>
                  );
                })}
              </ol>
            </details>
          </li>
        );
      })}
    </ol>
  );
}
