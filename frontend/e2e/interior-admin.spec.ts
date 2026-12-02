import { expect, test } from "@playwright/test";

test("한 기업 로그인 폼을 통해 가구 관리자 안에서 재고를 저장한다", async ({ page }) => {
  let authenticated = false;
  const company = {
    company_id: 2026113001,
    company_name: "가구 테스트 기업",
    catalog_item_count: 3322,
  };
  const item = { part_id: "1", name: "테스트 가구 · 흰색 · SKU-001", stock_quantity: 30 };
  await page.route("**/api/interior-admin/session", (route) => {
    const request = route.request();
    if (request.method() === "POST") {
      expect(request.headers()["x-interior-admin-request"]).toBe("1");
      expect(request.headers()["x-pc-admin-request"]).toBeUndefined();
      const credentials = request.postDataJSON();
      expect(credentials.login_id).toBe("test-furniture-admin");
      if (credentials.password !== "test-password") return route.fulfill({ status: 401 });
      authenticated = true;
    }
    if (request.method() === "DELETE") {
      expect(request.headers()["x-interior-admin-request"]).toBe("1");
      authenticated = false;
      return route.fulfill({ status: 204 });
    }
    return route.fulfill(authenticated ? { json: company } : { status: 401 });
  });
  await page.route("**/api/pc-admin/session", (route) => route.fulfill({ status: 401 }));
  await page.route("**/api/interior-admin/catalog/health", (route) => {
    expect(authenticated).toBe(true);
    return route.fulfill({
      json: {
        checked_at: "2026-12-01T09:00:00Z",
        source: "IKEA UK 카탈로그 스냅샷",
        total: 3322,
        categories: [
          {
            category: "wardrobe",
            total: 3000,
            priced: 3000,
            stock_known: 3000,
            in_stock: 2990,
            with_image: 3000,
            reviewed: null,
          },
          {
            category: "desk",
            total: 322,
            priced: 322,
            stock_known: 322,
            in_stock: 322,
            with_image: 322,
            reviewed: null,
          },
        ],
        price_status: [],
        data_status: [{ value: "unverified", count: 3322 }],
        price_basis: [{ value: "GBP_ECB_REFERENCE", count: 3322 }],
        revisions: [],
        fx_date_min: "2026-11-30",
        fx_date_max: "2026-11-30",
        compatibility: [],
        provenance_note:
          "출처, 가격 기준, 환율 기준일, 검증 상태는 카탈로그를 적재할 때 기록한 값입니다.",
      },
    });
  });
  await page.route("**/api/interior-admin/items?**", (route) => {
    expect(authenticated).toBe(true);
    return route.fulfill({ json: { items: [item], next_after: null } });
  });
  await page.route("**/api/interior-admin/items/1/stock", (route) => {
    expect(authenticated).toBe(true);
    expect(route.request().headers()["x-interior-admin-request"]).toBe("1");
    expect(route.request().postDataJSON()).toEqual({
      stock_quantity: 31,
      expected_stock_quantity: 30,
    });
    item.stock_quantity = 31;
    return route.fulfill({ json: item });
  });

  await page.goto("/");
  const chooser = page.getByRole("combobox", { name: "기업 선택" });
  await chooser.selectOption("interior");
  await expect(page.getByRole("button", { name: "가구 관리자", exact: true })).toHaveCount(0);
  await expect(page.getByText("가구 테스트 기업")).toHaveCount(0);
  await page.getByLabel("아이디", { exact: true }).fill("test-furniture-admin");
  await page.getByLabel("비밀번호", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("아이디 또는 비밀번호");
  await expect(page.getByRole("heading", { name: "관리자 화면" })).toHaveCount(0);
  await page.getByLabel("비밀번호", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/#admin-interior$/);
  await expect(page.getByRole("heading", { name: "관리자 화면" })).toBeVisible();
  await expect(page.getByText("가구 테스트 기업")).toBeVisible();
  await expect(page.getByText("3,322개")).toBeVisible();
  await page.getByRole("button", { name: "재고 관리", exact: true }).click();
  const row = page.getByRole("row", { name: /SKU-001/ });
  await expect(row.getByRole("cell", { name: "30개", exact: true })).toBeVisible();
  await row.getByRole("button", { name: `${item.name} 재고 1개 증가` }).click();
  await row.getByRole("button", { name: "저장", exact: true }).click();
  await expect(row.getByRole("cell", { name: "31개", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "상품 데이터", exact: true }).click();
  await expect(page.getByRole("heading", { name: "상품 데이터" })).toBeVisible();
  await expect(page.getByRole("table", { name: "분류별 채움 상태" })).toContainText("옷장");
  await expect(page.getByText("영국 표시가 환산")).toBeVisible();
  await expect(page.getByText("3,322개가 미검증 상태입니다", { exact: false })).toBeVisible();
  await expect(
    page.getByText("상품마다 사람이 확인한 기록은 저장돼 있지 않습니다", { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole("table", { name: "분류별 채움 상태" })).toContainText("기록 없음");
  await expect(
    page.getByText("카탈로그를 적재할 때 기록한 값입니다", { exact: false }),
  ).toBeVisible();

  await page.evaluate(() => (window.location.hash = "admin-pc"));
  await expect(chooser).toHaveValue("pc");
  await expect(page.getByText("가구 테스트 기업")).toHaveCount(0);
  await expect(page.getByText("3,322개")).toHaveCount(0);

  await page.evaluate(() => (window.location.hash = "admin-interior"));
  await expect(page.getByText("3,322개")).toBeVisible();
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(chooser).toHaveValue("interior");
  await expect(page.getByText("3,322개")).toHaveCount(0);
});
