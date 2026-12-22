import { expect, test, type Page } from "@playwright/test";

async function enterConsultation(page: Page, waitForReply?: Promise<void>) {
  const messages: Array<{ id: number; role: string; content: string; created_at: string }> = [];
  const plans: Array<{ budget: number; purposes: string[] }> = [];
  await page.route("**/api/pc-consult/sessions**", async (route) => {
    const endpoint = new URL(route.request().url()).pathname.split("/").at(-1);
    const body = route.request().postDataJSON();
    if (endpoint === "sessions") return route.fulfill({ json: { session_id: "intake-test" } });
    if (endpoint === "stream")
      return route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
    if (endpoint === "messages") {
      if (!body) return route.fulfill({ json: messages });
      await waitForReply;
      const answer = "시험용 응답입니다. 조건을 확인해 주세요.";
      for (const [role, content] of [
        ["user", body.text],
        ["assistant", answer],
      ])
        messages.push({
          id: messages.length + 1,
          role,
          content,
          created_at: new Date().toISOString(),
        });
      return route.fulfill({ json: { text: answer, sources: [], messages } });
    }
    if (endpoint === "plan") {
      plans.push(body.survey);
      return route.fulfill({
        json: { steps: ["cpu"], reasons: {}, allocations: { cpu: 200000 }, criteria: [] },
      });
    }
    if (endpoint === "candidates")
      return route.fulfill({
        json: {
          basis: "api",
          passed: [],
          needsReview: [],
          rejectedCount: 0,
          missingColorCount: 0,
          criteria: [],
          sortLabel: "가격",
        },
      });
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  return plans;
}

test("모니터 포함 예산은 본체 금액을 다시 묻고, 명시한 FPS와 본체 금액으로만 설계한다", async ({
  page,
}) => {
  const plans = await enterConsultation(page);
  const input = page.getByTestId("chat-input");
  await input.fill(
    "모니터 포함 150만 원으로 게임용 PC 맞춰줘. QHD 144Hz 모니터 쓰고 게임은 144fps",
  );
  await input.press("Enter");
  await expect(page.getByText(/모니터 비용을 뺀 본체 예산/).first()).toBeVisible();
  await expect(page.locator("#pc-budget")).toHaveValue("");
  expect(plans).toHaveLength(0);
  await input.fill("본체만 120만으로");
  await input.press("Enter");
  await expect(page.getByRole("heading", { name: "내 PC 구성" })).toBeVisible();
  expect(plans).toEqual([
    expect.objectContaining({ budget: 1200000, resolution: "qhd", frameRate: "144" }),
  ]);
});

test("게임 용도와 GPU 예산, 전체 예산을 차례로 말하면 설문에서 부품 선택으로 넘어간다", async ({
  page,
}) => {
  const plans = await enterConsultation(page);
  const input = page.getByTestId("chat-input");
  await input.fill("컴퓨터 하나 사려고 하는데 고사양 게임을 1080p로 하고 싶어요");
  await input.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("checkbox", { name: /고사양 게임/ })).toBeChecked();
  await input.fill("GPU 예산은 200만 원이고 성능이 우선이야");
  await input.press("Enter");
  await expect(dialog.locator("#pc-budget")).toHaveValue("");
  expect(plans).toHaveLength(0);
  await input.fill("전체 예산은 300만 원이야");
  await input.press("Enter");
  await expect(page.getByRole("heading", { name: "내 PC 구성" })).toBeVisible();
  expect(plans).toEqual([
    expect.objectContaining({
      mode: "new",
      budget: 3000000,
      purposes: ["gaming"],
      resolution: "fhd",
      problemNote: expect.stringContaining("200만 원"),
    }),
  ]);
});

test("예산부터 말하면 나중에 고른 상담 유형에도 그 금액이 남는다", async ({ page }) => {
  const plans = await enterConsultation(page);
  const input = page.getByTestId("chat-input");
  await input.fill("전체 예산은 500만원이야");
  await input.press("Enter");
  await expect(page.locator(".screen-command-feedback")).toContainText("새 PC 조립");
  await page.getByRole("button", { name: /새 PC 구성하기/ }).click();
  await expect(page.getByRole("dialog").locator("#pc-budget")).toHaveValue("5,000,000");
  await input.fill("영상 편집용이야");
  await input.press("Enter");
  await expect(page.getByRole("heading", { name: "내 PC 구성" })).toBeVisible();
  expect(plans).toEqual([expect.objectContaining({ budget: 5000000, purposes: ["video"] })]);
});

test("채팅에서 확인된 조건을 설문에 채우고 고객이 확인한 값으로 설계를 요청한다", async ({
  page,
}) => {
  const plans = await enterConsultation(page);
  await page.getByTestId("chat-input").fill("150만 원 안에서 게임용 PC 맞춰줘. 설문 먼저 확인할게");
  await page.getByTestId("chat-send").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("#pc-budget")).toHaveValue("1,500,000");
  await expect(dialog.getByRole("checkbox", { name: /고사양 게임/ })).toBeChecked();
  expect(plans).toHaveLength(0);
  await dialog.locator("#pc-budget").fill("1600000");
  await dialog.locator(".pc-survey button[type=submit]").click();
  await expect(dialog.locator(".pc-review")).toContainText("1,600,000");
  await dialog.locator(".pc-review .pc-primary").click();
  await expect.poll(() => plans.length).toBe(1);
  expect(plans[0]).toMatchObject({ budget: 1_600_000, purposes: ["gaming"] });
});

