// 어드민 왼쪽 메뉴(시안 v17 구성). 화면이 아직 없는 메뉴는 pending 에 이유를 적는다.
export type PageKey =
  | "home"
  | "center"
  | "approve"
  | "agent"
  | "issues"
  | "customers"
  | "feedback"
  | "sales"
  | "quotes"
  | "stock"
  | "orders"
  | "documents"
  | "staff"
  | "runs"
  // 시안 메뉴에는 없지만 옛 화면 코드가 남아 있는 주소
  | "departments"
  | "office";

export interface MenuItem {
  key: PageKey;
  label: string;
  adminOnly?: boolean;
  /** 새 화면을 아직 만들지 않은 메뉴: 안내에 보여 줄 현재 서버 상태 */
  pending?: string;
}

export const MENU_GROUPS: { title: string; open?: boolean; items: MenuItem[] }[] = [
  {
    title: "센터장",
    items: [
      { key: "home", label: "기업 홈" },
      { key: "center", label: "센터장" },
      { key: "approve", label: "승인함" },
      { key: "agent", label: "AI 에이전트" },
    ],
  },
  { title: "상담·클레임", open: true, items: [{ key: "issues", label: "상담·클레임" }] },
  {
    title: "판매·고객관리",
    open: true,
    items: [
      { key: "sales", label: "판매 통계", adminOnly: true },
      { key: "quotes", label: "구매·견적" },
      { key: "customers", label: "고객 정보" },
      { key: "feedback", label: "고객 피드백", adminOnly: true },
    ],
  },
  {
    title: "재고",
    open: true,
    items: [
      { key: "stock", label: "재고 현황" },
      { key: "orders", label: "발주서" },
    ],
  },
  {
    title: "서류·경영",
    items: [
      { key: "documents", label: "서류·정책", adminOnly: true },
      { key: "staff", label: "AI·사람 직원", adminOnly: true },
      { key: "runs", label: "실행 기록" },
    ],
  },
];

const HIDDEN: MenuItem[] = [
  { key: "departments", label: "부서 구조" },
  { key: "office", label: "2D 오피스" },
];

const ALL = [...MENU_GROUPS.flatMap((g) => g.items), ...HIDDEN];
export const adminPagePaths = ["/admin", ...ALL.map(({ key }) => `/admin/${key}`)];

export const findMenu = (key: PageKey): MenuItem => ALL.find((m) => m.key === key) ?? ALL[0];

export function pageFromPath(pathname: string): PageKey {
  const key = pathname.replace(/^\/admin\/?/, "").split("/")[0];
  return ALL.find((m) => m.key === key)?.key ?? "home";
}
