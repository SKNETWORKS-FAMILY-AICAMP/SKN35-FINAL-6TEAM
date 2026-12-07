import { expect, test, type Page } from "@playwright/test";
import { fixtureParts } from "../src/features/pc-consult/fixtures/demoSnapshot.fixture";

const STEPS = ["cpu", "motherboard", "ram", "gpu", "storage"] as const;
type Step = (typeof STEPS)[number];
const partsOf = (step: Step) =>
  fixtureParts.filter((part) => part.category === step && part.current_price !== null);
const LISTS: Record<Step, typeof fixtureParts> = {
  cpu: partsOf("cpu").slice(0, 3),
  motherboard: partsOf("motherboard").slice(0, 2),
  ram: partsOf("ram").slice(0, 2),
  gpu: partsOf("gpu").slice(0, 2),
  storage: partsOf("storage").slice(0, 2),
};
const byId = new Map(fixtureParts.map((part) => [part.part_id, part]));

/** 상담 서버를 흉내 냅니다. 화면, 대화 칸, 음성 처리는 실제 코드 그대로입니다. */
async function openServer(page: Page) {
  const sent: string[] = [];
  const plans: Array<Record<string, unknown>> = [];
  const messages: Array<{ id: number; role: string; content: string; created_at: string }> = [];
  // 이 부품의 후보는 release() 할 때까지 보내지 않습니다.
  const held: { step: Step | null; release: () => void } = { step: null, release: () => {} };
  // 이 부품의 후보 조회는 실패합니다.
  const failing = new Set<Step>();
  let confirmed = false;
  await page.route("**/api/pc-consult/sessions**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/").at(-1);
    const body = route.request().postDataJSON();
    switch (path) {
      case "sessions":
        return route.fulfill({ json: { session_id: "say-test" } });
      case "stream":
        return route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
      case "messages": {
        if (!body) return route.fulfill({ json: messages });
        sent.push(body.text);
        for (const [role, content] of [
          ["user", body.text],
          ["assistant", "시험용 응답입니다."],
        ])
          messages.push({
            id: messages.length + 1,
            role,
            content,
            created_at: new Date().toISOString(),
          });
        return route.fulfill({ json: { text: messages.at(-1)!.content, sources: [], messages } });
      }
      case "plan":
        plans.push(body.survey);
        return route.fulfill({
          json: {
            steps: STEPS,
            reasons: {},
            criteria: [],
            allocations: Object.fromEntries(
              STEPS.map((step) => [step, Math.floor(body.survey.budget / STEPS.length)]),
            ),
          },
        });
      case "candidates": {
        const category = body.category as Step;
        if (failing.has(category))
          return route.fulfill({ status: 503, json: { detail: "시험용 조회 실패" } });
        if (held.step === category)
          await new Promise<void>((resolve) => {
            held.release = resolve;
          });
        return route.fulfill({
          json: {
            basis: "api",
            passed: LISTS[category].map((part, index) => ({
              part,
              validation: { status: "PASS", checks: [], basis: "api" },
              recommended: index === 0,
              reason: "시험 후보",
            })),
            needsReview: [],
            rejectedCount: 0,
            missingColorCount: 0,
            criteria: [],
            sortLabel: "시험 순서",
          },
        });
      }
      case "quotes": {
        const parts = Object.values(body.selected as Record<string, number>).map((id) =>
          byId.get(id)!,
        );
        return route.fulfill({
          json: {
            quote_id: "say-quote",
            consultation_id: "say-test",
            version: body.version,
            created_at: new Date().toISOString(),
            currency: "KRW",
            status: "DRAFT",
            validation: { status: "PASS", checks: [], basis: "api" },
            total_amount: parts.reduce((total, part) => total + part.current_price!, 0),
            items: parts.map((part) => ({
              part_id: part.part_id,
              source_key: part.source_key,
              category: part.category,
              part_name_snapshot: part.name,
              unit_price: part.current_price,
              quantity: 1,
              price_checked_at: part.price_checked_at,
            })),
          },
        });
      }
      case "confirm":
        confirmed = true;
        break;
    }
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  return {
    sent,
    plans,
    held,
    failing,
    confirmed: () => confirmed,
  };
}

