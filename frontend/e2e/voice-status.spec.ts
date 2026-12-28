import { expect, test, type Page } from "@playwright/test";
import { fixtureParts } from "../src/features/pc-consult/fixtures/demoSnapshot.fixture";

/**
 * 음성 상태 표시와 얇은 음성 줄. 상담 서버는 흉내 내고, 화면은 실제 대화 칸과 상담 화면을 그대로 씁니다.
 * 마이크와 스피커는 쓰지 않습니다.
 */
// 소리는 내보내지 않습니다. 가짜 마이크는 누르고 말하기 시험만 엽니다(다른 시험은 마이크를 열지 않습니다).
test.use({
  launchOptions: {
    args: ["--mute-audio", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
  },
});

const STEPS = ["cpu", "motherboard", "ram", "gpu", "storage"] as const;
type Step = (typeof STEPS)[number];
const partsOf = (step: Step) =>
  fixtureParts.filter((part) => part.category === step && part.current_price !== null);

const LIMIT_TEXT = "이 상담의 대화 한도에 도달했습니다. 새 상담을 시작해 주세요.";

/** 브라우저 음성 인식만 대신합니다. 말끝을 알아채고 보내는 과정은 화면 코드 그대로입니다. */
async function fakeRecognition(page: Page) {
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
}

async function hear(page: Page, text: string) {
  await page.evaluate(
    (value) => (window as unknown as { hear: (text: string) => void }).hear(value),
    text,
  );
}

/**
 * 한국어 음성이 있는 브라우저 읽기를 흉내 내고, 읽은 글을 모읍니다. 헤드리스 Chrome 에는 한국어 음성이 없어
 * 실제 읽기는 2초 뒤 실패로 끝나고 음성 답이 꺼집니다. 페이지를 열기 전에 부릅니다.
 */
async function fakeSpeech(page: Page) {
  await page.addInitScript(() => {
    const said: string[] = [];
    class Utterance {
      text: string;
      lang = "";
      voice: unknown = null;
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(text: string) {
        this.text = text;
      }
    }
    const voice = { lang: "ko-KR", name: "ko", localService: true, default: true, voiceURI: "ko" };
    let current: Utterance | null = null;
    const synthesis = {
      getVoices: () => [voice],
      addEventListener: () => {},
      removeEventListener: () => {},
      cancel: () => {
        current = null;
      },
      speak: (utterance: Utterance) => {
        said.push(utterance.text);
        current = utterance;
        setTimeout(() => {
          if (current !== utterance) return;
          utterance.onstart?.();
          setTimeout(() => {
            if (current !== utterance) return;
            current = null;
            utterance.onend?.();
          }, 100);
        });
      },
    };
    Object.defineProperty(window, "speechSynthesis", { value: synthesis, configurable: true });
    Object.assign(window, { SpeechSynthesisUtterance: Utterance, spokenTexts: said });
  });
}

function spokenTexts(page: Page) {
  return page.evaluate(() =>
    (window as unknown as { spokenTexts: string[] }).spokenTexts.join(" "),
  );
}

async function openLive(
  page: Page,
  options: {
    messageStatus?: number;
    transcription?: string;
    /** 서버 음성이 모두 꺼진 상태를 답합니다. 누르고 말하기가 브라우저 받아쓰기로 돕니다. */
    browserTalk?: boolean;
    /** 서버 받아쓰기의 답을 이만큼 늦춥니다. 말을 글로 바꾸는 동안의 화면을 시험합니다. */
    transcriptionDelayMs?: number;
    /** 상품 이름 확인(transcript-check)의 답. 없으면 그 요청은 끊겨 받아쓴 글을 그대로 보냅니다. */
    check?: (text: string) => object;
    /** 설계 요청(plan)의 답을 이만큼 늦춥니다. 화면 명령이 설계하는 동안을 시험합니다. */
    planDelayMs?: number;
  } = {},
) {
  const sent: string[] = [];
  const uploads: string[] = [];
  const plans: number[] = [];
  const messages: Array<{ id: number; role: string; content: string; created_at: string }> = [];
  await page.route("**/api/pc-consult/sessions**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/").at(-1);
    // 서버 받아쓰기를 켠 시험만 음성 상태와 받아쓰기를 흉내 냅니다(읽기는 브라우저 기본 읽기).
    // 녹음 본문은 JSON 이 아니라서 본문을 읽기 전에 처리합니다.
    if (options.transcription !== undefined && path === "speech")
      return route.fulfill({ json: { enabled: false, dictionary: [], transcription: true } });
    if (options.browserTalk && path === "speech")
      return route.fulfill({ json: { enabled: false, dictionary: [], transcription: false } });
    if (options.transcription !== undefined && path === "transcription") {
      uploads.push(route.request().headers()["content-type"] ?? "");
      if (options.transcriptionDelayMs)
        await new Promise((resolve) => setTimeout(resolve, options.transcriptionDelayMs));
      return route.fulfill({ json: { text: options.transcription } });
    }
    const body = route.request().postDataJSON();
    switch (path) {
      case "transcript-check":
        if (options.check) return route.fulfill({ json: options.check(body.text) });
        break;
      case "sessions":
        return route.fulfill({ json: { session_id: "status-test" } });
      case "stream":
        return route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
      case "messages": {
        if (!body) return route.fulfill({ json: messages });
        sent.push(body.text);
        if (options.messageStatus && options.messageStatus !== 200)
          return route.fulfill({
            status: options.messageStatus,
            json: {
              detail: options.messageStatus === 429 ? LIMIT_TEXT : "상담 답을 만들지 못했습니다.",
            },
          });
        for (const [role, content] of [
          ["user", body.text],
          ["assistant", "말씀하신 조건을 반영했어요."],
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
        plans.push(Date.now());
        if (options.planDelayMs)
          await new Promise((resolve) => setTimeout(resolve, options.planDelayMs));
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
        const parts = partsOf(body.category as Step).slice(0, 3);
        return route.fulfill({
          json: {
            basis: "api",
            passed: parts.map((part, index) => ({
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
    }
    return route.abort();
  });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  return { sent, uploads, plans };
}

async function startSelection(page: Page) {
  await page.locator(".pc-type-new").click();
  await page.locator("#pc-budget").fill("2000000");
  await page.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await page.locator(".pc-survey button[type=submit]").click();
  await page.locator(".pc-review .pc-primary").click();
  await expect(page.locator('.pc-steps [aria-current="step"]')).toContainText("CPU");
}

test("조건 입력 창이 화면을 막아도 창 안의 음성 줄로 상태를 보고 말할 수 있다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page);
  await page.locator(".pc-type-new").click();
  const bar = page.getByTestId("voice-bar-window");
  await expect(bar).toBeVisible();
  await expect(bar).toHaveAttribute("data-status", "idle");
  await expect(bar).toContainText("음성 상담 대기");

  await bar.getByRole("button", { name: "마이크 켜기" }).click();
  await expect(bar).toContainText("듣는 중");
  // 창 안 줄과 음성 칸은 같은 마이크입니다.
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");

  // 설문 답이 아닌 질문은 상담 서버로 갑니다(설문 답은 화면이 받습니다. 아래 시험).
  await hear(page, "게임용이면 예산은 얼마 정도 잡아야 해요");
  await expect.poll(() => server.sent).toEqual(["게임용이면 예산은 얼마 정도 잡아야 해요"]);
  await expect(page.getByTestId("chat-assistant").last()).toContainText("조건을 반영했어요");
  await expect(bar).toHaveAttribute("data-status", "listening", { timeout: 5000 });

  await bar.getByRole("button", { name: "마이크 끄기" }).click();
  await expect(bar).toHaveAttribute("data-status", "awaiting");
  await expect(bar).toContainText("추가 질문 대기");
});

test("조건 입력 창에서 조건을 말하면 화면이 설문을 채워 후보로 넘어가고 상담 서버에는 보내지 않는다", async ({
  page,
}) => {
  await fakeRecognition(page);
  await fakeSpeech(page);
  const server = await openLive(page);
  // 음성 답을 켜야 화면이 받은 답을 소리로 읽습니다.
  await page.getByTestId("voice-reply").click();
  await expect(page.getByTestId("voice-reply")).toHaveAttribute("aria-pressed", "true");
  await page.locator(".pc-type-new").click();
  const bar = page.getByTestId("voice-bar-window");
  await bar.getByRole("button", { name: "마이크 켜기" }).click();
  await expect(bar).toContainText("듣는 중");

  await hear(page, "게임용으로 맞춰 주세요");
  await expect(page.getByTestId("chat-user").last()).toContainText("게임용으로 맞춰 주세요");
  await expect(page.getByTestId("chat-assistant").last()).toContainText(
    "부품 후보를 확인해 주세요",
  );
  await expect(page.locator('.pc-steps [aria-current="step"]')).toContainText("CPU");
  // 화면이 받은 답도 소리로 읽고, 다 읽으면 다시 듣습니다.
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await expect.poll(() => spokenTexts(page)).toContain("부품 후보를 확인해 주세요");
  expect(server.sent).toEqual([]);
});

test("화면 명령이 설계하는 동안에는 듣지 않아, 그사이 한 말을 줄 세우지 않고 설계 결과를 읽는다", async ({
  page,
}) => {
  await fakeRecognition(page);
  await fakeSpeech(page);
  const server = await openLive(page, { planDelayMs: 2500 });
  await page.getByTestId("voice-reply").click();
  await expect(page.getByTestId("voice-reply")).toHaveAttribute("aria-pressed", "true");
  await page.locator(".pc-type-new").click();
  const bar = page.getByTestId("voice-bar-window");
  await bar.getByRole("button", { name: "마이크 켜기" }).click();
  await expect(bar).toContainText("듣는 중");

  await hear(page, "게임용으로 맞춰 주세요");
  // 화면 명령이 설계를 시작했습니다(설계 요청이 서버에 닿음). 그사이 한 말은 받지 않습니다.
  await expect.poll(() => server.plans.length).toBe(1);
  await page.waitForTimeout(300);
  await hear(page, "모니터는 빼 주세요");
  await expect(page.getByTestId("chat-assistant").last()).toContainText(
    "부품 후보를 확인해 주세요",
    {
      timeout: 10000,
    },
  );
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await expect.poll(() => spokenTexts(page)).toContain("부품 후보를 확인해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  await expect(page.getByText("입력하는 동안 화면이 바뀌었습니다")).toHaveCount(0);
  expect(server.sent).toEqual([]);
});

/** 화면이 바뀌어 막았다는 안내. 대화 말풍선과 상태 알림 칸에 함께 뜨므로 말풍선만 셉니다. */
function blockedBubbles(page: Page) {
  return page
    .getByTestId("chat-assistant")
    .filter({ hasText: "입력하는 동안 화면이 바뀌었습니다" });
}

/** 받아쓴 글에 "오공칠공"이 있으면 상품 이름을 묻습니다. 후보는 options 로 정합니다. */
function confirmFor(options: Array<{ label: string; text: string }>) {
  return (text: string) =>
    text.includes("오공칠공")
      ? {
          text: "RTX 5070 가격 알려 주세요",
          confirm: { heard: "알티엑스 오공칠공", question: "어느 제품인가요?", options },
        }
      : { text };
}

test("상담 화면에서 상품 이름 확인 카드의 후보를 누르면 말을 시작한 화면 그대로 보낸다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, {
    check: confirmFor([
      { label: "RTX 5070", text: "RTX 5070 가격 알려 주세요" },
      { label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" },
    ]),
  });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  const card = page.getByTestId("voice-confirm");
  await expect(card).toBeVisible({ timeout: 8000 });
  await card.getByTestId("voice-confirm-option").filter({ hasText: "RTX 5070 Ti" }).click();
  await expect.poll(() => server.sent).toEqual(["RTX 5070 Ti 가격 알려 주세요"]);
  await expect(page.getByText("입력하는 동안 화면이 바뀌었습니다")).toHaveCount(0);
});

test("확인 질문 뒤 화면이 바뀐 다음 '네'라고 하면 처음 요청을 새 화면에서 실행하지 않고 다시 말해 달라고 한다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, {
    check: confirmFor([{ label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" }]),
  });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 8000 });
  // 질문을 다 읽고 다시 들을 때까지 기다린 뒤, CPU 를 골라 다음 단계로 넘어갑니다(화면이 바뀜).
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await page.locator(".pc-candidate").first().getByRole("button", { name: /선택/ }).click();
  await expect(page.locator('.pc-steps [aria-current="step"]')).not.toContainText("CPU");

  await hear(page, "네");
  await expect(page.getByText("입력하는 동안 화면이 바뀌었습니다").last()).toBeVisible({
    timeout: 8000,
  });
  expect(server.sent).toEqual([]);
});

test("상담 화면에서 확인 질문에 '네'라고 답하면 화면이 그대로일 때 처음 요청을 보낸다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, {
    check: confirmFor([{ label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" }]),
  });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 8000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await hear(page, "네");
  await expect.poll(() => server.sent).toEqual(["RTX 5070 Ti 가격 알려 주세요"]);
  await expect(page.getByText("입력하는 동안 화면이 바뀌었습니다")).toHaveCount(0);
});

test("확인 질문을 두고 화면을 바꾼 뒤 한 새 요청은 바로 실행하지 않고, 다시 말하면 지금 화면에서 보낸다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, {
    check: confirmFor([
      { label: "RTX 5070", text: "RTX 5070 가격 알려 주세요" },
      { label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" },
    ]),
  });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 8000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await page.locator(".pc-candidate").first().getByRole("button", { name: /선택/ }).click();
  await expect(page.locator('.pc-steps [aria-current="step"]')).not.toContainText("CPU");

  const request = "이 정도 사양이면 게임은 잘 돌아가나요";
  await hear(page, request);
  const blocked = blockedBubbles(page);
  await expect(blocked).toHaveCount(1, { timeout: 8000 });
  expect(server.sent).toEqual([]);
  // 확인 질문은 거둬졌습니다. 다시 말하면 지금 화면에서 한 요청으로 보냅니다.
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await hear(page, request);
  await expect.poll(() => server.sent).toEqual([request]);
  await expect(blocked).toHaveCount(1);
});

const TWO_OPTIONS = [
  { label: "RTX 5070", text: "RTX 5070 가격 알려 주세요" },
  { label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" },
];

async function chooseFirstCpu(page: Page) {
  await page.locator(".pc-candidate").first().getByRole("button", { name: /선택/ }).click();
  await expect(page.locator('.pc-steps [aria-current="step"]')).not.toContainText("CPU");
}

test("확인 카드가 뜬 뒤 화면이 바뀌면 카드의 후보를 눌러도 처음 요청을 새 화면에서 실행하지 않는다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, { check: confirmFor(TWO_OPTIONS) });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  const card = page.getByTestId("voice-confirm");
  await expect(card).toBeVisible({ timeout: 8000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await chooseFirstCpu(page);

  await card.getByTestId("voice-confirm-option").filter({ hasText: "RTX 5070 Ti" }).click();
  await expect(blockedBubbles(page)).toHaveCount(1, { timeout: 8000 });
  expect(server.sent).toEqual([]);
});

test("'직접 고치기'로 채운 뒤 화면이 바뀌면 입력칸에서 보내도 새 화면에서 실행하지 않는다", async ({
  page,
}) => {
  await fakeRecognition(page);
  const server = await openLive(page, { check: confirmFor(TWO_OPTIONS) });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  const card = page.getByTestId("voice-confirm");
  await expect(card).toBeVisible({ timeout: 8000 });
  await card.getByTestId("voice-confirm-edit").click();
  const input = page.getByTestId("chat-input");
  await expect(input).toHaveValue("RTX 5070 가격 알려 주세요");
  await chooseFirstCpu(page);

  await input.press("Enter");
  await expect(blockedBubbles(page)).toHaveCount(1, { timeout: 8000 });
  expect(server.sent).toEqual([]);
});

test("확인 카드의 '직접 고치기'로 채운 글은 입력칸에서 보내면 그대로 간다", async ({ page }) => {
  await fakeRecognition(page);
  const server = await openLive(page, {
    check: confirmFor([
      { label: "RTX 5070", text: "RTX 5070 가격 알려 주세요" },
      { label: "RTX 5070 Ti", text: "RTX 5070 Ti 가격 알려 주세요" },
    ]),
  });
  await startSelection(page);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

  await hear(page, "알티엑스 오공칠공 가격 알려 주세요");
  const card = page.getByTestId("voice-confirm");
  await expect(card).toBeVisible({ timeout: 8000 });
  await card.getByTestId("voice-confirm-edit").click();
  const input = page.getByTestId("chat-input");
  await expect(input).toHaveValue("RTX 5070 가격 알려 주세요");
  await input.press("Enter");
  await expect.poll(() => server.sent).toEqual(["RTX 5070 가격 알려 주세요"]);
  await expect(page.getByText("입력하는 동안 화면이 바뀌었습니다")).toHaveCount(0);
});

test("휴대폰 폭에서는 본문을 내리거나 아래 대화 판을 접어도 음성 칸이 보이고, 거기서 마이크를 끈다", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await fakeRecognition(page);
  await openLive(page);
  await startSelection(page);
  const sheet = page.locator('.consult-dock[data-mode="sheet"]');
  const voiceConsole = sheet.locator(".voice-console");
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  // 마이크를 켜면 대화 판이 절반 높이로 열려 있습니다.
  await expect(sheet).toHaveAttribute("data-size", "half");

  // 대화 판은 화면 아래에 붙어 있어, 본문을 내려도 음성 칸이 화면 안에 남습니다.
  await page.locator("#results").evaluate((element) => element.scrollIntoView());
  await expect(voiceConsole).toBeInViewport();
  // 판을 접어도 음성 칸과 마이크 단추는 남습니다.
  await sheet.locator(".consult-dock-grip").click();
  await expect(sheet).toHaveAttribute("data-size", "peek");
  await expect(voiceConsole).toBeInViewport();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  // 음성 칸이 보이는 동안에는 따로 음성 줄을 띄우지 않습니다.
  await expect(page.getByTestId("voice-bar-dock")).toHaveCount(0);

  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "false");
});

test("휴대폰 폭 시작 화면에서 음성 칸이 화면 밖이면 아래쪽에 음성 줄이 뜨고, 거기서 마이크를 끈다", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await fakeRecognition(page);
  await openLive(page);
  const dock = page.getByTestId("voice-bar-dock");
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  // 말로 상담을 시작하면 위쪽 카드가 빠집니다. 그래도 음성 칸은 화면 안에 남습니다.
  await expect(page.locator(".voice-console")).toBeInViewport({ ratio: 1 });
  // 음성 칸이 보이는 동안에는 띄우지 않습니다.
  await expect(dock).toHaveCount(0);

  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect(dock).toBeVisible();
  await expect(dock).toContainText("듣는 중");
  // 화면 아래 끝에 붙고 화면 밖으로 나가지 않습니다.
  const box = await dock.boundingBox();
  const gap = box ? 844 - (box.y + box.height) : -1;
  expect(gap).toBeGreaterThanOrEqual(0);
  expect(gap).toBeLessThanOrEqual(24);

  await dock.getByRole("button", { name: "마이크 끄기" }).click();
  await expect(dock).toHaveCount(0);
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "false");
});

