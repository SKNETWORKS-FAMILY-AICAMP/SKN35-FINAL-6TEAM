import { expect, test, type Page } from "@playwright/test";

const api = "**/api/pc-admin";
const company = { company_id: 1, company_name: "테스트 기업" };
const SESSION_ID = "0a1b2c3d-0000-4000-8000-00000000abcd";
const NOW = "2026-12-01T06:00:00Z";
const RUN_A = "11111111-1111-4111-8111-111111111111";
const RUN_B = "22222222-2222-4222-8222-222222222222";

function summary(includeTest: boolean) {
  return {
    recorder: { enabled: true, traffic: "test", written: 10, dropped: 0, dead_letters: 0 },
    since: NOW,
    include_test: includeTest,
    sessions_total: includeTest ? 3 : 0,
    sessions_today: includeTest ? 3 : 0,
    runs_today: includeTest ? { needs_input: 5, failed: 1 } : {},
    failed_runs_today: includeTest ? 1 : 0,
    system_failures_today: includeTest ? 1 : 0,
    quotes_today: { drafted: includeTest ? 1 : 0, confirmed: 0 },
    open_issues_total: includeTest ? 1 : 0,
    open_issues: includeTest
      ? [
          {
            issue_id: 7,
            session_id: SESSION_ID,
            kind: "system_failure",
            status: "received",
            reason: "상담 서버가 응답하지 않았습니다.",
            created_at: NOW,
          },
        ]
      : [],
    failed_runs: includeTest
      ? [
          {
            session_id: SESSION_ID,
            run_id: RUN_B,
            at: NOW,
            message: "상담 서버가 응답하지 않았습니다.",
            system: true,
          },
        ]
      : [],
  };
}

const row = {
  session_id: SESSION_ID,
  created_at: NOW,
  last_activity_at: NOW,
  status: "active",
  activity: "failed",
  traffic: "test",
  survey: { mode: "new", budget: 1_800_000, purposes: ["gaming"] },
  messages: 2,
  last_run_status: "failed",
  open_issues: 1,
  last_quote: { quote_id: "q1", version: 1, status: "DRAFT", total_amount: 1_200_000, items: 1 },
  missing_events: 0,
};

const detail = {
  ...row,
  survey_detail: {
    mode: "new",
    budget: 1_800_000,
    purposes: ["gaming"],
    problemNote: "[전화번호] 로 연락",
  },
  messages_list: [
    {
      message_id: 1,
      author: "customer",
      channel: "text",
      content: "게임용으로 맞춰 주세요",
      created_at: NOW,
    },
    {
      message_id: 2,
      author: "ai",
      channel: "text",
      content: "예산 안에서 고르겠습니다",
      created_at: NOW,
    },
  ],
  runs: [
    { run_id: RUN_A, status: "needs_input", started_at: NOW, finished_at: "2026-12-01T06:00:30Z" },
    {
      run_id: RUN_B,
      status: "failed",
      started_at: "2026-12-01T06:01:00Z",
      finished_at: "2026-12-01T06:01:02Z",
    },
  ],
  events: [
    {
      seq: 1,
      run_id: RUN_A,
      team: null,
      type: "run.started",
      status: "running",
      occurred_at: NOW,
      message: "상담 조건 분석",
      error: null,
      artifact_kind: null,
    },
    {
      seq: 2,
      run_id: RUN_A,
      team: "consultation",
      type: "task.started",
      status: "running",
      occurred_at: NOW,
      message: "상담 조건 분석",
      error: null,
      artifact_kind: null,
    },
    {
      seq: 3,
      run_id: RUN_B,
      team: null,
      type: "run.started",
      status: "running",
      occurred_at: NOW,
      message: "현재 가격으로 견적 계산",
      error: null,
      artifact_kind: null,
    },
    {
      seq: 4,
      run_id: RUN_B,
      team: "quotation",
      type: "task.started",
      status: "running",
      occurred_at: NOW,
      message: "견적",
      error: null,
      artifact_kind: null,
    },
    {
      seq: 5,
      run_id: RUN_B,
      team: null,
      type: "run.failed",
      status: "failed",
      occurred_at: NOW,
      message: "상담 서버가 응답하지 않았습니다.",
      error: { retryable: true },
      artifact_kind: null,
    },
  ],
  quotes: [
    {
      quote_id: "q1",
      version: 1,
      status: "DRAFT",
      currency: "KRW",
      total_amount: 1_200_000,
      created_at: NOW,
      items: [
        {
          part_id: 7,
          category: "gpu",
          part_name_snapshot: "시험 그래픽카드",
          unit_price: 1_200_000,
          quantity: 1,
          current_price: 1_150_000,
          current_stock: 3,
        },
      ],
      validation: { status: "PASS" },
      fees_applied: false,
      run_id: RUN_B,
      recorded_at: NOW,
    },
  ],
  validations: [
    {
      run_id: RUN_B,
      check_type: "GPU_LENGTH",
      verdict: "UNKNOWN",
      severity: "warn",
      reason: "케이스 길이 근거가 없습니다",
      quote_id: "q1",
      created_at: NOW,
    },
  ],
  issues: summary(true).open_issues,
  recorder_gap: false,
};

