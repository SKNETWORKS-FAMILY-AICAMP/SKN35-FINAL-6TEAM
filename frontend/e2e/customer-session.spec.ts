import { expect, test, type Page } from "@playwright/test";

const loginId = "test-customer";
const password = "test-password-123";

async function fillCustomerCredentials(page: Page) {
  await page.getByLabel("아이디", { exact: true }).fill(loginId);
  await page.getByLabel("비밀번호", { exact: true }).fill(password);
}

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
