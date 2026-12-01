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
}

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
  },
  interior: {
    id: "interior",
    label: "가구·인테리어",
    itemNoun: "상품",
    categories: [],
    searchHint: "상품명, 색상, SKU",
    connected: { catalogHealth: false, consultations: false, stock: true },
  },
};

export function categoryLabel(config: AdminDomainConfig, code: string) {
  return config.categories.find((item) => item.code === code)?.label ?? code;
}

export function categoryOrder(config: AdminDomainConfig, code: string) {
  const index = config.categories.findIndex((item) => item.code === code);
  return index === -1 ? config.categories.length : index;
}
