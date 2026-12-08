import { fixtureParts } from "../src/features/pc-consult/fixtures/demoSnapshot.fixture";
import { expect, test, type Page } from "@playwright/test";

async function sayOrType(page: Page, text: string, speech: boolean | "start" = false) {
  if (!speech) {
    const input = page.getByTestId("chat-input");
    await input.fill(text);
    await input.press("Enter");
    return;
  }
  if (speech === "start")
    await page.getByRole("button", { name: "마이크 켜기", exact: true }).click();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.dataset.listening))
    .toBe("yes");
  await page.evaluate(
    (text) => window.dispatchEvent(new CustomEvent("test-speech", { detail: text })),
    text,
  );
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    class Recognition {
      onresult?: (event: { results: { isFinal: boolean; 0: { transcript: string } }[] }) => void;
      receive = (event: Event) =>
        this.onresult?.({
          results: [{ isFinal: true, 0: { transcript: (event as CustomEvent<string>).detail } }],
        });
      start() {
        document.documentElement.dataset.listening = "yes";
        window.addEventListener("test-speech", this.receive);
      }
      abort() {
        delete document.documentElement.dataset.listening;
        window.removeEventListener("test-speech", this.receive);
      }
    }
    Object.defineProperty(window, "SpeechRecognition", { value: Recognition });
  });
});

test("PC 음성·채팅·버튼이 같은 구성으로 견적 승인과 모의 결제까지 이어진다", async ({ page }) => {
  test.setTimeout(180000);
  await page.goto("/?demo&pace=300");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await sayOrType(page, "나 새 컴퓨터 맞추고 싶어", "start");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await sayOrType(page, "예산은 150만 원");
  for (let i = 0; i < 8; i++) {
    const card = page.locator(".pc-candidate.pc-recommended").first();
    await expect(card).toBeVisible({ timeout: 30000 });
    const name = await card.locator("h3").innerText();
    if (i === 1) await card.getByRole("button").click();
    else await sayOrType(page, i === 0 ? name + " 고르자" : "추천 부품으로 하자", i === 0);
    await expect(
      page.locator(".pc-candidate").getByRole("heading", { name, exact: true }),
    ).toHaveCount(0);
    if (i < 7) await expect(page.locator(".pc-build-list")).toContainText(name);
  }
  await expect(page.getByRole("button", { name: "이 견적으로 확정" })).toBeEnabled({
    timeout: 30000,
  });
  await sayOrType(page, "승인할게");
  if (await dialog.getByRole("checkbox").isVisible()) await sayOrType(page, "조건에 동의할게");
  await expect(page.getByRole("heading", { name: "선택하신 견적을 승인했어요." })).toBeVisible();
  await sayOrType(page, "결제할게", true);
  await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toBeVisible();
});

test("인테리어 화면 순서로 선택한 상품과 승인·구매의 세션 및 금액이 같다", async ({ page }) => {
  const customer = { login_id: "fixture", company_id: 12, company_name: "시험 가구점" };
  const purchases: unknown[] = [];
  const approvals: unknown[] = [];
  await page.route("**/api/customers/interior/session", (route) =>
    route.fulfill({ json: customer }),
  );
  await page.route("**/api/interior-consult/sessions/*/messages", (route) =>
    route.fulfill({ json: { messages: [] } }),
  );
  await page.route("**/api/interior-consult/messages", (route) =>
    route.fulfill({ json: { text: "방 조건을 확인했습니다.", sources: [], memory: {} } }),
  );
  await page.route("**/api/interior-consult/products**", (route) =>
    route.fulfill({
      json: {
        items: [1, 2].map((n) => ({
          role: "desk",
          sku: "desk-" + n,
          name: "시험 책상 " + n,
          color: "white",
          product_type: null,
          image_url: null,
          source_url: null,
          price: 10000 * n,
          width_mm: 800,
          depth_mm: 500,
          height_mm: 700,
          stock: 1,
        })),
      },
    }),
  );
  await page.route("**/api/interior-consult/quotes/confirm", (route) => {
    const body = route.request().postDataJSON();
    approvals.push(body);
    return route.fulfill({ json: body.quote_id });
  });
  await page.route("**/api/interior-consult/purchases", (route) => {
    purchases.push(route.request().postDataJSON());
    return route.fulfill({ json: {} });
  });
  await page.goto("/?storefront=interior#workspace");
  await sayOrType(page, "방 330×420, 책상 30만 원 안에서");
  const second = page.getByTestId("candidate").nth(1);
  await expect(second).toBeVisible();
  const price = await second.locator(".ic-card-side > strong").innerText();
  const name = await second.locator("h3").getAttribute("title");
  await sayOrType(page, "두 번째 책상으로 하자", "start");
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await expect(page.locator(".screen-command-feedback")).toContainText(name!);
  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await expect(page.getByTestId("quote-total")).toHaveText(price);
  await sayOrType(page, "결제할게");
  expect(purchases).toHaveLength(0);
  await sayOrType(page, "이 견적 승인할게");
  await expect(page.getByTestId("quote-confirmed")).toBeVisible();
  await page.getByRole("button", { name: "결제하기", exact: true }).click();
  await sayOrType(page, "결제할게", true);
  await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toBeVisible();
  expect(approvals).toHaveLength(1);
  expect(purchases).toEqual(approvals);
  expect(purchases[0]).toMatchObject({
    session_id: expect.any(String),
    quote_id: expect.any(String),
    items: [
      { role: "desk", sku: "desk-" + name!.at(-1), unit_price: Number(price.replace(/\D/g, "")) },
    ],
  });
});

