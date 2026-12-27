import { expect, test, type BrowserContext, type Page } from "@playwright/test";

// QA 이슈 정리: 로그인 화면 문구·비밀번호 단추, 탭 간 로그아웃, 시작 화면 대화 기록, 팝업 입력줄, 단계 표시줄

const loginId = "test-customer";
const customer = { login_id: loginId, company_id: 11, company_name: "테스트 PC 판매점" };
const SLASH = 'path[d="m3 3 14 14"]';
/** 주소에 판매점과 해시가 있으면 앱이 쿠키 세션을 읽어 로그인 상태를 복원한다 */
const SIGNED_IN_URL = "/?storefront=pc#workspace";

async function signedOutLogin(page: Page) {
  await page.route("**/api/customers/*/session", (route) =>
    route.fulfill({ status: 401, json: {} }),
  );
}

test("비밀번호 보기 단추는 숨김 상태에 사선이 있는 눈, 표시 상태에 사선이 없는 눈을 보인다", async ({
  page,
}) => {
  await signedOutLogin(page);
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  const input = page.getByLabel("비밀번호", { exact: true });
  await expect(input).toHaveAttribute("type", "password");
  const show = page.getByRole("button", { name: "비밀번호 보기" });
  await expect(show.locator(SLASH)).toHaveCount(1);

  await show.click();
  await expect(input).toHaveAttribute("type", "text");
  const hide = page.getByRole("button", { name: "비밀번호 숨기기" });
  await expect(hide.locator(SLASH)).toHaveCount(0);

  await hide.click();
  await expect(input).toHaveAttribute("type", "password");
  await expect(page.getByRole("button", { name: "비밀번호 보기" }).locator(SLASH)).toHaveCount(1);
});

test("게스트 상담 문구는 PC와 가구 로그인 화면에서 같은 모양이다", async ({ page }) => {
  await signedOutLogin(page);
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await expect(page.getByText("게스트 상담", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "로그인 없이 PC 상담 시작" })).toBeVisible();

  await page.getByLabel("판매점 선택").selectOption("interior");
  await expect(page.getByText("게스트 상담", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "로그인 없이 가구 상담 시작" })).toBeVisible();
});

async function mockSignedInPc(context: BrowserContext, state: { signedIn: boolean }) {
  await context.route("**/api/customers/pc/session", async (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({
        status: state.signedIn ? 200 : 401,
        json: state.signedIn ? customer : {},
      });
    state.signedIn = false;
    return route.fulfill({ status: 204 });
  });
  await context.route("**/api/pc-consult/sessions", (route) =>
    route.fulfill({ status: 201, json: { session_id: "qa-session" } }),
  );
  await context.route("**/api/pc-consult/sessions/*/messages", (route) =>
    route.fulfill({ json: [] }),
  );
  await context.route("**/api/pc-consult/sessions/*/events/stream**", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" }),
  );
}

test("한 탭에서 로그아웃하면 열려 있던 다른 탭도 로그인 화면으로 돌아간다", async ({ context }) => {
  const state = { signedIn: true };
  await mockSignedInPc(context, state);
  const first = await context.newPage();
  const second = await context.newPage();
  for (const page of [first, second]) {
    await page.goto(SIGNED_IN_URL);
    await expect(page.getByText(customer.company_name, { exact: true })).toBeVisible();
  }

  await first.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(first.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  await expect(second.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  await expect(
    second.getByRole("status").filter({ hasText: "다른 탭에서 로그아웃했습니다" }),
  ).toBeVisible();
});

test("탭으로 돌아왔을 때 서버가 로그인을 모르면 로그인 화면으로 돌아간다", async ({
  context,
  page,
}) => {
  const state = { signedIn: true };
  await mockSignedInPc(context, state);
  await page.goto(SIGNED_IN_URL);
  await expect(page.getByText(customer.company_name, { exact: true })).toBeVisible();

  state.signedIn = false;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "로그인이 만료되었습니다" }),
  ).toBeVisible();
});

