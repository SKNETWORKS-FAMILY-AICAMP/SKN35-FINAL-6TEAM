import type { AdminDomainConfig, TeamInfo } from "./adminDomains";

/** 가구 상담은 글을 새로 만드는 AI 를 쓰지 않는다. 확인된 자료를 찾아 보이고 나머지는 규칙으로 계산한다 */
const INTERIOR_TEAMS: Record<string, TeamInfo> = {
  consultation: {
    label: "상담팀",
    actor: "tool",
    does: "고객 말에서 방과 가구 조건을 규칙으로 읽고, 확인된 상담 자료와 판매 정책을 찾아 출처와 함께 답합니다. 문장 검색 모델로 찾기만 하고 글을 새로 만들지 않습니다.",
  },
  design: {
    label: "설계팀",
    actor: "rule",
    does: "판매 상품에서 종류, 크기, 예산, 재고에 맞는 가구를 고릅니다. 자동 배치는 벽을 따라 자리를 찾는 규칙입니다.",
  },
  validation: {
    label: "검증팀",
    actor: "rule",
    does: "가구가 방을 벗어나는지, 서로 겹치는지, 문과 통로를 막는지 크기로 계산합니다.",
  },
  quotation: {
    label: "견적팀",
    actor: "rule",
    does: "고른 가구의 지금 가격을 더하고 예산과 비교합니다. 배송비와 설치비는 더하지 않습니다.",
  },
};

export const INTERIOR_DOMAIN: AdminDomainConfig = {
  id: "interior",
  label: "가구·인테리어",
  itemNoun: "상품",
  categories: [
    { code: "wardrobe", label: "옷장" },
    { code: "other_storage", label: "기타 수납" },
    { code: "shelving", label: "선반" },
    { code: "kitchen_bathroom", label: "주방·욕실" },
    { code: "accessory", label: "소품" },
    { code: "media_storage", label: "미디어 수납" },
    { code: "table", label: "테이블" },
    { code: "desk", label: "책상" },
    { code: "chair_stool_bench", label: "의자·스툴·벤치" },
    { code: "bed", label: "침대" },
    { code: "dressing_changing_table", label: "화장대·교환대" },
    { code: "sofa", label: "소파" },
    { code: "other_module", label: "기타 모듈" },
  ],
  searchHint: "상품명, 색상, SKU",
  connected: { catalogHealth: true, consultations: false, stock: true },
  teams: INTERIOR_TEAMS,
  surveyLabels: {
    bed: "침대",
    desk: "책상",
    chair: "의자",
    wardrobe: "옷장",
    sofa: "소파",
    table: "테이블",
    privacy: "시선 가리기",
    zone: "공간 나누기",
  },
  departments: ["운영", "배송·설치", "배치 상담", "교환·반품", "클레임 대응"],
  terms: {
    assemblyFee: "설치비",
    purpose: "찾는 가구",
    purposeFrom: "고객이 처음에 고른 종류",
    budgetFrom: "고객이 적은 가구 예산",
    answeredBy: "자료와 규칙으로 낸 답",
    noSurvey: "조건 전",
  },
};
