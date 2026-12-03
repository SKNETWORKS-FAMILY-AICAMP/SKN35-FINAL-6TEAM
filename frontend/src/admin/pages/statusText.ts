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

export const ISSUE_KIND: Record<string, string> = {
  system_failure: "서버 오류로 멈춤",
  human_requested: "상담원 연결 요청",
  quote_question: "견적 문의",
};

export const APPROVAL_KIND: Record<string, string> = {
  purchase_order: "발주",
  quote_mismatch: "견적 보류",
  customer_block: "고객 차단",
  policy_exception: "정책 예외",
  unverifiable_combo: "확인 불가 조합",
};

export const APPROVAL_STATUS: Record<string, { text: string; tone: Tone }> = {
  pending: { text: "결정 대기", tone: "attn" },
  approved: { text: "승인함", tone: "ok" },
  rejected: { text: "반려함", tone: "idle" },
  reprocess_requested: { text: "다시 처리 요청", tone: "run" },
};

export const DECISION_LABEL: Record<string, string> = {
  approve: "승인",
  reject: "반려",
  reprocess: "다시 처리",
};

export const DECISION_DONE: Record<string, string> = {
  approve: "승인했습니다.",
  reject: "반려했습니다.",
  reprocess: "다시 처리하도록 했습니다.",
};

export const PO_STATUS: Record<string, { text: string; tone: Tone }> = {
  draft: { text: "승인 대기", tone: "attn" },
  approved: { text: "확정", tone: "ok" },
  rejected: { text: "반려", tone: "idle" },
};

export const DOC_KIND: Record<string, string> = {
  policy: "정책",
  manual: "매뉴얼",
  faq: "자주 묻는 질문",
  maker: "제조사 근거",
};

export const INDEX_STATUS: Record<string, { text: string; tone: Tone }> = {
  pending: { text: "색인 대기", tone: "idle" },
  indexing: { text: "색인 중", tone: "run" },
  indexed: { text: "검색 가능", tone: "ok" },
  failed: { text: "색인 실패", tone: "fail" },
};

export const CUSTOMER_STATUS: Record<string, { text: string; tone: Tone }> = {
  normal: { text: "정상", tone: "ok" },
  review: { text: "검토 대기", tone: "attn" },
  blocked: { text: "차단", tone: "fail" },
};
