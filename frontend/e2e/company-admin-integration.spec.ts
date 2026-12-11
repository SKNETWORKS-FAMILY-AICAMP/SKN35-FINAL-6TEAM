import { expect, test } from "@playwright/test";

test("가구 어드민 재고 URL 새로고침과 기업 로그아웃 재시도", async ({ page }) => {
  const logouts: string[] = [];
  let attempts = 0;
  await page.route("/api/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/interior-admin/company-admin-session") {
      return route.fulfill({ json: { display_name: "시험 직원", role: "ADMIN" } });
    }
    if (path === "/api/admin/interior/catalog") {
      return route.fulfill({ json: [{ catalog_item_id: 1, name: "시험 상품", sku: "QA-1" }] });
    }
    if (path === "/api/interior-admin/session" && request.method() === "DELETE") {
      expect(request.headers()["x-interior-admin-request"]).toBe("1");
      logouts.push("기업");
      return route.fulfill({ status: 204 });
    }
    if (path === "/api/auth/logout" && request.method() === "POST") {
      logouts.push("직원");
      return route.fulfill({ status: ++attempts === 1 ? 503 : 204 });
    }
    return route.fulfill({ status: 204 });
  });

  await page.goto("/admin/stock?storefront=interior&mode=team");
  const sku = page.getByRole("cell", { name: "QA-1" });
  await expect(sku).toBeVisible();
  await page.reload();
  await expect(sku).toBeVisible();
  const logout = page.getByRole("button", { name: "로그아웃", exact: true });
  await logout.click();
  await expect(page.getByRole("alert")).toContainText("다시 시도");
  await logout.click();
  await expect(page).toHaveURL(/\/#login$/);
  expect(logouts).toEqual(["기업", "직원", "기업", "직원"]);
});

test("PC 기업 어드민에서 로그아웃하면 바깥 로그인 폼으로 돌아간다", async ({ page }) => {
  const logouts: string[] = [];
  await page.route("/api/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/pc-admin/company-admin-session") {
      return route.fulfill({ json: { display_name: "시험 직원", role: "ADMIN" } });
    }
    if (path === "/api/pc-admin/session" && request.method() === "DELETE") {
      expect(request.headers()["x-pc-admin-request"]).toBe("1");
      logouts.push("기업");
    }
    if (path === "/api/auth/logout" && request.method() === "POST") logouts.push("직원");
    return route.fulfill({ status: 204 });
  });

  await page.goto("/#admin-pc");
  const frame = page.frameLocator('iframe[title="기업 어드민"]');
  await frame.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "기업 선택" })).toBeVisible();
  await expect(page).toHaveURL(/\/#login$/);
  expect(logouts).toEqual(["기업", "직원"]);
});