test("마이페이지 구매 내역이 로그인 만료로 막히면 영어 오류 대신 로그인 화면으로 돌아간다", async ({
  context,
  page,
}) => {
  const state = { signedIn: true };
  await mockSignedInPc(context, state);
  await context.route("**/api/customers/pc/consultations", (route) => route.fulfill({ json: [] }));
  let purchaseReads = 0;
  await context.route("**/api/pc-consult/purchases**", (route) => {
    purchaseReads++;
    return route.fulfill({ status: 401, json: {} });
  });
  await page.goto(SIGNED_IN_URL);
  await expect(page.getByText(customer.company_name, { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "마이페이지", exact: true }).click();
  await page.getByRole("button", { name: "구매 내역", exact: true }).click();
  await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "로그인이 만료되었습니다" }),
  ).toBeVisible();
  await expect(page.getByText("Customer request failed")).toHaveCount(0);
  expect(purchaseReads).toBeGreaterThan(0);
});

test("시작 화면에서 대화가 쌓이면 카드는 한 줄로 줄고 기록 칸이 넓어진다", async ({ page }) => {
  let sent = 0;
  await page.route("**/api/customers/pc/session", (route) =>
    route.fulfill({ status: 401, json: {} }),
  );
  await page.route("**/api/pc-consult/sessions", (route) =>
    route.fulfill({ status: 201, json: { session_id: "qa-chat" } }),
  );
  await page.route("**/api/pc-consult/sessions/*/messages", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: [] });
    const body = route.request().postDataJSON() as { text: string };
    sent++;
    const now = new Date().toISOString();
    const answer = Array.from({ length: 6 }, (_, i) => `${sent}번째 답 ${i + 1}번 줄입니다.`).join(
      "\n",
    );
    return route.fulfill({
      json: {
        action: null,
        text: "",
        sources: [],
        messages: [
          { id: sent * 2 - 1, role: "user", content: body.text, created_at: now },
          { id: sent * 2, role: "assistant", content: answer, created_at: now },
        ],
      },
    });
  });
  await page.route("**/api/pc-consult/sessions/*/events/stream**", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" }),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  const input = page.getByTestId("chat-input");
  await input.waitFor();
  const card = page.locator(".pc-type-card").first();
  const before = (await card.boundingBox())!.height;
  expect(before).toBeGreaterThan(300);

  for (const text of ["첫 번째 질문", "두 번째 질문", "세 번째 질문"]) {
    await input.fill(text);
    await input.press("Enter");
    await expect(page.locator(".chat-assistant")).toHaveCount(
      ["첫 번째 질문", "두 번째 질문", "세 번째 질문"].indexOf(text) + 1,
    );
  }

  // 카드는 한 줄 단추로 줄어도 이름으로 누를 수 있다
  await expect(page.getByRole("button", { name: /새 PC 구성하기/ })).toBeVisible();
  expect((await card.boundingBox())!.height).toBeLessThan(90);
  // 기록 칸은 80px 에 묶이지 않고, 입력줄은 화면 안에 있다
  const log = page.locator(".transcript-log");
  expect((await log.boundingBox())!.height).toBeGreaterThan(200);
  const form = (await page.locator(".chat-form").boundingBox())!;
  expect(form.y + form.height).toBeLessThanOrEqual(900);
  // 지난 말이 기록 칸 안에서 위로 스크롤해 읽힌다
  const scrollable = await log.evaluate((el) => el.scrollHeight > el.clientHeight);
  expect(scrollable).toBe(true);
});

async function reachDemoCandidates(page: Page) {
  await page.goto("/?demo");
  await page.getByRole("button", { name: "개인" }).first().click();
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await page.locator(".pc-type-new").click();
  await page.locator("#pc-budget").fill("1500000");
  await page.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await page.locator(".pc-survey button[type=submit]").click();
  await page.locator(".pc-review .pc-primary").click();
}

