// 어드민 왼쪽 메뉴(시안 v17 구성). 화면이 아직 없는 메뉴는 pending 에 이유를 적는다.
export type PageKey =
  | "home"
  | "center"
  | "approve"
  | "worktime"
  | "agent"
  | "issues"
  | "customers"
  | "sales"
  | "quotes"
  | "marketing"
  | "stock"
  | "orders"
  | "documents"
  | "runs"
  // 시안 메뉴에는 없지만 옛 화면 코드가 남아 있는 주소
  | "departments"
  | "office";

export interface MenuItem {
  key: PageKey;
  label: string;
  /** 새 화면을 아직 만들지 않은 메뉴: 안내에 보여 줄 현재 서버 상태 */
  pending?: string;
}

export const MENU_GROUPS: { title: string; open?: boolean; items: MenuItem[] }[] = [
  // 제목이 없는 묶음은 왼쪽 메뉴 맨 위에 단독 메뉴로 나온다
  { title: "", items: [{ key: "home", label: "기업 홈" }] },
  {
    title: "업무 처리",
    open: true,
    items: [
      { key: "center", label: "센터장" },
      { key: "approve", label: "처리 이력" },
    ],
  },
  {
    // 고객에게 거는 조치(차단)는 고객 정보에, 클레임은 상담 이슈의 한 종류로 둔다.
    // 고객 피드백 메뉴는 없앴다(2026-12-24): 별점 자료가 없어 상담 이슈 목록을 다시
    // 보여 줄 뿐이었다. 숫자는 판매 통계로 옮겼고, 별점이 생기면 고객 정보에 넣는다
    title: "상담·고객관리",
    open: true,
    items: [
      { key: "issues", label: "상담 관리" },
      { key: "customers", label: "고객 관리" },
    ],
  },
  {
    // 판매 관리를 둘로 나눴다 (2026-12-28 사용자 지시).
    // 판매 통계 = 숫자를 정확히 보는 곳, 판매 분석 = 그 숫자로 품목에 손을 쓰는 곳.
    // '마케팅'은 광고를 떠올리게 하는데 하는 일은 품목 관리라 이름을 바꿨다(12-28).
    // 구매 이력은 독립 메뉴에서 빼 판매 통계 안의 탭으로 옮겼다.
    title: "판매 관리",
    open: true,
    items: [
      { key: "sales", label: "판매 통계" },
      { key: "marketing", label: "판매 분석" },
    ],
  },
  {
    title: "재고 관리",
    open: true,
    items: [
      { key: "stock", label: "재고 현황" },
      { key: "orders", label: "발주서" },
    ],
  },
  {
    title: "운영 관리",
    items: [
      { key: "documents", label: "상품·정책" },
      { key: "runs", label: "실행 기록" },
      { key: "worktime", label: "업무 설정" },
    ],
  },
];

const HIDDEN: MenuItem[] = [
  // 시연용 욕설 상담 넣기와 5역할 점검용. 업무는 센터장과 처리 이력에서 한다
  { key: "agent", label: "AI 에이전트" },
  { key: "departments", label: "부서 구조" },
  { key: "office", label: "2D 오피스" },
];

const ALL = [...MENU_GROUPS.flatMap((g) => g.items), ...HIDDEN];
// 없앤 화면의 예전 주소도 받는다. 사용자 관리(2026-12-23)는 업무 설정으로,
// 고객 피드백(2026-12-24)은 판매 통계로 보낸다
export const adminPagePaths = [
  "/admin",
  "/admin/staff",
  "/admin/feedback",
  ...ALL.map(({ key }) => `/admin/${key}`),
];

export const findMenu = (key: PageKey): MenuItem => ALL.find((m) => m.key === key) ?? ALL[0];

export function pageFromPath(pathname: string): PageKey {
  const key = pathname.replace(/^\/admin\/?/, "").split("/")[0];
  if (key === "staff") return "worktime";
  if (key === "feedback") return "sales";
  // 구매·견적은 판매 통계 안의 탭이 됐다 (2026-12-28). 옛 주소는 그리로 보낸다.
  if (key === "quotes") return "sales";
  return ALL.find((m) => m.key === key)?.key ?? "home";
}
