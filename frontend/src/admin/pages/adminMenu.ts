import type { AdminDomainConfig } from "../domain/adminDomains";

export type AdminPage =
  | "today"
  | "handoffs"
  | "approvals"
  | "consultations"
  | "customers"
  | "feedback"
  | "quotes"
  | "stock"
  | "sales"
  | "catalog"
  | "policy"
  | "documents"
  | "staff"
  | "runs"
  | "quality";

export interface MenuItem {
  id: AdminPage;
  label: string;
}

export const MENU_GROUPS: readonly { label: string | null; items: readonly MenuItem[] }[] = [
  { label: null, items: [{ id: "today", label: "오늘" }] },
  {
    label: "처리할 일",
    items: [
      { id: "handoffs", label: "인계·이슈" },
      { id: "approvals", label: "승인함" },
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
      { id: "stock", label: "재고 관리" },
      { id: "sales", label: "판매 통계" },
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

/** 지금 서버와 실제로 이어진 화면. 나머지는 '연결 전' 화면을 보인다. */
export function isConnected(page: AdminPage, domain: AdminDomainConfig) {
  if (page === "today") return true;
  if (page === "stock") return domain.connected.stock;
  if (page === "catalog") return domain.connected.catalogHealth;
  if (page === "consultations" || page === "handoffs") return domain.connected.consultations;
  return false;
}

/** 연결 전 화면의 설명. 무엇을 보일 화면인지와 지금 비어 있는 이유만 적는다. */
export const PENDING: Record<Exclude<AdminPage, "today">, { purpose: string; now: string }> = {
  handoffs: {
    purpose: "AI 가 사람에게 넘긴 상담과 처리 중인 이슈를 모아 담당자를 정하고 상태를 바꿉니다.",
    now: "상담 기록 저장이 켜지면 서버 오류로 멈춘 상담부터 이곳에 쌓입니다.",
  },
  approvals: {
    purpose:
      "발주 확정, 견적 합계 불일치, 고객 차단처럼 사람이 정해야 하는 일을 한곳에서 승인하거나 반려합니다.",
    now: "승인 요청을 만들고 저장하는 업무 처리 기능이 아직 연결되지 않았습니다. 지금 AI 상담은 발주나 고객 차단을 실행하지 않습니다.",
  },
  consultations: {
    purpose: "고객과 나눈 대화, AI 가 정리한 요구사항, 견적 초안과 검증 결과를 상담 단위로 봅니다.",
    now: "상담 기록 저장이 아직 켜져 있지 않습니다. 지금 상담은 서버 메모리에만 있고 서버를 다시 켜면 사라집니다.",
  },
  customers: {
    purpose: "고객별 상담 이력과 요청, 견적 이력을 봅니다.",
    now: "지금 상담은 로그인 없는 손님 상담이라 고객 단위로 묶을 수 없습니다. 고객 계정이 생기면 연결됩니다.",
  },
  feedback: {
    purpose:
      "상담에서 나온 목적, 예산, 원한 분야, 멈춘 단계, 사람에게 넘긴 이유를 모아 상품 구성과 정책을 고칠 근거로 씁니다.",
    now: "상담 기록이 쌓이면 셀 수 있는 항목부터 보입니다. 고객이 직접 남기는 만족도는 아직 받지 않습니다.",
  },
  quotes: {
    purpose: "견적 초안과 확정 견적, 견적을 낸 때의 가격과 지금 가격의 차이를 봅니다.",
    now: "견적이 아직 저장되지 않습니다. 결제 기능이 없어 확정 견적까지만 다룹니다.",
  },
  stock: {
    purpose: "상품별 재고 수량을 보고 고칩니다.",
    now: "이 업종의 재고 기능이 아직 연결되지 않았습니다.",
  },
  sales: {
    purpose: "확정 견적 기준의 판매 수량과 금액, 상담에서 견적까지 이어진 비율을 봅니다.",
    now: "판매 통계 계산이 아직 연결되지 않았습니다. 결제 기능이 없어 매출이라고 부르지 않습니다.",
  },
  catalog: {
    purpose: "연결된 상품 수, 출처, 가격 기준, 누락된 칸을 분류별로 봅니다.",
    now: "이 업종의 상품 데이터 상태는 아직 연결되지 않았습니다.",
  },
  policy: {
    purpose:
      "배송비, 조립비, 할인율, 견적 유효기간, 반품 기간, 취급 분야를 정하고 바꾼 값이 실제 견적에 반영되는지 확인합니다.",
    now: "정책 저장과 견적 계산 연결이 아직 없습니다. 지금 견적은 상품 가격의 합계만 씁니다.",
  },
  documents: {
    purpose:
      "교환·반품 정책, 매뉴얼, 자주 묻는 질문 같은 기업 문서를 올리고 AI 가 근거로 찾을 수 있는지 확인합니다.",
    now: "문서 등록과 검색 색인 상태를 보여 주는 기능이 아직 연결되지 않았습니다.",
  },
  staff: {
    purpose: "AI 직원과 규칙 검사, 사람 직원이 각각 맡은 일, 처리 건수와 실패, 걸린 시간을 봅니다.",
    now: "상담 기록 저장이 켜지면 기록된 실행에서 건수와 시간을 셉니다.",
  },
  runs: {
    purpose:
      "상담 한 건이 어떤 단계를 거쳤는지, 어디서 AI 를 불렀고 어디서 규칙으로 검사했고 어디서 멈췄는지 시간 순서로 봅니다.",
    now: "상담 기록 저장이 켜지면 실행 단계가 이곳에 남습니다.",
  },
  quality: {
    purpose:
      "추천 요구 충족률, 예산 준수, 호환 규칙 위반, 응답 시간 같은 평가 결과를 운영 기록과 따로 봅니다.",
    now: "저장된 평가 결과가 아직 없습니다.",
  },
};