test("PC 고객의 승인·구매는 화면에 고른 후보와 같은 세션·견적을 사용하고 저장 실패를 재시도한다", async ({
  page,
}) => {
  const id = "pc-mixed-session";
  const cpus = fixtureParts.filter((p) => p.category === "cpu").slice(0, 2);
  const selected = cpus[1];
  const validation = { status: "PASS", checks: [], basis: "api" };
  const quote = {
    quote_id: "mixed-quote",
    consultation_id: id,
    version: 1,
    status: "DRAFT",
    currency: "KRW",
    created_at: new Date().toISOString(),
    total_amount: selected.current_price,
    validation,
    items: [
      {
        part_id: selected.part_id,
        source_key: selected.source_key,
        category: "cpu",
        part_name_snapshot: selected.name,
        unit_price: selected.current_price,
        quantity: 1,
      },
    ],
  };
  const customer = { login_id: "fixture", company_id: 11, company_name: "시험 PC점" };
  let approved = 0,
    attempts = 0;
  await page.route("**/api/customers/pc/session", (r) => r.fulfill({ json: customer }));
  await page.route("**/api/pc-consult/sessions", (r) => r.fulfill({ json: { session_id: id } }));
  await page.route("**/api/pc-consult/sessions/" + id + "/**", (r) => {
    const url = new URL(r.request().url()).pathname;
    if (url.endsWith("/stream"))
      return r.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
    if (url.endsWith("/messages")) return r.fulfill({ json: [] });
    const body = r.request().postDataJSON();
    if (url.endsWith("/plan")) {
      expect(body.survey).toMatchObject({ budget: 1500000, purposes: ["gaming"] });
      return r.fulfill({
        json: { steps: ["cpu"], reasons: {}, criteria: [], allocations: { cpu: 1500000 } },
      });
    }
    if (url.endsWith("/candidates"))
      return r.fulfill({
        json: {
          basis: "api",
          passed: cpus.map((part) => ({ part, validation })),
          needsReview: [],
          criteria: [],
          sortLabel: "시험 순서",
          rejectedCount: 0,
          missingColorCount: 0,
        },
      });
    if (url.endsWith("/quotes")) {
      expect(body.selected).toEqual({ cpu: selected.part_id });
      return r.fulfill({ json: quote });
    }
    if (url.endsWith("/quotes/1/confirm")) {
      expect(body.quote_id).toBe(quote.quote_id);
      approved++;
      return r.fulfill({
        json: {
          storage: "session",
          message: "시험 승인",
          quote: { ...quote, status: "CONFIRMED" },
        },
      });
    }
    if (url.endsWith("/purchases")) {
      expect(body).toEqual({ quote_id: quote.quote_id });
      attempts++;
      return attempts === 1
        ? r.fulfill({ status: 503, json: { detail: "시험 저장 실패" } })
        : r.fulfill({ json: {} });
    }
    return r.abort();
  });
  await page.goto("/?storefront=pc#workspace");
  await sayOrType(page, "150만 원 안에서 게임용 PC 맞춰줘");
  await expect(page.getByRole("heading", { name: selected.name, exact: true })).toBeVisible();
  await sayOrType(page, "두 번째 CPU로 하자", "start");
  await expect(page.locator(".pc-quote-table")).toContainText(selected.name);
  await page.getByRole("button", { name: "이 견적으로 확정" }).click();
  // 승인 전부터 입력 중이던 문장이 새 결제 화면에서 자동으로 실행되어서는 안 된다.
  await page.getByTestId("chat-input").fill("결제할게");
  await page.getByRole("button", { name: "확인하고 견적 승인" }).click();
  await expect(page.getByRole("heading", { name: "결제할 견적을 확인해 주세요." })).toBeVisible();
  await page.getByTestId("chat-input").press("Enter");
  await expect(page.locator(".screen-command-feedback")).toContainText(
    "입력하는 동안 화면이 바뀌었습니다",
  );
  expect(attempts).toBe(0);
  await sayOrType(page, "결제할게");
  await expect(page.getByRole("alert")).toContainText("시험 저장 실패");
  await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toHaveCount(0);
  await page.getByRole("button", { name: "결제하기", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toBeVisible();
  expect(approved).toBe(1);
  expect(attempts).toBe(2);
});
