import type { AdminDomainConfig, TeamInfo } from "./adminDomains";

const PC_TEAMS: Record<string, TeamInfo> = {
  consultation: {
    label: "상담팀",
    actor: "ai",
    does: "고객 질문에 답하고 조건을 정리합니다. gpt-5-mini 호출, 후보에 대한 질문은 규칙으로 답합니다.",
  },
  design: {
    label: "설계팀",
    actor: "ai",
    does: "분류별 후보를 고르고 평가합니다. gpt-5-mini 평가와 예산 배분 규칙을 함께 씁니다.",
  },
  validation: {
    label: "검증팀",
    actor: "rule",
    does: "호환성, 전력, 크기를 규칙과 제조사 근거로 검사합니다. AI 를 부르지 않습니다.",
  },
  quotation: {
    label: "견적팀",
    actor: "rule",
    does: "지금 가격으로 합계를 계산하고 승인 전에 다시 검증합니다. AI 를 부르지 않습니다.",
  },
};

export const PC_DOMAIN: AdminDomainConfig = {
  id: "pc",
  label: "PC 하드웨어",
  itemNoun: "부품",
  categories: [
    { code: "cpu", label: "CPU" },
    { code: "motherboard", label: "메인보드" },
    { code: "ram", label: "메모리" },
    { code: "gpu", label: "그래픽카드" },
    { code: "storage", label: "저장장치" },
    { code: "psu", label: "파워" },
    { code: "case", label: "케이스" },
    { code: "cooler", label: "쿨러" },
  ],
  searchHint: "부품명 또는 브랜드",
  connected: { catalogHealth: true, consultations: true, stock: true },
  teams: PC_TEAMS,
  surveyLabels: {
    new: "신규 조립",
    replacement: "부품 교체",
    gaming: "게임",
    image: "이미지 작업",
    video: "영상 편집",
    other: "기타 용도",
  },
};
