/** 가구 상담에서 실제로 끝난 계산을 AI 팀 사무실 이벤트로 남긴다. 기다리는 시간을 만들지 않는다. */
import { useCallback, useReducer, useRef } from "react";
import type { AgentEvent, Team } from "../../api/client";
import { initialOfficeState, officeReducer } from "../office/officeState";

type Kind = Pick<AgentEvent, "type" | "status">;

const KINDS = {
  done: { type: "task.completed", status: "completed" },
  ask: { type: "task.needs_input", status: "needs_input" },
  fix: { type: "task.completed", status: "needs_revision" },
  fail: { type: "task.failed", status: "failed" },
} satisfies Record<string, Kind>;

export function useInteriorOffice(sessionId: string) {
  const [office, dispatch] = useReducer(officeReducer, undefined, initialOfficeState);
  const counter = useRef({ seq: 0, version: 0 });

  const emit = useCallback(
    (kind: Kind, team: Team | null, message: string) => {
      counter.current.seq += 1;
      dispatch({
        ...kind,
        team,
        message,
        company_id: 0,
        session_id: sessionId,
        requirement_version: counter.current.version,
        run_id: counter.current.version ? `${sessionId}/${counter.current.version}` : null,
        seq: counter.current.seq,
        occurred_at: new Date().toISOString(),
      });
    },
    [sessionId],
  );

  /** 조건이 바뀌면 새 번호로 시작하고 앞선 팀 작업은 지운다 */
  const start = useCallback(
    (message: string) => {
      counter.current.version += 1;
      emit({ type: "requirements.updated", status: "completed" }, "consultation", message);
      // 계산은 바로 끝난다. 다음 일은 고객이 고르는 것이다.
      emit({ type: "run.needs_input", status: "needs_input" }, null, "가구를 골라 주세요.");
    },
    [emit],
  );

  const report = useCallback(
    (team: Team, kind: keyof typeof KINDS, message: string) => {
      if (counter.current.version) emit(KINDS[kind], team, message);
    },
    [emit],
  );

  const wait = useCallback(
    (message: string) => {
      if (counter.current.version)
        emit({ type: "run.needs_input", status: "needs_input" }, null, message);
    },
    [emit],
  );

  const finish = useCallback(
    (message: string) => emit({ type: "run.completed", status: "completed" }, null, message),
    [emit],
  );

  return { office, start, report, wait, finish };
}

export type InteriorOffice = ReturnType<typeof useInteriorOffice>;
