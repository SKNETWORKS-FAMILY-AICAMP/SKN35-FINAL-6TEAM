import { describe, expect, it } from "vitest";
import type { AgentEvent } from "../../api/client";
import type { TeamState } from "../office/officeState";
import { workingTeam } from "./transcriptDisplay";

const team = (status: TeamState["status"], message: string, seq: number): TeamState => ({
  status,
  message,
  activeTasks: status === "running" ? 1 : 0,
  log: seq ? [{ seq } as AgentEvent] : [],
});

describe("workingTeam", () => {
  it("받은 이벤트에서 일하는 팀만 고르고, 여럿이면 가장 늦게 소식이 온 팀을 고른다", () => {
    expect(
      workingTeam({
        consultation: team("completed", "상담 조건 분석 완료", 3),
        design: team("running", "부품 후보 조회", 5),
        validation: team("running", "부품 검증 시작", 7),
        quotation: team("idle", "", 0),
      }),
    ).toEqual({ team: "validation", message: "부품 검증 시작" });
  });

  it("일하는 팀이 없으면 팀 이름을 지어내지 않는다", () => {
    expect(workingTeam({ consultation: team("needs_input", "고객 입력 대기", 2) })).toBeNull();
    expect(workingTeam(undefined)).toBeNull();
  });
});
