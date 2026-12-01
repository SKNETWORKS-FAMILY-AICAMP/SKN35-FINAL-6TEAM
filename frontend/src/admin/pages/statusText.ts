import type { components } from "../../api/pcSchema";
import type { Tone } from "../components/AdminParts";

type Row = components["schemas"]["ConsultationRow"];

export const ACTIVITY: Record<Row["activity"], { text: string; tone: Tone }> = {
  confirmed: { text: "견적 확정", tone: "ok" },
  expired: { text: "끝남", tone: "idle" },
  failed: { text: "실패", tone: "fail" },
  running: { text: "처리 중", tone: "run" },
  waiting: { text: "고객 응답 대기", tone: "idle" },
  new: { text: "시작", tone: "idle" },
};

export const ISSUE_STATUS: Record<string, string> = {
  received: "접수",
  classified: "분류됨",
  working: "처리 중",
  done: "완료",
};

export const VERDICT: Record<string, string> = {
  PASS: "통과",
  CONDITIONAL: "조건부",
  UNKNOWN: "확인 불가",
  FAIL: "불가",
};
