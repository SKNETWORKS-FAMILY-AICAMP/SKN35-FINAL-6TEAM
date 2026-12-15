import { expect, test } from "@playwright/test";

test("PC 기업 홈과 재고 현황에 부품 DB 수량을 표시하고 발주 기록은 따로 조회한다", async ({
  page,
}) => {
  const cursor = "9007199254740993";
  const writes: string[] = [];
  await page.route("/api/**", (route) => {
    const request = route.request();
    const { pathname, searchParams } = new URL(request.url());
    if (pathname === "/api/pc-admin/company-admin-session") {
      return route.fulfill({ json: { display_name: "시험 관리자", role: "ADMIN" } });
    }
    if (request.method() !== "GET") writes.push(pathname);
    if (pathname === "/api/admin/dashboard") {
      const cards = {
        consultations_live: 0,
        open_tickets: 0,
        orders_today: 0,
        sales_today: 0,
        abuse_open: 0,
      };
      return route.fulfill({ json: { cards, todo: [], last_seq: 0 } });
    }
    if (pathname === "/api/admin/stats/sales") {
      return route.fulfill({ json: { trend: [{ label: "시험일", revenue: 0, orders: 0 }] } });
    }
    if (pathname === "/api/admin/work/runs" || pathname === "/api/admin/work/stock") {
      return route.fulfill({ json: [] });
    }
    if (pathname === "/api/pc-admin/catalog/health") {
      return route.fulfill({
        json: {
          total: 6,
          categories: [
            { stock_known: 3, in_stock: 3 },
            { stock_known: 2, in_stock: 0 },
          ],
        },
      });
    }
    if (pathname === "/api/pc-admin/parts") {
      const next = searchParams.get("after") === cursor;
      const search = searchParams.get("query") === "시험 GPU";
      const items = [
        { part_id: "1", name: "시험 CPU", stock_quantity: 0 },
        { part_id: cursor, name: "시험 RAM", stock_quantity: null },
      ];
      if (next || search) {
        return route.fulfill({
          json: {
            items: [{ part_id: "9007199254740994", name: "시험 GPU", stock_quantity: 34 }],
            next_after: null,
          },
        });
      }
      return route.fulfill({ json: { items, next_after: cursor } });
    }
    return route.fulfill({ status: 204 });
  });
  await page.goto("/admin?storefront=pc&mode=team");
  await expect(page.getByText("재고 있음3종")).toBeVisible();
  await expect(page.getByText("품절2종")).toBeVisible();
  await expect(page.getByText("수량 미확인1종")).toBeVisible();
  await page.getByRole("button", { name: /부품 재고 6종/ }).click();
  const table = page.getByRole("table", { name: "상품 재고 목록" });
  await expect(table.getByRole("row", { name: /시험 CPU/ })).toContainText("0개");
  await expect(table.getByRole("row", { name: /시험 RAM/ })).toContainText("미확인");
  await expect(table.getByRole("button")).toHaveCount(0);
  await page.getByRole("button", { name: "다음", exact: true }).click();
  await expect(table.getByRole("row", { name: /시험 GPU/ })).toContainText("34개");
  await page.getByRole("button", { name: "이전", exact: true }).click();
  await expect(table).toContainText("시험 CPU");
  await page.getByRole("searchbox", { name: "상품 검색" }).fill("시험 GPU");
  await page.getByRole("button", { name: "검색", exact: true }).click();
  await expect(table).toContainText("시험 GPU");
  await page.getByRole("button", { name: "발주·변동 기록" }).click();
  await expect(page.getByText(/재고에 등록된 부품이 없습니다/)).toBeVisible();
  expect(writes).toEqual([]);
});

