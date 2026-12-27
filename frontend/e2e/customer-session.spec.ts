import { expect, test, type Page } from "@playwright/test";

const loginId = "test-customer";
const password = "test-password-123";

async function fillCustomerCredentials(page: Page, id = loginId) {
  await page.getByLabel("아이디", { exact: true }).fill(id);
  await page.getByLabel("비밀번호", { exact: true }).fill(password);
}

test.describe("상담 중 고객 세션", () => {
  test.beforeEach(async ({ context }) => {
    const signedIn = new Map<string, string>();
    await context.route("**/api/customers/*/session", (route) => {
      const request = route.request();
      const store = new URL(request.url()).pathname.split("/")[3];
      if (request.method() === "DELETE") {
        signedIn.delete(store);
        return route.fulfill({ status: 204 });
      }
      if (request.method() === "POST") signedIn.set(store, request.postDataJSON().login_id);
      if (!signedIn.has(store)) return route.fulfill({ status: 401, json: {} });
      return route.fulfill({
        json: {
          login_id: signedIn.get(store),
          company_id: store === "pc" ? 11 : 12,
          company_name: store,
        },
      });
    });
    await context.route("**/api/pc-consult/sessions", (route) =>
      route.fulfill({ status: 201, json: { session_id: "test-session" } }),
    );
    await context.route("**/api/pc-consult/sessions/*/messages", (route) =>
      route.fulfill({ json: [] }),
    );
    await context.route("**/api/pc-consult/sessions/*/events/stream**", (route) =>
      route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" }),
    );
    await context.route("**/api/interior-consult/sessions/*/messages", (route) =>
      route.fulfill({ json: { messages: [] } }),
    );
  });

  async function signIn(page: Page, store: string, id = loginId) {
    await page.goto(`/?storefront=${store}#login`);
    await fillCustomerCredentials(page, id);
    await page.getByRole("button", { name: "로그인", exact: true }).click();
    await expect(page.getByRole("button", { name: "마이페이지" })).toBeVisible();
  }

  for (const store of ["pc", "interior"]) {
    test(`${store} 다른 계정 로그인은 진행 중이던 세션 확인보다 우선한다`, async ({
      page,
      context,
    }) => {
      await signIn(page, store);
      const other = await context.newPage();
      const path = `**/api/customers/${store}/session`;
      let resolve!: () => void;
      const promise = new Promise<void>((release) => {
        resolve = release;
      });
      await page.route(path, async (route) => {
        await promise;
        await route.fulfill({
          json: { login_id: loginId, company_id: store === "pc" ? 11 : 12, company_name: store },
        });
      });
      const checking = page.waitForRequest(path);
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await checking;
      try {
        await signIn(other, store, "other-customer");
        await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
        await expect(page.getByText(/다른 탭에서 다른 계정으로 로그인/)).toBeVisible();
      } finally {
        resolve();
      }
      await expect(page.getByTestId("chat-input")).toHaveCount(0);
      await expect(other.locator(".shell-user")).toContainText("other-customer");
      await expect(other.getByRole("button", { name: "로그아웃" })).toBeEnabled();
    });

    test(`${store} 알림을 놓쳐도 계정 확인 중에는 조회와 로그아웃을 할 수 없다`, async ({
      page,
      context,
    }) => {
      await page.addInitScript(() => {
        Object.defineProperty(window, "BroadcastChannel", { value: undefined });
      });
      await signIn(page, store);
      const other = await context.newPage();
      await signIn(other, store, "other-customer");
      const path = `**/api/customers/${store}/session`;
      let resolve!: () => void;
      const promise = new Promise<void>((release) => {
        resolve = release;
      });
      const actions: string[] = [];
      page.on("request", (request) => {
        if (request.method() === "DELETE" || request.url().includes("/purchases")) {
          actions.push(request.method());
        }
      });
      await page.route(path, async (route) => {
        if (route.request().method() === "GET") await promise;
        await route.fallback();
      });
      const checking = page.waitForRequest(path);
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await checking;
      try {
        for (const name of ["마이페이지", "로그아웃"]) {
          const button = page.getByRole("button", { name, exact: true });
          await expect(button).toBeDisabled();
          await button.evaluate((element: HTMLButtonElement) => element.click());
        }
        await expect(page.getByTestId("chat-input")).toBeDisabled();
        expect(actions).toEqual([]);
      } finally {
        resolve();
      }
      await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
      expect(actions).toEqual([]);
      await other.reload();
      await expect(other.locator(".shell-user")).toContainText("other-customer");
    });

    test(`${store} 알림 없이 새로고침해도 다른 계정으로 상담을 복원하지 않는다`, async ({
      page,
      context,
    }) => {
      await page.addInitScript(() => {
        Object.defineProperty(window, "BroadcastChannel", { value: undefined });
      });
      await signIn(page, store);
      const other = await context.newPage();
      await signIn(other, store, "other-customer");
      await page.reload();
      await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
      await expect(page.getByText(/다른 계정/)).toBeVisible();
      await expect(other.locator(".shell-user")).toContainText("other-customer");
    });

    test(`${store} 로그아웃은 같은 판매점의 다른 탭만 즉시 종료한다`, async ({ page, context }) => {
      const other = await context.newPage();
      const differentStore = await context.newPage();
      await signIn(page, store);
      await signIn(other, store);
      await signIn(differentStore, store === "pc" ? "interior" : "pc");
      if (store === "pc") {
        await other.getByRole("button", { name: /새 PC 구성하기/ }).click();
        await other.locator("#pc-budget").fill("1600000");
      } else {
        await other.getByTestId("room-width").fill("330");
      }
      await page.bringToFront();
      await page.getByRole("button", { name: "로그아웃" }).click();
      for (const tab of [page, other]) {
        await expect(tab.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
        await expect(tab.getByLabel("판매점 선택")).toHaveValue(store);
        await expect(tab.getByTestId("chat-input")).toHaveCount(0);
      }
      await expect(other.getByText("다른 탭에서 로그아웃했습니다.")).toBeVisible();
      await expect(differentStore.getByRole("button", { name: "마이페이지" })).toBeVisible();
    });

    test(`${store} 마이페이지에서 401을 받으면 로그인으로 돌아간다`, async ({ page }) => {
      await signIn(page, store);
      await page.route("**/purchases**", (route) => route.fulfill({ status: 401, json: {} }));
      await page.getByRole("button", { name: "마이페이지" }).click();
      // 마이페이지는 상담 이력 탭이 먼저 열리므로 구매 내역 탭을 눌러야 구매 요청이 나간다.
      await page.getByRole("button", { name: "구매 내역" }).click();
      await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
    });
  }

  test("다른 탭의 알림을 놓치면 복귀 시 세션 만료를 확인한다", async ({ page }) => {
    await signIn(page, "interior");
    const path = "**/api/customers/interior/session";
    await page.route(path, (route) => route.fulfill({ status: 503, json: {} }));
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page.getByRole("alert")).toContainText("로그인 상태를 확인할 수 없습니다.");
    await expect(page.getByRole("button", { name: "마이페이지" })).toBeVisible();
    await expect(page.getByRole("button", { name: "마이페이지" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "로그아웃" })).toBeDisabled();
    await page.route(path, (route) => route.fulfill({ status: 401, json: {} }));
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  });

  test("PC 설문 도중 세션 확인에 실패해도 재확인 후 입력을 이어간다", async ({ page }) => {
    await signIn(page, "pc");
    await page.getByRole("button", { name: /새 PC 구성하기/ }).click();
    const budget = page.locator("#pc-budget");
    await budget.fill("1600000");
    await page.route(
      "**/api/customers/pc/session",
      (route) => route.fulfill({ status: 503, json: {} }),
      { times: 1 },
    );
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page.getByRole("alert")).toContainText("로그인 상태를 확인할 수 없습니다.");
    await expect(budget).toBeDisabled();
    await page.getByRole("button", { name: "다시 확인" }).click();
    await expect(budget).toBeEnabled();
    await expect(budget).toHaveValue("1,600,000");
  });

  test("PC 상담 404는 고객 세션도 만료된 경우에만 로그아웃한다", async ({ page }) => {
    await signIn(page, "pc");
    await page.route("**/plan", (route) =>
      route.fulfill({ status: 404, json: { detail: "상담 세션이 만료되었습니다." } }),
    );
    await page.getByRole("button", { name: /새 PC 구성하기/ }).click();
    const dialog = page.getByRole("dialog");
    await dialog.locator("#pc-budget").fill("1600000");
    await dialog.getByRole("checkbox", { name: /고사양 게임/ }).check();
    await dialog.locator(".pc-survey button[type=submit]").click();
    const checked = page.waitForResponse("**/api/customers/pc/session");
    await dialog.getByRole("button", { name: "상담 시작" }).click();
    expect((await checked).status()).toBe(200);
    await expect(dialog.getByRole("alert")).toContainText("상담 세션이 만료되었습니다.");
    await page.route("**/api/customers/pc/session", (route) =>
      route.fulfill({ status: 401, json: {} }),
    );
    await dialog.getByRole("button", { name: "다시 시도" }).click();
    await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  });
});

