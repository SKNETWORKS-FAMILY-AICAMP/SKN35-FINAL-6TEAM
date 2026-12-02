import type { AdminDomain } from "../../features/pc-consult/seller/adminSession";

/** 도메인마다 다른 것만 여기에 둔다. 공용 화면 코드에는 도메인 용어를 쓰지 않는다. */
export interface AdminDomainConfig {
  id: AdminDomain;
  /** 화면 위에 보이는 업종 이름 */
  label: string;
  /** 판매 단위를 부르는 말 */
  itemNoun: string;
  /** 카탈로그 분류 코드 → 화면 이름. 정해진 순서로 보인다 */
  categories: readonly { code: string; label: string }[];
  /** 상품 검색 칸 안내 */
  searchHint: string;
  /** 이 도메인 서버에 실제로 연결된 화면 */
  connected: {
    catalogHealth: boolean;
    consultations: boolean;
    stock: boolean;
  };
  /** 상담 엔진의 업무팀. 처리 방식은 지금 서버 코드 기준이다 */
  teams: Record<string, TeamInfo>;
  /** 상담 설문 값 → 화면 말 (상담 방식·목적) */
  surveyLabels: Record<string, string>;
}

export interface TeamInfo {
  label: string;
  actor: "ai" | "rule" | "tool" | "human";
  does: string;
}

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

export const ADMIN_DOMAINS: Record<AdminDomain, AdminDomainConfig> = {
  pc: {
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
  },
  interior: {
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
    teams: {},
    surveyLabels: {},
  },
};

export function categoryLabel(config: AdminDomainConfig, code: string) {
  return config.categories.find((item) => item.code === code)?.label ?? code;
}

export function categoryOrder(config: AdminDomainConfig, code: string) {
  const index = config.categories.findIndex((item) => item.code === code);
  return index === -1 ? config.categories.length : index;
}

export function teamInfo(config: AdminDomainConfig, team: string | null): TeamInfo | null {
  if (!team) return null;
  return config.teams[team] ?? { label: team, actor: "tool", does: "" };
}

export function surveyText(
  config: AdminDomainConfig,
  survey: { mode?: string | null; budget?: number | null; purposes?: string[] } | null,
) {
  if (!survey) return "설문 전";
  const parts = [
    survey.mode ? (config.surveyLabels[survey.mode] ?? survey.mode) : null,
    survey.budget ? `예산 ${survey.budget.toLocaleString("ko-KR")}원` : null,
    (survey.purposes ?? []).map((value) => config.surveyLabels[value] ?? value).join("·") || null,
  ];
  return parts.filter(Boolean).join(" · ");
}
