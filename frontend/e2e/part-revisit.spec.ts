import { expect, test, type Page } from "@playwright/test";
import { fixtureParts } from "../src/features/pc-consult/fixtures/demoSnapshot.fixture";

const STEPS = ["cpu", "motherboard", "ram", "gpu", "storage"] as const;
type Step = (typeof STEPS)[number];
const partsOf = (step: Step) =>
  fixtureParts.filter((part) => part.category === step && part.current_price !== null);
const amd = partsOf("cpu").filter((part) => part.brand === "AMD");
const intel = partsOf("cpu").find((part) => part.brand === "Intel")!;
const [boardA, boardB] = partsOf("motherboard");
const [ram] = partsOf("ram");
const [gpu] = partsOf("gpu");
const [storage] = partsOf("storage");

/** 상담 서버를 흉내 냅니다. 화면은 실제 대화 칸과 부품 선택 화면을 그대로 씁니다. */
async function openConsultation(page: Page) {
  const calls: string[] = [];
  const candidates: Array<{ category: Step; selected: Partial<Record<Step, number>> }> = [];
  const messages: Array<{ id: number; role: string; content: string; created_at: string }> = [];
  // 통과한 후보가 없으면 화면이 그 부품에서 멈춥니다. 대화가 오가면 서버가 후보를 다시 찾습니다.
  const stock = { gpuAfterMessage: false, gpu: true, storage: true };
  await page.route("**/api/pc-consult/sessions**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/").at(-1);
    const body = route.request().postDataJSON();
    switch (path) {
      case "sessions":
        return route.fulfill({ json: { session_id: "revisit-test" } });
      case "stream":
        return route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
      case "messages": {
        if (!body) return route.fulfill({ json: messages });
        calls.push(`message:${body.text}`);
        if (stock.gpuAfterMessage) stock.gpu = true;
        for (const [role, content] of [
          ["user", body.text],
          ["assistant", "말씀하신 조건으로 후보를 다시 확인할게요."],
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
        calls.push(`candidates:${category}`);
        candidates.push({ category, selected: body.selected });
        const parts = {
          cpu: [amd[0], amd[1], intel],
          motherboard: [boardA, boardB],
          ram: [ram],
          gpu: stock.gpu ? [gpu] : [],
          storage: stock.storage ? [storage] : [],
        }[category];
        return route.fulfill({
          json: {
            basis: "api",
            passed: parts.map((part, index) => ({
              part,
              validation: {
                status: "PASS",
                checks: [
                  {
                    code: "DESIGN_RANK",
                    status: "PASS",
                    message: "시험 후보",
                    sources: [{ title: "시험 원문", url: "https://example.test/spec" }],
                  },
                ],
                basis: "api",
              },
              // 다시 설계는 추천 표시가 붙은 후보만 자동으로 담고, 브랜드를 바꾸면 그 브랜드 후보만 남습니다.
              // 그래서 시험 서버는 CPU 브랜드마다 추천을 하나씩 둡니다.
              recommended: index === 0 || part === intel,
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
    }
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  await page.locator(".pc-type-new").click();
  await page.locator("#pc-budget").fill("20000000");
  await page.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await page.locator(".pc-survey button[type=submit]").click();
  await page.locator(".pc-review .pc-primary").click();
  return { calls, candidates, stock };
}

const currentStep = (page: Page) => page.locator('.pc-steps [aria-current="step"]');
const choose = (page: Page, name: string) =>
  page.getByRole("button", { name: `${name} 선택`, exact: true }).click();
async function say(page: Page, text: string) {
  await page.getByTestId("chat-input").fill(text);
  await page.getByTestId("chat-send").click();
}

test("GPU를 보다가 CPU를 바꾸고 싶다고 하면 CPU 탭을 누른 것처럼 CPU 후보로 돌아간다", async ({
  page,
}) => {
  const server = await openConsultation(page);
  await choose(page, amd[0].name);
  await choose(page, boardA.name);
  await choose(page, ram.name);
  await expect(currentStep(page)).toContainText("GPU");

  await say(page, "CPU를 바꾸고 싶어");
  await expect(currentStep(page)).toContainText("CPU");
  await expect(page.getByRole("heading", { name: amd[1].name, exact: true })).toBeVisible();
  // 고른 부품은 그대로이고, 고르기 전까지 다른 부품으로 넘어가지 않습니다.
  for (const part of [amd[0], boardA, ram])
    await expect(page.locator(".consultation-build-summary")).toContainText(part.name);
  await expect(page.getByTestId("chat-user").last()).toContainText("CPU를 바꾸고 싶어");
  await expect(page.getByTestId("chat-assistant").last()).toContainText("CPU 후보");
  // 화면이 바로 처리한 말은 상담 서버를 부르지 않습니다.
  expect(server.calls.filter((call) => call.startsWith("message:"))).toEqual([]);

  await choose(page, amd[1].name);
  await expect(currentStep(page)).toContainText("메인보드");
  await expect(page.locator(".pc-steps .pc-stale")).toContainText(["메인보드", "RAM"]);
  await expect
    .poll(() => server.candidates.at(-1))
    .toMatchObject({ category: "motherboard", selected: { cpu: amd[1].part_id } });
});

test("조건을 바꿔 다시 설계하던 중에도 저장장치로 넘어가지 않고 CPU 후보로 돌아간다", async ({
  page,
}) => {
  const server = await openConsultation(page);
  server.stock.gpu = false;
  server.stock.storage = false;
  server.stock.gpuAfterMessage = true;
  await choose(page, amd[0].name);
  await expect(currentStep(page)).toContainText("메인보드");
  server.stock.gpuAfterMessage = false;
  await say(page, "CPU를 AMD에서 인텔로 바꾸고 싶어");
  // 새 설계는 통과한 후보를 차례로 담다가 후보가 없는 GPU에서 멈춥니다.
  await expect(page.locator(".consultation-build-summary")).toContainText(ram.name);
  await expect(currentStep(page)).toContainText("GPU");
  server.stock.gpuAfterMessage = true;

  await say(page, "씨피유 다시 골라줘");
  await expect(currentStep(page)).toContainText("CPU");
  await expect(page.getByRole("heading", { name: intel.name, exact: true })).toBeVisible();
  await expect(page.locator(".consultation-build-summary")).toContainText(intel.name);
});

test("조건을 붙여 말하면 화면을 먼저 옮기고 상담 서버에도 보낸다", async ({ page }) => {
  const server = await openConsultation(page);
  await choose(page, amd[0].name);
  await choose(page, boardA.name);
  await expect(currentStep(page)).toContainText("RAM");
  server.calls.length = 0;

  await say(page, "더 싼 CPU로 바꿔줘");
  await expect(currentStep(page)).toContainText("CPU");
  await expect(page.getByTestId("chat-assistant").last()).toContainText("말씀하신 조건으로");
  // 서버는 한 상담의 요청을 차례로 처리합니다. 후보 조회가 먼저 가야 답을 기다리는 동안 후보가 보입니다.
  expect(server.calls.slice(0, 2)).toEqual(["candidates:cpu", "message:더 싼 CPU로 바꿔줘"]);
  await expect.poll(() => server.calls.at(-1)).toBe("candidates:cpu");
});

test("아직 고르지 않은 부품은 건너뛰지 않고 지금 차례를 알려 준다", async ({ page }) => {
  const server = await openConsultation(page);
  await choose(page, amd[0].name);
  await expect(currentStep(page)).toContainText("메인보드");
  await say(page, "그래픽카드 다른 걸로 바꿔줘");
  await expect(page.getByTestId("chat-assistant").last()).toContainText("아직 GPU를 고르기 전");
  await expect(currentStep(page)).toContainText("메인보드");
  expect(server.calls.filter((call) => call.startsWith("message:"))).toEqual([]);
});

test("마이크로 말해도 같은 탭으로 돌아간다", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (/flushSync|Maximum update/.test(message.text())) problems.push(message.text());
  });
  // 브라우저 음성 인식만 대신합니다. 말끝을 알아채고 보내는 과정은 화면 코드 그대로입니다.
  await page.addInitScript(() => {
    class HeardSpeech {
      onresult: ((event: { results: unknown[] }) => void) | null = null;
      onaudiostart: (() => void) | null = null;
      start() {
        setTimeout(() => this.onaudiostart?.());
        Object.assign(window, {
          hear: (transcript: string) =>
            this.onresult?.({ results: [{ isFinal: true, 0: { transcript } }] }),
        });
      }
      abort() {}
    }
    Object.assign(window, { SpeechRecognition: HeardSpeech, webkitSpeechRecognition: HeardSpeech });
  });
  const server = await openConsultation(page);
  await choose(page, amd[0].name);
  await choose(page, boardA.name);
  await expect(currentStep(page)).toContainText("RAM");
  await page.getByTestId("voice-mic").click();
  await page.evaluate(() =>
    (window as unknown as { hear: (text: string) => void }).hear("씨피유 다시 골라줘."),
  );
  await expect(currentStep(page)).toContainText("CPU");
  await expect(page.getByTestId("chat-user").last()).toContainText("씨피유 다시 골라줘.");
  await expect(page.getByTestId("chat-assistant").last()).toContainText("CPU 후보를 다시");
  // 화면이 답했으니 마이크는 답을 기다리느라 멈춰 있지 않고 다음 말을 듣습니다.
  await expect(page.getByTestId("voice-status")).toContainText("듣는 중");
  expect(server.calls.filter((call) => call.startsWith("message:"))).toEqual([]);
  expect(problems).toEqual([]);
});