test("PC 고객 가입은 확인된 계정으로 상담을 열고 새로고침 후 복원된다", async ({ page }) => {
  const customer = { login_id: loginId, company_id: 11, company_name: "테스트 PC 판매점" };
  let signedIn = false;
  let signupAttempts = 0;
  let reads = 0;
  let logouts = 0;
  const consultationModes: string[] = [];
  await page.route("**/api/customers/pc/signup", async (route) => {
    const request = route.request();
    expect(request.method()).toBe("POST");
    expect(request.headers()["x-buildwise-customer-request"]).toBe("1");
    expect(request.postDataJSON()).toEqual({ login_id: loginId, password });
    signupAttempts++;
    if (signupAttempts === 1) return route.fulfill({ status: 409, json: {} });
    signedIn = true;
    return route.fulfill({ status: 201, json: customer });
  });
  await page.route("**/api/customers/pc/session", async (route) => {
    const request = route.request();
    if (request.method() === "GET") {
      reads++;
      return route.fulfill({ status: signedIn ? 200 : 401, json: signedIn ? customer : {} });
    }
    expect(request.method()).toBe("DELETE");
    expect(request.headers()["x-buildwise-customer-request"]).toBe("1");
    logouts++;
    signedIn = false;
    return route.fulfill({ status: 204 });
  });
  await page.route("**/api/pc-consult/sessions", (route) => {
    consultationModes.push(route.request().headers()["x-buildwise-customer-session"]);
    return route.fulfill({ status: 201, json: { session_id: "test-customer-consultation" } });
  });
  await page.route("**/api/pc-consult/sessions/*/messages", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/pc-consult/sessions/*/events/stream**", (route) =>
    route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" }),
  );

  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "회원가입", exact: true }).click();
  await fillCustomerCredentials(page);
  const signup = page.getByRole("form", { name: "개인용 회원가입" });
  await signup.getByRole("button", { name: "회원가입", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("이미 등록된 아이디");
  expect(consultationModes).toEqual([]);
  await fillCustomerCredentials(page);
  await signup.getByRole("button", { name: "회원가입", exact: true }).click();
  await expect(page.getByText(customer.company_name, { exact: true })).toBeVisible();
  await expect.poll(() => consultationModes).toEqual(["required"]);

  await page.reload();
  await expect(page.getByText(loginId, { exact: true })).toBeVisible();
  await expect.poll(() => consultationModes).toEqual(["required", "required"]);
  expect(reads).toBeGreaterThan(0);

  let completes = 0;
  await page.route("**/api/pc-consult/sessions/*/complete", (route) => {
    completes++;
    return route.fulfill({ status: 204 });
  });
  await page.getByRole("button", { name: "상담 완료", exact: true }).click();
  await page.getByRole("button", { name: "상담 끝내기" }).click();
  await page.getByRole("button", { name: "새 상담 시작" }).click();
  await expect.poll(() => consultationModes).toEqual(["required", "required", "required"]);
  expect(completes).toBe(1);
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  expect(logouts).toBe(1);

  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  await expect.poll(() => consultationModes).toEqual(["required", "required", "required", "guest"]);
});

test("인테리어 고객은 해당 판매점에 로그인하고 가구 상담을 연다", async ({ page }) => {
  await page.route("**/api/customers/interior/session", async (route) => {
    const request = route.request();
    expect(request.method()).toBe("POST");
    expect(request.headers()["x-buildwise-customer-request"]).toBe("1");
    const credentials = request.postDataJSON();
    expect(credentials.login_id).toBe(loginId);
    if (credentials.password !== password) return route.fulfill({ status: 401, json: {} });
    return route.fulfill({
      json: { login_id: loginId, company_id: 12, company_name: "테스트 인테리어 판매점" },
    });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByLabel("판매점 선택").selectOption("interior");
  await fillCustomerCredentials(page);
  await page.getByLabel("비밀번호", { exact: true }).fill("incorrect");
  const login = page.getByRole("button", { name: "로그인", exact: true });
  await login.click();
  await expect(page.getByRole("alert")).toContainText("아이디 또는 비밀번호");
  await fillCustomerCredentials(page);
  await login.click();
  await expect(page.getByText("테스트 인테리어 판매점의 가구 상담실")).toBeVisible();
  await expect(page.getByTestId("test-data-badge")).toContainText("판매점 상품");
  await expect(page).toHaveURL(/storefront=interior/);
});

test("PC 상담 세션 생성 시 로그인 만료를 확인하면 다시 로그인할 수 있다", async ({ page }) => {
  await page.route("**/api/customers/pc/session", (route) =>
    route.fulfill({
      json: { login_id: loginId, company_id: 11, company_name: "테스트 PC 판매점" },
    }),
  );
  await page.route("**/api/pc-consult/sessions", (route) => {
    expect(route.request().headers()["x-buildwise-customer-session"]).toBe("required");
    return route.fulfill({ status: 401, json: {} });
  });
  await page.goto("/?storefront=pc#login");
  await fillCustomerCredentials(page);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("로그인이 만료되었습니다.");
  await page.getByRole("button", { name: "다시 로그인", exact: true }).click();
  await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
});