test("대화 응답을 기다리는 동안 고객이 작성한 설문을 보존한다", async ({ page }) => {
  let respond!: () => void;
  const waitForReply = new Promise<void>((resolve) => {
    respond = resolve;
  });
  await enterConsultation(page, waitForReply);
  const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/messages"));
  await page.getByTestId("chat-input").fill("새 PC와 기존 부품 교체는 어떻게 달라요?");
  await page.getByTestId("chat-send").click();
  await sent;
  await page.getByRole("button", { name: /기존 PC 부품 교체/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("#pc-budget").fill("500000");
  const answered = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/messages"),
  );
  respond();
  await answered;
  await expect(
    page.getByText("시험용 응답입니다. 조건을 확인해 주세요.", { exact: true }),
  ).toBeAttached();
  await expect(
    dialog.getByRole("heading", { name: "지금 쓰는 PC, 무엇이 아쉬우세요?" }),
  ).toBeVisible();
  await expect(dialog.locator("#pc-budget")).toHaveValue("500,000");
});

test("채팅은 설계 전과 추가 질문 뒤에도 화면에 입력한 설문을 전달한다", async ({ page }) => {
  await enterConsultation(page);
  await page.route("**/plan", (route) =>
    route.fulfill({
      status: 422,
      json: { detail: "가벼운 작업에서도 꺼지나요?" },
    }),
  );
  await page.getByRole("button", { name: /새 PC 구성하기/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("#pc-budget").fill("1000000");
  await dialog.getByRole("checkbox", { name: /동영상 편집/ }).check();

  async function askFromFoldedForm(message: string) {
    await dialog.getByRole("button", { name: "설문 창 접기" }).click();
    await page.getByTestId("chat-input").fill(message);
    const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/messages"));
    await page.getByTestId("chat-send").click();
    expect((await sent).postDataJSON()).toMatchObject({
      survey: { budget: 1_000_000, purposes: ["video"] },
      selected: {},
    });
  }
  await askFromFoldedForm("설문지에 적었잖아요");
  await page.getByRole("button", { name: "설문 계속 작성" }).click();
  await dialog.locator(".pc-survey button[type=submit]").click();
  await dialog.locator(".pc-review .pc-primary").click();
  await expect(dialog.getByRole("alert")).toHaveText("가벼운 작업에서도 꺼지나요?");
  await askFromFoldedForm("잘 모르겠어요");
});
