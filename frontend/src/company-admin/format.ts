// 표시용 이름·숫자·시간 형식 (컴포넌트 파일과 분리해 React Fast Refresh 규칙을 지킨다)
import type { DeptCode, Priority, TicketStatus, TicketType } from "./types";
import { ROLE_LABELS } from "../features/interior-consult/types";
import { kst, nowMs } from "./clock";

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
  CONSULT: "고객 관리",
  SALES: "판매 관리",
  STOCK: "재고 관리",
  DOCS: "운영 관리",
  INTAKE: "고객 관리",
  HANDOFF: "고객 관리",
  SUPPORT: "고객 관리",
  TECH: "고객 관리",
  AS: "고객 관리",
  CLAIM: "고객 관리",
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

/** 지난 날짜는 한국 시간으로 적는다. PC 시간대를 바꿔도 같은 값이 나온다 (이슈 #199) */
const whenPast = kst({ month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

export function when(iso: string | null | undefined) {
  if (!iso) return "-";
  const date = new Date(iso);
  // "지금"은 서버 시계 기준이라 PC 시계를 바꿔도 흔들리지 않는다 (이슈 #199)
  const diff = (nowMs() - date.getTime()) / 1000;
  if (diff < 60) return "방금";
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  return whenPast.format(date);
}

/** 저장된 기록에는 부서의 옛 이름이 들어 있다. 저장값은 그대로 두고 보여 줄 때만 지금 이름으로 바꾼다 */
export const deptText = (text: string) =>
  text
    .replace(/상담·클레임 (?=요약|분류)/g, "상담 ")
    .replaceAll("상담·클레임", "고객 관리")
    .replaceAll("판매·고객관리", "판매 관리")
    .replaceAll("서류·경영", "운영 관리")
    .replace(/^재고(?=: |$)/gm, "재고 관리");

export function agentLabel(by: string | null | undefined) {
  if (!by) return "-";
  if (by.startsWith("openai:")) return `AI (${by.slice(7)})`;
  if (by === "local-rules") return "로컬 규칙";
  return deptText(by);
}
