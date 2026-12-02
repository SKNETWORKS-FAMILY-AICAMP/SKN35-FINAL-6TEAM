import type { AdminDomainConfig } from "./adminDomains";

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
  teams: {},
  surveyLabels: {},
};
