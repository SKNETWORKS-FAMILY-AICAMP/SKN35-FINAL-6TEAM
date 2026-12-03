import { expect, test } from "@playwright/test";

const api = "**/api/pc-admin";
const company = { company_id: 1, company_name: "테스트 기업" };
const part = { part_id: "9007199254740993", name: "테스트 부품", stock_quantity: null };

// 관리자 화면의 다른 판(상품 데이터·상담 요약)은 이 시험의 대상이 아니다. 실서버에 닿아
// 로그아웃되지 않도록 먼저 404(연결 전)로 막고, 아래의 구체 경로가 우선한다.
test.beforeEach(async ({ page }) => {
  await page.route(`${api}/**`, (route) => route.fulfill({ status: 404 }));
});

test("재고 관리는 실제 인증을 확인하고 DB 저장 응답이 온 뒤 수량을 표시한다", async ({ page }) => {
  let authenticated = false;
  let reads = 0;
  let releaseSave = () => {};
  const saving = new Promise<void>((resolve) => {
    releaseSave = resolve;
  });
  await page.route(`${api}/session`, (route) => {
    const request = route.request();
    if (request.method() === "POST") {
      expect(request.headers()["x-pc-admin-request"]).toBe("1");
      expect(request.postDataJSON()).toEqual({ login_id: "test-admin", password: "test-password" });
      authenticated = true;
    }
    return route.fulfill(authenticated ? { json: company } : { status: 401 });
  });
  await page.route(`${api}/parts?**`, (route) => {
    expect(authenticated).toBe(true);
    reads++;
    return route.fulfill({ json: { items: [part], next_after: null } });
  });
  await page.route(`${api}/parts/${part.part_id}/stock`, async (route) => {
    expect(route.request().method()).toBe("PATCH");
    expect(route.request().headers()["x-pc-admin-request"]).toBe("1");
    expect(route.request().postDataJSON()).toEqual({
      stock_quantity: 0,
      expected_stock_quantity: null,
    });
    await saving;
    await route.fulfill({ json: { ...part, stock_quantity: 0 } });
  });

  await page.goto("/");
  const companySelect = page.getByRole("combobox", { name: "기업 선택" });
  await expect(companySelect.locator("option")).toHaveText(["가상전자", "인테리어 기업"]);
  await companySelect.selectOption("pc");
  await expect(page.getByLabel("아이디", { exact: true })).toHaveCount(1);
  await expect(page.getByLabel("비밀번호", { exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "재고 관리", exact: true })).toHaveCount(0);
  expect(reads).toBe(0);
  await page.getByLabel("아이디", { exact: true }).fill("test-admin");
  await page.getByLabel("비밀번호", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByRole("heading", { name: "관리자 화면" })).toBeVisible();
  await page.getByRole("button", { name: "재고 관리", exact: true }).click();

  const row = page.getByRole("row", { name: /테스트 부품/ });
  await expect(row.getByRole("cell", { name: "미확인", exact: true })).toBeVisible();
  await expect(row.getByRole("button", { name: "저장" })).toBeDisabled();
  await row.getByRole("textbox", { name: "테스트 부품 재고 수량" }).fill("0");
  await row.getByRole("button", { name: "저장" }).click();
  try {
    await expect(row.getByRole("button", { name: "저장 중" })).toBeDisabled();
    await expect(row.getByRole("cell", { name: "미확인", exact: true })).toBeVisible();
  } finally {
    releaseSave();
  }
  await expect(row.getByRole("cell", { name: "0개", exact: true })).toBeVisible();
  await expect(row.getByRole("status")).toHaveText("저장했습니다.");
});

test("동시 수정은 다시 읽고 세션 만료 시 재고를 숨긴다", async ({ page }) => {
  let stock = 30;
  await page.route(`${api}/session`, (route) => route.fulfill({ json: company }));
  await page.route(`${api}/parts?**`, (route) =>
    route.fulfill({ json: { items: [{ ...part, stock_quantity: stock }], next_after: null } }),
  );
  await page.route(`${api}/parts/${part.part_id}/stock`, (route) => {
    if (stock === 30) {
      stock = 31;
      return route.fulfill({ status: 409 });
    }
    return route.fulfill({ status: 401 });
  });

  await page.goto("/#inventory");
  await expect(page.getByRole("heading", { name: "관리자 화면" })).toBeVisible();
  await page.getByRole("button", { name: "재고 관리", exact: true }).click();
  const row = page.getByRole("row", { name: /테스트 부품/ });
  await expect(row.getByRole("cell", { name: "30개", exact: true })).toBeVisible();
  await row.getByRole("button", { name: "테스트 부품 재고 1개 감소" }).click();
  await row.getByRole("button", { name: "저장" }).click();
  await expect(row.getByRole("alert")).toContainText("다른 곳에서 재고를 수정했습니다");
  await row.getByRole("button", { name: "재고 다시 불러오기" }).click();
  await expect(row.getByRole("cell", { name: "31개", exact: true })).toBeVisible();
  await row.getByRole("button", { name: "테스트 부품 재고 1개 증가" }).click();
  await row.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("로그인이 만료되었습니다. 다시 로그인해 주세요.")).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
});
