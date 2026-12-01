import type { AdminDomainConfig } from "../domain/adminDomains";

export type AdminPage =
  | "today"
  | "approvals"
  | "handoffs"
  | "consultations"
  | "customers"
  | "feedback"
  | "quotes"
  | "sales"
  | "stock"
  | "orders"
  | "catalog"
  | "policy"
  | "documents"
  | "staff"
  | "runs"
  | "quality"
  | "voice";

export interface MenuItem {
  id: AdminPage;
  label: string;
}

export const MENU_GROUPS: readonly { label: string | null; items: readonly MenuItem[] }[] = [
  { label: null, items: [{ id: "today", label: "오늘" }] },
  {
    label: "처리할 일",
    items: [
      { id: "approvals", label: "승인함" },
      { id: "handoffs", label: "인계·이슈" },
    ],
  },
  {
    label: "상담",
    items: [
      { id: "consultations", label: "상담 기록" },
      { id: "customers", label: "고객" },
      { id: "feedback", label: "고객 반응" },
    ],
  },
  {
    label: "판매·재고",
    items: [
      { id: "quotes", label: "견적" },
      { id: "sales", label: "판매 통계" },
      { id: "stock", label: "재고 관리" },
      { id: "orders", label: "발주서" },
    ],
  },
  {
    label: "기업 설정",
    items: [
      { id: "catalog", label: "상품 데이터" },
      { id: "policy", label: "판매 정책" },
      { id: "documents", label: "기업 문서" },
    ],
  },
  {
    label: "AI 운영",
    items: [
      { id: "staff", label: "AI·사람 직원" },
      { id: "runs", label: "실행 기록" },
      { id: "quality", label: "성능·품질" },
      { id: "voice", label: "음성 상담" },
    ],
  },
];

export const PAGE_IDS = MENU_GROUPS.flatMap((group) => group.items.map((item) => item.id));

/** `#admin-pc/catalog` 처럼 해시 뒤쪽이 화면이다. 모르는 값이면 오늘 화면. */
export function pageFromHash(hash: string): AdminPage {
  const page = hash.split("/")[1] as AdminPage | undefined;
  return page && PAGE_IDS.includes(page) ? page : "today";
}

/** `#admin-pc/consultations/<상담 ID>` 의 상담 ID. 형식이 아니면 null. */
export function detailFromHash(hash: string): string | null {
  const id = hash.split("/")[2] ?? "";
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id) ? id : null;
}

export function pageLabel(page: AdminPage) {
  return MENU_GROUPS.flatMap((group) => group.items).find((item) => item.id === page)?.label ?? "";
}

/** 상담 기록에서 바로 읽는 화면. 상담이 연결된 업종에서만 서버에 있다. */
const FROM_RECORDS: AdminPage[] = [
  "handoffs",
  "consultations",
  "feedback",
  "quotes",
  "staff",
  "runs",
];

/**
 * 실제 서버에 이미 있는 화면. 메뉴의 '연결 전' 표시에만 쓴다.
 * 화면은 모두 만들어 두고, 서버가 없으면 그 화면 안에서 연결 전 상태를 보인다.
 */
export function isConnected(page: AdminPage, domain: AdminDomainConfig) {
  if (page === "today") return true;
  if (page === "stock") return domain.connected.stock;
  if (page === "catalog") return domain.connected.catalogHealth;
  if (FROM_RECORDS.includes(page)) return domain.connected.consultations;
  return false;
}