test("PC 재고 조회 실패 시 다시 시도하고 기업 세션이 만료되면 재고를 숨긴다", async ({ page }) => {
  let status = 503;
  await page.route("/api/**", (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/api/pc-admin/company-admin-session") {
      return route.fulfill({ json: { display_name: "시험 관리자", role: "ADMIN" } });
    }
    if (pathname === "/api/pc-admin/parts") {
      if (status !== 200) return route.fulfill({ status });
      return route.fulfill({
        json: { items: [{ part_id: "1", name: "시험 CPU", stock_quantity: 8 }], next_after: null },
      });
    }
    return route.fulfill({ status: 204 });
  });
  await page.goto("/admin/stock?storefront=pc&mode=team");
  await expect(page.getByRole("alert")).toContainText("상품 목록을 불러오지 못했습니다.");
  status = 200;
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expect(page.getByRole("table")).toContainText("8개");
  status = 401;
  await page.getByRole("button", { name: "새로고침" }).click();
  await expect(page.getByRole("alert")).toContainText("기업 로그인이 만료되었습니다.");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("PC 시연과 견적의 부품 링크는 기존 변동 기록을 열고 부품 DB를 읽지 않는다", async ({
  page,
}) => {
  const parts: string[] = [];
  await page.route("/api/**", (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/api/pc-admin/company-admin-session" || pathname === "/api/auth/me") {
      return route.fulfill({ json: { display_name: "시험 관리자", role: "ADMIN" } });
    }
    if (pathname === "/api/pc-admin/parts") parts.push(pathname);
    if (pathname === "/api/admin/work/stock") return route.fulfill({ json: [] });
    return route.fulfill({ status: 204 });
  });
  await page.goto("/admin/stock?storefront=pc&mode=team&part=14");
  await expect(page.getByRole("button", { name: "발주·변동 기록" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByText(/재고에 등록된 부품이 없습니다/)).toBeVisible();
  await page.goto("/admin/stock?storefront=pc&mode=demo");
  await expect(page.getByText(/재고에 등록된 부품이 없습니다/)).toBeVisible();
  await expect(page.getByRole("button", { name: "부품 재고" })).toHaveCount(0);
  expect(parts).toEqual([]);
});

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

for (const storefront of ["pc", "interior"]) {
  test(`${storefront} 구매·견적에서 영수증을 조회해도 처리 업무를 시작하지 않는다`, async ({
    page,
  }) => {
    const writes: string[] = [];
    const interior = storefront === "interior";
    const payment = {
      quote_id: "qa-receipt",
      user_id: 21,
      session_id: "qa-session",
      paid_at: "2026-12-10T15:00:00.000Z",
      total_amount: 20000,
      items: [{ name: "시험 상품", quantity: 2, unit_price: 10000, category: "기타" }],
    };
    await page.route("/api/**", (route) => {
      const request = route.request();
      const { pathname, searchParams } = new URL(request.url());
      if (pathname === `/api/${storefront}-admin/company-admin-session`) {
        return route.fulfill({ json: { display_name: "시험 직원", role: "ADMIN" } });
      }
      if (request.method() !== "GET") writes.push(pathname);
      if (pathname === "/api/admin/work/quotes") {
        if (searchParams.get("view") !== "payments") return route.fulfill({ json: [] });
        const payments =
          searchParams.get("search") === "오류"
            ? [{ ...payment, quote_id: "qa-오류", total_amount: 21000 }]
            : [payment];
        return route.fulfill({ json: { payments, has_more: false } });
      }
      if (pathname === "/api/admin/interior/purchases") {
        return route.fulfill({ json: [{ request_id: "qa-request" }] });
      }
      return route.fulfill({ status: 204 });
    });

    await page.goto(`/admin/quotes?storefront=${storefront}&mode=team`);
    await expect(page.getByText("qa-receipt")).toBeVisible();
    await expect(page.getByText("qa-session")).toBeVisible();
    await expect(page.locator("time")).toHaveText(/2026\. 12\. 11\. 00:00:00/);
    await expect(page.getByRole("table", { name: "구매 상품" })).toContainText("20,000원");
    await expect(page.getByText("일치", { exact: true })).toBeVisible();
    await page.getByRole("searchbox", { name: "고객·견적·결제 번호 검색" }).fill("오류");
    await expect(page.getByText("확인 필요", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "다시 처리" })).toHaveCount(0);
    await page
      .getByRole("button", { name: interior ? "구매 요청" : "견적 처리", exact: true })
      .click();
    await expect(
      page.getByText(interior ? "qa-request" : "조건에 맞는 견적이 없습니다."),
    ).toBeVisible();
    expect(writes).toEqual([]);
  });
}
