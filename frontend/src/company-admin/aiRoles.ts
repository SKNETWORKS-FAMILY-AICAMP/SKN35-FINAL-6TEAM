// AI·사람 직원 화면의 'AI 담당' 설명. 로컬 어드민 코드를 읽고 정리한 고정 설명이며 서버에서 받아 오는 값이 아니다.
import type { PageKey } from "./menu";

export type Way = "AI" | "LOCAL" | "RULE" | "NONE";

export interface AiRole {
  id: string;
  name: string;
  job: string;
  way: Way;
  code: boolean;
  input: string;
  output: string;
  human: string;
  fail: string;
  memo?: string;
  link?: [string, PageKey];
}

export const WAY_LABEL: Record<Way, [string, "blue" | "gray"]> = {
  AI: ["AI 호출", "blue"],
  LOCAL: ["로컬 판별 (외부 AI 없음)", "gray"],
  RULE: ["규칙 코드", "gray"],
  NONE: ["미정", "gray"],
};

export const AI_ROLES: AiRole[] = [
  {
    id: "center",
    name: "센터장",
    job: "역할별 현황·예외·검토 결과 모으기",
    way: "RULE",
    code: true,
    input: "역할별 처리 기록",
    output: "현황·검토 결과",
    human: "판매자가 최종 결정",
    fail: "예외를 판매자에게 전달",
    memo: "브리핑·규칙 검토는 구현됨. 정기 계획과 모든 업무 자동화는 후속 작업입니다.",
    link: ["센터장 보기", "center"],
  },
  {
    id: "consult",
    name: "상담·클레임",
    job: "상담 요약·비속어 검사·이슈 분류",
    way: "LOCAL",
    code: true,
    input: "도메인별 상담·메시지·이슈",
    output: "요약·검사 기록·담당 역할",
    human: "차단·반품·환불 등은 판매자 확인",
    fail: "검토 필요로 기록",
    memo: "현재 AI는 기본 꺼짐. 단계별 제재·반품 자동화는 후속 작업입니다.",
    link: ["상담·클레임 보기", "issues"],
  },
  {
    id: "sales",
    name: "판매·고객관리",
    job: "판매 집계·고객 정보·견적 합계 대조",
    way: "RULE",
    code: true,
    input: "구매·견적·고객 자료",
    output: "조회 결과·합계 대조",
    human: "판매자가 처리·후속 연락 결정",
    fail: "합계 오류를 센터장·판매자에게 전달",
    memo: "구매 요청을 실제 결제로 간주하지 않습니다. 신상품 제안은 후속 작업입니다.",
    link: ["판매 통계 보기", "sales"],
  },
  {
    id: "stock",
    name: "재고",
    job: "재고 장부·부족 검사·발주 수량 계산",
    way: "RULE",
    code: true,
    input: "확인된 품목과 재고",
    output: "재고 기록·발주 제안",
    human: "발주 확정은 판매자 승인",
    fail: "자료 부족 시 판매자 확인",
    memo: "가구 카탈로그 재고는 가구 DB 원본을 조회합니다.",
    link: ["재고 보기", "stock"],
  },
  {
    id: "docs",
    name: "서류·경영",
    job: "정책 조회·서류 제작 도구 실행",
    way: "RULE",
    code: true,
    input: "정책 문서·발주 수량",
    output: "조회 근거·발주서 초안",
    human: "판매자가 검토·확정",
    fail: "실패를 실행 기록에 남김",
    memo: "서류 업로드·법적 점검 전체 자동화는 후속 작업입니다.",
    link: ["서류·정책 보기", "documents"],
  },
];