/** 설문을 손으로 채워 CPU 후보까지 갑니다. */
async function startByHand(page: Page) {
  await page.locator(".pc-type-new").click();
  await page.locator("#pc-budget").fill("20000000");
  await page.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await page.locator(".pc-survey button[type=submit]").click();
  await page.locator(".pc-review .pc-primary").click();
  await expect(page.getByRole("heading", { name: LISTS.cpu[0].name, exact: true })).toBeVisible();
}

async function say(page: Page, text: string) {
  await page.getByTestId("chat-input").fill(text);
  await page.getByTestId("chat-send").click();
}
const reply = (page: Page) => page.getByTestId("chat-assistant").last();
const summary = (page: Page) => page.locator(".consultation-build-summary");
const currentStep = (page: Page) => page.locator('.pc-steps [aria-current="step"]');

test("말로 조건을 적고 시작해 추천으로 담고 견적까지 간다", async ({ page }) => {
  const server = await openServer(page);
  await say(page, "300만 원 안에서 게임용 PC 맞춰줘");
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("#pc-budget")).toHaveValue("3,000,000");
  await dialog.getByRole("button", { name: "설문 창 접기" }).click();

  await say(page, "QHD 144로 해 줘");
  await expect(reply(page)).toContainText("QHD, 144프레임으로 적었어요. 이대로 시작할까요?");
  await say(page, "네");
  await expect(reply(page)).toContainText(`CPU 추천은 ${LISTS.cpu[0].name}`);
  expect(server.plans).toEqual([
    expect.objectContaining({
      budget: 3_000_000,
      purposes: ["gaming"],
      resolution: "qhd",
      frameRate: "144",
    }),
  ]);
  // 말로 고르는 번호가 카드에도 보입니다.
  await expect(page.locator(".pc-candidate .pc-eyebrow").first()).toContainText("1번 ·");

  await say(page, "추천으로 할게");
  await expect(summary(page)).toContainText(LISTS.cpu[0].name);
  await expect(reply(page)).toContainText(`메인보드 추천은 ${LISTS.motherboard[0].name}`);
  await say(page, "다른 거 보여 줘");
  await expect(reply(page)).toContainText(`2번 ${LISTS.motherboard[1].name}`);
  await say(page, "2번으로 할게요");
  await expect(summary(page)).toContainText(LISTS.motherboard[1].name);

  await say(page, "남은 건 추천대로 담아 줘");
  await expect(reply(page)).toContainText("견적이 나왔어요. 부품 5개에", { timeout: 30_000 });
  for (const step of ["ram", "gpu", "storage"] as const)
    await expect(page.locator(".workspace-results")).toContainText(LISTS[step][0].name);
  await expect(page.getByRole("button", { name: "이 견적으로 확정" })).toBeVisible();

  await say(page, "승인할게요");
  await expect(reply(page)).toContainText(
    "확정은 말로 하지 않아요. 금액과 구성을 보시고 화면에서 ‘이 견적으로 확정’을 눌러 주세요.",
  );
  expect(server.confirmed()).toBe(false);
  // 견적을 부탁한 첫 말만 상담 서버로 갔고, 나머지는 화면이 바로 처리했습니다.
  expect(server.sent).toEqual(["300만 원 안에서 게임용 PC 맞춰줘"]);
});

test("남은 부품을 추천대로 담다가 그만이라고 하면 멈춘다", async ({ page }) => {
  const server = await openServer(page);
  await startByHand(page);
  server.held.step = "ram";
  await say(page, "남은 건 추천대로 담아 줘");
  await expect(summary(page)).toContainText(LISTS.motherboard[0].name);
  await expect(currentStep(page)).toContainText("RAM");
  await say(page, "그만");
  await expect(reply(page)).toContainText("여기까지만 담을게요");
  server.held.release();
  await expect(page.getByRole("heading", { name: LISTS.ram[0].name, exact: true })).toBeVisible();
  await expect(summary(page)).not.toContainText(LISTS.ram[0].name);
  expect(server.sent).toEqual([]);
});