async function signIn(page: Page, onSummary: (includeTest: boolean) => void) {
  await page.route(`${api}/**`, (route) => route.fulfill({ status: 404 }));
  await page.route(`${api}/session`, (route) => route.fulfill({ json: company }));
  await page.route(`${api}/catalog/health`, (route) => route.fulfill({ status: 404 }));
  await page.route(`${api}/consultations/summary?**`, (route) => {
    const includeTest = new URL(route.request().url()).searchParams.get("include_test") === "true";
    onSummary(includeTest);
    return route.fulfill({ json: summary(includeTest) });
  });
  await page.route(`${api}/consultations?**`, (route) =>
    route.fulfill({ json: { items: [row], next_before: null } }),
  );
  await page.route(`${api}/consultations/${SESSION_ID}`, (route) =>
    route.fulfill({ json: detail }),
  );
  await page.addInitScript(() => window.localStorage.removeItem("bw-admin-include-test"));
  await page.goto("/#admin-pc");
  await expect(page.getByRole("heading", { name: "관리자 화면" })).toBeVisible();
}

test("오늘 화면은 시험 기록을 기본으로 빼고, 켜면 다시 읽어 처리할 일을 보인다", async ({
  page,
}) => {
  const calls: boolean[] = [];
  await signIn(page, (includeTest) => calls.push(includeTest));
  await expect(page.getByText("지금 사람이 이어받을 상담이 없습니다.")).toBeVisible();
  expect(calls.every((value) => value === false)).toBe(true);

  await page.getByRole("button", { name: "시험 기록 보기" }).click();
  await expect(page.getByRole("button", { name: "시험 기록 보기" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const queue = page.getByRole("list", { name: "처리할 일" });
  await expect(queue.getByRole("button")).toHaveCount(2);
  await expect(queue).toContainText("서버 오류로 멈춤");
  expect(calls.at(-1)).toBe(true);
  const flow = page.getByRole("list", { name: "오늘 상담이 지나간 단계" });
  await expect(flow.locator("li", { hasText: "검증팀" })).toContainText("규칙");
  await expect(flow.locator("li", { hasText: "상담팀" })).toContainText("AI 호출");
  await expect(flow.locator("li", { hasText: "고객 확정" })).toContainText("결제 아님");
  await expect(page.getByRole("list", { name: "흐름에서 빠진 일" })).toContainText(
    "처리 중인 이슈 1건",
  );
  await page.getByText("업무팀이 하는 일").click();
  const teams = page.getByRole("list", { name: "업무팀과 처리 방식" });
  await expect(teams.locator("li", { hasText: "검증팀" })).toContainText("AI 를 부르지 않습니다");

  await queue.getByRole("button").first().click();
  await expect(page).toHaveURL(new RegExp(`#admin-pc/consultations/${SESSION_ID}$`));
});

test("상담 상세는 고객 원문과 AI 답을 나누고 실패 사유와 가격 변동을 보인다", async ({ page }) => {
  await signIn(page, () => {});
  await page.getByRole("button", { name: "상담 기록", exact: true }).click();
  await page.getByRole("list", { name: "상담 목록" }).getByRole("button").first().click();
  await expect(page.getByText("고객 원문", { exact: true })).toBeVisible();
  await expect(page.getByText("AI 상담원이 만든 답", { exact: true })).toBeVisible();
  await expect(page.getByText("게임용으로 맞춰 주세요")).toBeVisible();
  await page.locator(".adm-run-fail summary").click();
  await expect(page.getByText("실패 사유: 상담 서버가 응답하지 않았습니다.")).toBeVisible();
  const quote = page.getByRole("table", { name: "견적 항목" });
  await expect(quote).toContainText("그래픽카드");
  await expect(quote).toContainText("1,150,000원");
  await expect(
    page.getByText("배송비·조립비·할인은 적용되지 않은 금액입니다.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByText("[전화번호] 로 연락")).toBeVisible();

  await page.reload();
  await expect(page.getByText("고객 원문", { exact: true })).toBeVisible();
});

test("서버가 없는 화면은 숫자 없이 연결 전으로 보이고, 세션이 끊기면 로그인으로 돌아간다", async ({
  page,
}) => {
  await signIn(page, () => {});
  await page.getByRole("button", { name: /^승인함/ }).click();
  await expect(page.getByRole("heading", { name: "승인함" })).toBeVisible();
  await expect(page.locator(".adm-main")).toContainText("서버 기능이 아직 연결되지 않았습니다");
  await expect(
    page.getByRole("navigation", { name: "관리자 메뉴" }).getByRole("button", { name: /^승인함/ }),
  ).toContainText("연결 전");
  await expect(page.locator(".adm-main")).not.toContainText(/\d+건/);

  await page.route(`${api}/consultations?**`, (route) => route.fulfill({ status: 401 }));
  await page.getByRole("button", { name: "상담 기록", exact: true }).click();
  await expect(page.getByText("로그인이 만료되었습니다. 다시 로그인해 주세요.")).toBeVisible();
});

test("인계 이슈를 내게 배정하고 완료는 한 번 더 묻고, 다른 관리자가 먼저 바꿨으면 알린다", async ({
  page,
}) => {
  let issue = {
    issue_id: 7,
    session_id: SESSION_ID,
    kind: "system_failure",
    status: "received",
    reason: "상담 서버가 응답하지 않았습니다.",
    assignee_id: null as number | null,
    assignee_label: null as string | null,
    created_at: NOW,
    traffic: "live",
  };
  const bodies: Record<string, unknown>[] = [];
  let listReads = 0;
  await signIn(page, () => {});
  await page.route(`${api}/issues?**`, (route) => {
    listReads += 1;
    return route.fulfill({ json: [issue] });
  });
  await page.route(`${api}/issues/7`, (route) => {
    const body = route.request().postDataJSON();
    expect(route.request().headers()["x-pc-admin-request"]).toBe("1");
    bodies.push(body);
    if (bodies.length === 3) return route.fulfill({ status: 409 });
    issue = {
      ...issue,
      status: body.status ?? issue.status,
      assignee_id:
        body.assign === "self" ? 1 : body.assign === "release" ? null : issue.assignee_id,
      assignee_label: body.assign === "self" ? "test-admin" : issue.assignee_label,
    };
    return route.fulfill({ json: issue });
  });
  await page.getByRole("button", { name: "인계·이슈", exact: true }).click();
  await page.getByRole("button", { name: "내게 배정" }).click();
  await expect(page.getByText("이슈 #7: 내게 배정했습니다.")).toBeVisible();
  expect(bodies[0]).toEqual({
    expected_status: "received",
    expected_assignee_id: null,
    assign: "self",
  });
  await page.getByRole("button", { name: "분류됨(으)로" }).click();
  await expect(page.getByText("이슈 #7: 분류됨(으)로 옮겼습니다.")).toBeVisible();
  await page.getByRole("button", { name: "완료", exact: true }).click();
  const confirm = page.getByRole("alertdialog", { name: "완료 처리" });
  await expect(confirm).toBeVisible();
  await expect(confirm).toBeFocused();
  expect(bodies).toHaveLength(2);
  await page.keyboard.press("Escape");
  await expect(confirm).toHaveCount(0);
  expect(bodies).toHaveLength(2);
  await page.getByRole("button", { name: "완료", exact: true }).click();
  const readsBeforeConflict = listReads;
  await page.getByRole("button", { name: "완료로 바꾸기" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "다른 관리자가 먼저 바꿨습니다. 최신 내용을 다시 읽었습니다.",
  );
  expect(bodies[2]).toEqual({
    expected_status: "classified",
    expected_assignee_id: 1,
    status: "done",
  });
  await expect.poll(() => listReads).toBeGreaterThan(readsBeforeConflict);
});

test("화면 견본: 반려는 사유가 있어야 하고 정책 저장은 범위와 바뀐 값을 확인한다", async ({
  page,
}) => {
  await page.goto("/?admin-preview#admin-pc/approvals");
  await expect(page.getByText("화면 견본", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "그래픽카드 5개 발주" })).toBeVisible();
  await page.getByRole("button", { name: "반려", exact: true }).click();
  await expect(page.getByText("이 결정에는 사유가 필요합니다.")).toBeVisible();
  await page.getByLabel(/결정 메모/).fill("단종 예정이라 보류");
  await page.getByRole("button", { name: "반려", exact: true }).click();
  await page.getByRole("button", { name: "반려 확정" }).click();
  await expect(page.getByText("을(를) 반려 했습니다.", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: /처리한 일/ }).click();
  await expect(page.getByRole("list", { name: "승인 요청 목록" })).toContainText(
    "그래픽카드 5개 발주",
  );

  await page.getByRole("button", { name: /^판매 정책/ }).click();
  await expect(page.getByText("저장만 되고 견적 계산에는 아직 쓰이지 않습니다")).toBeVisible();
  await page.getByLabel("할인율 (%)").fill("70");
  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.getByText("0~50% 사이로 입력해 주세요.")).toBeVisible();
  await page.getByLabel("할인율 (%)").fill("5");
  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.getByRole("alertdialog", { name: "이 내용으로 저장할까요?" })).toContainText(
    "3% → 5%",
  );
  await page.getByRole("button", { name: "저장 확정" }).click();
  await expect(page.getByText("v4", { exact: false }).first()).toBeVisible();
});

test("화면 견본: 홈의 처리할 일에 승인 대기가 함께 모이고 누르면 승인함으로 간다", async ({
  page,
}) => {
  await page.goto("/?admin-preview#admin-pc");
  const approvals = page.getByRole("list", { name: "승인 대기" });
  await expect(approvals.getByRole("button")).toHaveCount(3);
  await expect(approvals).toContainText("그래픽카드 5개 발주");
  await expect(page.locator(".adm-checks")).toContainText("대기 3건");
  await approvals.getByRole("button").first().click();
  await expect(page).toHaveURL(/#admin-pc\/approvals$/);
  await expect(page.getByRole("heading", { name: "승인함" })).toBeVisible();
});

test("시작 화면: 인테리어를 고르면 PC 가상 기업 시연 단추가 없고, 로그인 중에는 기다리라고 알린다", async ({
  page,
}) => {
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/interior-admin/session", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ status: 401 });
    await held;
    return route.fulfill({ status: 401 });
  });
  await page.route("**/api/pc-admin/session", (route) => route.fulfill({ status: 401 }));
  await page.goto("/");
  const chooser = page.getByRole("combobox", { name: "기업 선택" });
  await expect(page.getByRole("button", { name: /관리자로 시연/ })).toBeVisible();
  await chooser.selectOption("interior");
  await expect(page.getByRole("button", { name: /관리자로 시연/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /상담원으로 시연/ })).toHaveCount(0);
  await expect(
    page.getByText("인테리어 기업은 가상 데이터 시연 화면이 없습니다", { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: /예시 데이터로 관리자 화면 보기/ })).toHaveAttribute(
    "href",
    "?admin-preview#admin-interior",
  );
  await page.getByLabel("아이디", { exact: true }).fill("someone");
  await page.getByLabel("비밀번호", { exact: true }).fill("not-a-real-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByText("계정을 확인하고 있습니다", { exact: false })).toBeVisible();
  release();
  await expect(page.getByRole("alert")).toContainText("아이디 또는 비밀번호");
  await expect(page.getByText("계정을 확인하고 있습니다", { exact: false })).toHaveCount(0);
});