test("휴대폰 폭 아래쪽 음성 줄은 이용 제한일 때 테두리 색도 바뀐다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await fakeSpeech(page);
  await openLive(page, { messageStatus: 429 });
  // 마이크 없이 음성 답만 켜도 음성 칸이 화면 밖이면 음성 줄이 뜹니다.
  await page.getByTestId("voice-reply").click();
  const dock = page.getByTestId("voice-bar-dock");
  // 글로 상담하는 시작 화면은 카드가 위에 있어, 맨 위에서는 음성 칸이 화면 아래로 벗어나 있습니다.
  const toTop = () => page.evaluate(() => window.scrollTo(0, 0));
  await toTop();
  await expect(dock).toBeVisible();
  const calm = await dock.evaluate((bar) => getComputedStyle(bar).borderTopColor);

  await page.getByTestId("chat-input").fill("안녕하세요");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("voice-status")).toHaveText("이용 제한");
  await toTop();
  await expect(dock).toHaveAttribute("data-status", "limited");
  await expect(dock).not.toHaveCSS("border-top-color", calm);
});

for (const width of [1366, 1024]) {
  test(`${width}×620 낮은 창의 시작 화면에서 마이크를 켜도 음성 칸이 가려지지 않는다`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 620 });
    await fakeRecognition(page);
    await openLive(page);
    // 이 폭의 시작 화면은 대화 칸이 안에서 따로 스크롤됩니다. 마이크 단추까지 내린 상태에서 켭니다.
    await page.locator(".consult-dock").evaluate((dock) => {
      dock.scrollTop = dock.scrollHeight;
    });
    await page.getByTestId("voice-mic").click();
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
    await expect(page.locator(".voice-console")).toBeInViewport({ ratio: 1 });
  });
}