test("말로 맡긴 일은 손으로 화면을 움직이면 그만둔다", async ({ page }) => {
  const server = await openServer(page);
  await startByHand(page);
  server.held.step = "motherboard";
  await say(page, "남은 건 추천대로 담아 줘");
  await expect(summary(page)).toContainText(LISTS.cpu[0].name);
  await page.locator(".pc-steps button", { hasText: "CPU" }).click();
  server.held.step = null;
  server.held.release();
  await expect(currentStep(page)).toContainText("CPU");
  await expect(page.getByRole("heading", { name: LISTS.cpu[1].name, exact: true })).toBeVisible();
  await page.waitForTimeout(500);
  await expect(currentStep(page)).toContainText("CPU");
  await expect(summary(page)).not.toContainText(LISTS.motherboard[0].name);
});

test("다시 찾아도 같은 이유로 실패하면 또 알리고, 다시 찾아 나오면 추천한다", async ({ page }) => {
  const server = await openServer(page);
  await startByHand(page);
  server.failing.add("motherboard");
  await say(page, "추천으로 할게");
  await expect(reply(page)).toContainText("메인보드 후보를 불러오지 못했어요. 다시 찾아 볼까요?");
  await say(page, "다시 찾아 줘");
  const failures = page
    .getByTestId("chat-assistant")
    .filter({ hasText: "후보를 불러오지 못했어요" });
  await expect(failures).toHaveCount(2);
  server.failing.delete("motherboard");
  await say(page, "네");
  await expect(reply(page)).toContainText(`메인보드 추천은 ${LISTS.motherboard[0].name}`);
  expect(server.sent).toEqual([]);
});

test("묻는 말은 상담 직원에게 보내고 화면은 그대로 둔다", async ({ page }) => {
  const server = await openServer(page);
  await startByHand(page);
  await say(page, "추천으로 하면 얼마야?");
  await expect(reply(page)).toContainText("시험용 응답입니다.");
  expect(server.sent).toEqual(["추천으로 하면 얼마야?"]);
  await expect(currentStep(page)).toContainText("CPU");
  await expect(summary(page)).not.toContainText(LISTS.cpu[0].name);
});

test("시연에서도 첫 화면에서 말한 조건을 설문에 적고 단추로 시작한다", async ({ page }) => {
  await page.goto("/?demo");
  await page.getByRole("button", { name: "개인" }).first().click();
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await say(page, "300만 원 게임용 PC 추천해 줘");
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("#pc-budget")).toHaveValue("3,000,000");
  await dialog.getByRole("button", { name: "설문 창 접기" }).click();
  await expect(reply(page)).toContainText(
    "예산 300만 원, 고사양 게임, FHD, 60프레임으로 적었어요. 이대로 시작할까요?",
  );
  await page.getByRole("button", { name: "이대로 시작해 주세요" }).click();
  await expect(reply(page)).toContainText("CPU 추천은", { timeout: 60_000 });
});

test("마이크로 말해도 같은 화면 동작을 하고 다음 말을 듣는다", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (/flushSync|Maximum update/.test(message.text())) problems.push(message.text());
  });
  // 브라우저 음성 인식만 대신합니다. 말끝을 알아채고 보내는 과정은 화면 코드 그대로입니다.
  await page.addInitScript(() => {
    class HeardSpeech {
      onresult: ((event: { results: unknown[] }) => void) | null = null;
      start() {
        Object.assign(window, {
          hear: (transcript: string) =>
            this.onresult?.({ results: [{ isFinal: true, 0: { transcript } }] }),
        });
      }
      abort() {}
    }
    Object.assign(window, { SpeechRecognition: HeardSpeech, webkitSpeechRecognition: HeardSpeech });
  });
  const server = await openServer(page);
  await startByHand(page);
  await page.getByTestId("voice-mic").click();
  await page.evaluate(() =>
    (window as unknown as { hear: (text: string) => void }).hear("추천으로 할게."),
  );
  await expect(summary(page)).toContainText(LISTS.cpu[0].name);
  await expect(page.getByTestId("chat-user").last()).toContainText("추천으로 할게.");
  await expect(page.getByTestId("voice-status")).toContainText("듣는 중");
  await expect(reply(page)).toContainText(`메인보드 추천은 ${LISTS.motherboard[0].name}`);
  expect(server.sent).toEqual([]);
  expect(problems).toEqual([]);
});
