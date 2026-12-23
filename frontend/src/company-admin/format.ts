// 표시용 이름·숫자·시간 형식 (컴포넌트 파일과 분리해 React Fast Refresh 규칙을 지킨다)
import type { DeptCode, Priority, TicketStatus, TicketType } from "./types";
import { ROLE_LABELS } from "../features/interior-consult/types";

export const TYPE_LABEL: Record<TicketType, string> = {
  INQUIRY: "문의",
  ERROR: "고장·오류",
  ISSUE: "교환·반품",
  CLAIM: "클레임",
  SALES: "구매·견적",
};

export const STATUS_LABEL: Record<TicketStatus, string> = {
  NEW: "새로 들어옴",
  CLASSIFIED: "분류됨",
  IN_PROGRESS: "처리 중",
  DONE: "완료",
};

export const PRIORITY_LABEL: Record<Priority, string> = {
  LOW: "낮음",
  NORMAL: "보통",
  HIGH: "높음",
  URGENT: "긴급",
};

export const DEPT_SHORT: Record<DeptCode, string> = {
  CENTER: "센터장",
  CONSULT: "상담·클레임",
  SALES: "판매·고객관리",
  STOCK: "재고",
  DOCS: "서류·경영",
  INTAKE: "상담·클레임",
  HANDOFF: "상담·클레임",
  SUPPORT: "상담·클레임",
  TECH: "상담·클레임",
  AS: "상담·클레임",
  CLAIM: "상담·클레임",
};

const PC_CATEGORY_LABEL: Record<string, string> = {
  cpu: "CPU",
  motherboard: "메인보드",
  ram: "메모리",
  gpu: "그래픽카드",
  storage: "저장장치",
  psu: "파워",
  case: "케이스",
  cooler: "쿨러",
};

export const CATEGORY_LABEL: Record<string, string> = { ...ROLE_LABELS, ...PC_CATEGORY_LABEL };

// 취급 분야는 지금 보고 있는 판매점의 것만 고르게 한다(#187).
export const STOREFRONT_CATEGORY_LABEL: Record<"pc" | "interior", Record<string, string>> = {
  pc: PC_CATEGORY_LABEL,
  interior: ROLE_LABELS,
};

export const won = (value: number) => `${Math.round(value).toLocaleString("ko-KR")}원`;

export const shortWon = (value: number) => {
  if (value >= 100_000_000) return `${(value / 100_000_000).toFixed(1)}억`;
  if (value >= 10_000) return `${Math.round(value / 10_000).toLocaleString("ko-KR")}만`;
  return value.toLocaleString("ko-KR");
};

export const percent = (ratio: number) => `${(ratio * 100).toFixed(1)}%`;

export function when(iso: string | null | undefined) {
  if (!iso) return "-";
  const date = new Date(iso);
  const diff = (Date.now() - date.getTime()) / 1000;
  if (diff < 60) return "방금";
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  return date.toLocaleDateString("ko-KR", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function agentLabel(by: string | null | undefined) {
  if (!by) return "-";
  if (by.startsWith("openai:")) return `AI (${by.slice(7)})`;
  if (by === "local-rules") return "로컬 규칙";
  return by;
}