for (const width of [1440, 1024]) {
  test(`${width}폭에서 대화 칸을 닫아도 마이크가 켜져 있으면 여는 단추가 알린다`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 800 });
    await fakeRecognition(page);
    await openLive(page);
    await startSelection(page);
    const launcher = page.locator(".consult-launcher");
    // 1280 미만에서는 대화 칸이 닫힌 채로 시작합니다.
    if (width < 1280) await launcher.click();
    await page.getByTestId("voice-mic").click();
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");

    await page.getByRole("button", { name: "상담 닫기" }).click();
    await expect(launcher).toContainText("마이크 켜짐");
    await launcher.click();
    await expect(page.locator(".consult-dock .voice-console")).toBeInViewport();
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  });
}

test("마이크를 켠 직후 커서가 단추 위에 있어도 '마이크 끄기' 글자가 바탕과 구분된다", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await fakeRecognition(page);
  await openLive(page);
  await startSelection(page);
  const mic = page.getByTestId("voice-mic");
  await mic.click();
  await expect(mic).toHaveAttribute("aria-pressed", "true");
  // 누른 뒤에도 커서(휴대폰에서는 마지막으로 누른 자리)가 단추 위에 남습니다.
  await mic.hover();
  // 색이 다 바뀐 뒤에 잽니다.
  await mic.evaluate(async (button) => {
    const changes = button.getAnimations().filter((motion) => motion instanceof CSSTransition);
    await Promise.allSettled(changes.map((change) => change.finished));
  });
  const contrast = await mic.evaluate((button) => {
    const channels = (color: string) => (color.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
    const light = (color: string) => {
      const [r, g, b] = channels(color).map((value) => {
        const unit = value / 255;
        return unit <= 0.03928 ? unit / 12.92 : ((unit + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const style = getComputedStyle(button);
    const [high, low] = [light(style.color), light(style.backgroundColor)].sort((a, b) => b - a);
    return (high + 0.05) / (low + 0.05);
  });
  // 본문 글자 기준(4.5:1)을 넘어야 합니다.
  expect(contrast).toBeGreaterThanOrEqual(4.5);
});

test("상담 서버가 대화 한도로 거절하면 이용 제한과 그 이유를 보인다", async ({ page }) => {
  await openLive(page, { messageStatus: 429 });
  await page.getByTestId("chat-input").fill("안녕하세요");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("voice-status")).toHaveText("이용 제한");
  await expect(page.locator(".voice-console")).toHaveAttribute("data-status", "limited");
  await expect(page.locator(".voice-console-detail")).toContainText("대화 한도");
});

test("상담 서버가 요청을 처리하지 못하면 상담 요청 실패로 보인다", async ({ page }) => {
  await openLive(page, { messageStatus: 500 });
  await page.getByTestId("chat-input").fill("안녕하세요");
  await page.getByTestId("chat-send").click();
  await expect(page.getByTestId("voice-status")).toHaveText("상담 요청 실패");
  await expect(page.locator(".voice-console")).toHaveAttribute("data-status", "error");
});

for (const height of [900, 800]) {
  test(`가구 화면 1440×${height} 첫 화면에서 음성 칸과 입력칸이 잘리지 않는다`, async ({
    page,
  }) => {
    await page.route(/ikea[.]com/, (route) => route.abort());
    await page.setViewportSize({ width: 1440, height });
    await page.goto("/?demo&storefront=interior");
    await expect(page.getByTestId("room-width")).toBeVisible();
    for (const target of [
      page.locator(".consult-dock .voice-console"),
      page.getByTestId("chat-input"),
    ]) {
      const box = await target.boundingBox();
      expect(box && box.y >= 0 && box.y + box.height <= height).toBe(true);
    }
  });
}

test("가구 화면 휴대폰 폭에서 아래 대화 판이 합계 띠를 가리지 않는다", async ({ page }) => {
  await page.route(/ikea[.]com/, (route) => route.abort());
  await page.setViewportSize({ width: 390, height: 844 });
  await fakeRecognition(page);
  await page.goto("/?demo&storefront=interior");
  await page.getByTestId("room-width").fill("330");
  await page.getByTestId("room-depth").fill("420");
  for (const name of ["침대", "책상"])
    await page
      .locator(".ic-roles li", { hasText: name })
      .getByRole("button", { name: "살 거예요" })
      .click();
  await page.getByLabel("가구에 쓸 돈").fill("300000");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  await expect(page.getByRole("heading", { name: "침대 고르기" })).toBeVisible();
  const sheet = page.locator('.consult-dock[data-mode="sheet"]');
  const sum = page.locator(".ic-sum");
  await page.getByTestId("voice-mic").click();
  // 마이크를 켜면 대화 판이 절반 높이로 커집니다.
  await expect(sheet).toHaveAttribute("data-size", "half");
  await expect(sheet.locator(".voice-console")).toBeInViewport();

  // 고르는 목록을 화면 위로 올리면 합계 띠(다음 단계 단추)가 대화 판 바로 위에 붙습니다.
  await page
    .getByRole("heading", { name: "침대 고르기" })
    .evaluate((element) => element.scrollIntoView());
  await expect
    .poll(async () => {
      const [bar, panel] = await Promise.all([sum.boundingBox(), sheet.boundingBox()]);
      return bar && panel ? panel.y - (bar.y + bar.height) : null;
    })
    .toBeGreaterThanOrEqual(-1);
  // 단추(이전 단계, 배치 확인하기) 한가운데를 짚으면 대화 판이 아니라 그 단추가 잡힙니다.
  const reachable = await sum.getByRole("button").evaluateAll((buttons) =>
    buttons.map((button) => {
      const box = button.getBoundingClientRect();
      const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      return hit !== null && button.contains(hit);
    }),
  );
  expect(reachable.length).toBeGreaterThan(0);
  expect(reachable).not.toContain(false);
});

test.describe("누르고 말하기와 마이크", () => {
  test.use({ permissions: ["microphone"] });

  for (const [name, options] of [
    ["브라우저 받아쓰기", { browserTalk: true }],
    ["서버 받아쓰기", { transcription: "보내면 안 되는 말" }],
  ] as const)
    test(`${name}로 누르고 말하는 중에 마이크를 켜면 마이크만 남는다`, async ({ page }) => {
      await fakeRecognition(page);
      const server = await openLive(page, options);
      const mic = page.getByTestId("voice-mic");
      const talk = page.getByTestId("voice-talk");
      await talk.click();
      await expect(talk).toHaveAttribute("aria-pressed", "true");
      await expect(mic).toHaveAttribute("aria-pressed", "false");

      await mic.click();
      await expect(mic).toHaveAttribute("aria-pressed", "true");
      await expect(talk).toHaveAttribute("aria-pressed", "false");
      await expect(talk).toHaveText("누르고 말하기");
      await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
      // 사라진 '보내기'를 누르라는 안내가 남지 않습니다.
      await expect(page.locator(".voice-console")).not.toContainText("보내기");

      // 이어서 말하면 마이크가 받아 말끝에서 보냅니다. 접은 말은 보내지 않습니다.
      const question = "게임용이면 예산은 얼마 정도 잡아야 해요";
      await hear(page, question);
      await expect.poll(() => server.sent).toEqual([question]);
      expect(server.uploads).toHaveLength(0);
    });
});

test.describe("브라우저 음성 인식이 없는 환경", () => {
  // 가짜 마이크로 실제 녹음과 업로드를 거칩니다.
  test.use({ permissions: ["microphone"] });

  test("조건 입력 창 안 음성 줄의 누르고 말하기로 말해서 보낸다", async ({ page }) => {
    await page.addInitScript(() => {
      for (const name of ["SpeechRecognition", "webkitSpeechRecognition"])
        Object.defineProperty(window, name, { value: undefined, configurable: true });
    });
    const server = await openLive(page, {
      transcription: "게임용이면 예산은 얼마 정도 잡아야 해요",
    });
    await page.locator(".pc-type-new").click();
    const bar = page.getByTestId("voice-bar-window");
    // 켤 수 없는 마이크 단추 대신 누르고 말하기만 둡니다.
    await expect(bar.getByRole("button", { name: "누르고 말하기" })).toBeVisible();
    await expect(bar.getByRole("button", { name: "마이크 켜기" })).toHaveCount(0);

    await bar.getByRole("button", { name: "누르고 말하기" }).click();
    await expect(bar).toHaveAttribute("data-status", "listening");
    await expect(bar).toContainText("보내기를 누르세요");
    await page.waitForTimeout(1200);
    await bar.getByRole("button", { name: "보내기" }).click();
    await expect.poll(() => server.sent).toEqual(["게임용이면 예산은 얼마 정도 잡아야 해요"]);
    expect(server.uploads).toHaveLength(1);
    expect(server.uploads[0]).toMatch(/^audio\//);
    await expect(page.getByTestId("chat-assistant").last()).toContainText("조건을 반영했어요");
    // 말로 보낸 턴의 답은 소리로도 읽습니다. 창 안 줄에서 읽기를 멈추고 다시 말할 수 있어야 합니다.
    const talk = bar.getByRole("button", { name: "누르고 말하기" });
    const stop = bar.getByRole("button", { name: "그만 읽기" });
    await expect(talk.or(stop)).toBeVisible();
    if (await stop.isVisible()) {
      await stop.click();
      await expect(bar).toHaveAttribute("data-status", "stopped");
    }
    await expect(talk).toBeEnabled();
  });

  test("휴대폰 폭 시작 화면에서 누르고 말하면 글로 바꾸는 동안에도 대화가 그대로 보인다", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const words = "게임용이면 예산은 얼마 정도 잡아야 해요";
    await openLive(page, { transcription: words, transcriptionDelayMs: 600 });
    const panel = page.locator(".consultation-transcript");
    const voice = page.locator(".voice-console");
    await voice.getByRole("button", { name: "누르고 말하기" }).click();
    await expect(panel).toHaveAttribute("data-voice-chat", "true");
    // 보낸 말이 나타나기 전에 시작 화면 카드로 돌아가면 음성 칸이 밀렸다가 다시 올라옵니다.
    await panel.evaluate((element) => {
      const left: number[] = [];
      Object.assign(window, { leftChat: left });
      new MutationObserver(() => {
        const sent = element.querySelector('[data-testid="chat-user"]');
        if (!sent && !element.hasAttribute("data-voice-chat")) left.push(performance.now());
      }).observe(element, { attributes: true, attributeFilter: ["data-voice-chat"] });
    });
    await page.waitForTimeout(1200);
    await voice.getByRole("button", { name: "보내기" }).click();
    await expect(page.getByTestId("chat-user").last()).toContainText(words);
    const left = await page.evaluate(
      () => (window as unknown as { leftChat: number[] }).leftChat.length,
    );
    expect(left).toBe(0);
  });
});