async function chooseRecommended(page: Page, count: number) {
  const recommended = page.locator(".pc-candidate.pc-recommended").getByRole("button", {
    name: /선택/,
  });
  const cooling = page.getByRole("group", { name: "CPU 냉각 방식" });
  for (let step = 0; step < count; step++) {
    await expect(recommended.or(cooling).first()).toBeVisible({ timeout: 60_000 });
    if (await cooling.isVisible())
      await page.getByRole("button", { name: "다음", exact: true }).click();
    else await recommended.click();
  }
}

test("고객 화면에 왼쪽 막대가 없고, 일곱 번째 단계에서도 단계 표시줄이 겹치지 않는다", async ({
  page,
}) => {
  test.setTimeout(240_000);
  await reachDemoCandidates(page);
  await expect(page.locator(".app-rail, .workspace-nav")).toHaveCount(0);

  await chooseRecommended(page, 6);
  await expect(page.locator(".pc-steps button").first()).toBeVisible();
  for (const width of [468, 700, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const found = await page.evaluate(() => {
      const items = [...document.querySelectorAll<HTMLElement>(".pc-steps button")].map((el) => ({
        box: el.getBoundingClientRect(),
        clipped: el.scrollWidth > el.clientWidth + 1,
      }));
      const overlaps: number[][] = [];
      items.forEach((a, i) =>
        items.slice(i + 1).forEach((b, j) => {
          const x = Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left);
          const y = Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top);
          if (x > 1 && y > 1) overlaps.push([i, i + 1 + j]);
        }),
      );
      return { count: items.length, overlaps, clipped: items.filter((e) => e.clipped).length };
    });
    expect(found.count, `폭 ${width}`).toBeGreaterThan(6);
    expect(found.overlaps, `폭 ${width}`).toEqual([]);
    expect(found.clipped, `폭 ${width}`).toBe(0);
  }
});

/** 팝업 안으로 옮겨 온 대화 입력줄의 마이크·보내기 단추가 빈 상자로 보이지 않는지 본다 */
async function expectModalComposer(page: Page) {
  const form = page.getByRole("dialog").locator(".screen-command-slot .chat-form");
  await expect(form).toBeVisible();
  const mic = form.getByRole("button", { name: /마이크/ });
  const send = form.getByTestId("chat-send");
  for (const button of [mic, send]) {
    const box = (await button.boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(36);
    expect(box.width).toBeLessThanOrEqual(48);
    expect(Math.abs(box.width - box.height)).toBeLessThan(2);
    // 아이콘 선이 그려진다(선 색이 none 이면 빈 단추로 보인다)
    const stroke = await button
      .locator("svg")
      .first()
      .evaluate((el) => getComputedStyle(el).stroke);
    expect(stroke).not.toBe("none");
  }
}

test("견적 확정 팝업 안의 마이크·보내기 단추가 아이콘과 크기를 갖춘다", async ({ page }) => {
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await reachDemoCandidates(page);
  await chooseRecommended(page, 8);
  const confirm = page.getByRole("button", { name: "이 견적으로 확정" });
  await expect(confirm).toBeEnabled({ timeout: 60_000 });
  await confirm.click();
  await expectModalComposer(page);
});

test("가구 모의 결제 팝업 안의 마이크·보내기 단추도 같은 모양이다", async ({ page }) => {
  test.setTimeout(120_000);
  // 상품 사진은 판매처 주소라 시험에서는 부르지 않는다
  await page.route(/ikea\.com/, (route) => route.abort());
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?demo&storefront=interior");
  await page.getByTestId("room-width").fill("330");
  await page.getByTestId("room-depth").fill("420");
  for (const name of ["침대", "책상"])
    await page
      .locator(".ic-roles li", { hasText: name })
      .getByRole("button", { name: "살 거예요" })
      .click();
  await page.getByLabel("가구에 쓸 돈").fill("300000");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  for (const role of ["침대", "책상"]) {
    await expect(page.getByRole("heading", { name: `${role} 고르기` })).toBeVisible();
    await page.getByTestId("candidate").first().getByRole("button").click();
  }
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await page.getByRole("button", { name: "결제하기", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "모의 결제" })).toBeVisible();
  await expectModalComposer(page);
});
