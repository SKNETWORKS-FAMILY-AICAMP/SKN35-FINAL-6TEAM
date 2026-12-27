import { expect, test, type Page } from "@playwright/test";
import { sineWav } from "./sineWav";

/**
 * QA 기능 테스트 시트의 음성 항목 가운데 '배포 사이트에서 확인 불가'로 남은 것을 시트의 재현 순서대로 돌립니다.
 * 제목 앞 번호가 시트의 번호입니다. PC 와 가구 상담 화면은 그대로 쓰고, 상담 서버의 답과 브라우저의
 * 받아쓰기, 읽기만 흉내 냅니다. 마이크 권한 거절(171)은 Chrome 의 권한 설정을 실제로 막고 봅니다.
 *
 * 416(빠른 응답 선택지)은 시험이 없습니다. PC 와 가구 상담의 답에는 선택지 단추가 실리지 않습니다.
 * 시트의 항목은 배포 사이트처럼 서버 음성을 끈 채로 봅니다. 가구 상담의 서버 음성은 맨 아래에서 따로 봅니다.
 */
// 소리 크기 표시가 마이크를 엽니다. 실제 마이크 대신 Chrome 의 가짜 장치를 씁니다.
test.use({ launchOptions: { args: ["--mute-audio", "--use-fake-device-for-media-stream"] } });

/** 시트의 재현 순서에 적힌 말. */
const SPOKEN = "예산 백오십만원";
/** 두 문장이라 읽기를 멈췄을 때 다음 문장으로 넘어가지 않는지 볼 수 있습니다. */
const ANSWER = "주문하신 다음 날부터 준비해요. 자세한 일정은 견적에서 보실 수 있어요.";

declare global {
  interface Window {
    qaVoice: {
      /** 지금 듣는 인식기로 받아쓰기 결과를 보냅니다. */
      result: (text: string, final: boolean) => void;
      /** 처음 켠 인식기로 같은 결과를 늦게 한 번 더 보냅니다. */
      late: (text: string) => void;
      fail: (code: string) => void;
      /** 읽기 시작한 문장과, 읽다가 멈춘 문장. */
      said: string[];
      cut: string[];
    };
  }
}

/** 브라우저의 받아쓰기와 읽기를 대신합니다. 읽기는 멈출 때까지 끝나지 않아 읽는 중 상태를 볼 수 있습니다. */
async function fakeVoice(page: Page) {
  await page.addInitScript(() => {
    type Listener = {
      onresult: ((event: { results: unknown[] }) => void) | null;
      onerror: ((event: { error: string }) => void) | null;
      onaudiostart: (() => void) | null;
    };
    const listeners: Listener[] = [];
    const send = (listener: Listener | undefined, transcript: string, isFinal: boolean) =>
      listener?.onresult?.({ results: [{ isFinal, 0: { transcript } }] });
    class Recognition implements Listener {
      onresult: Listener["onresult"] = null;
      onerror: Listener["onerror"] = null;
      onaudiostart: Listener["onaudiostart"] = null;
      start() {
        listeners.push(this);
        setTimeout(() => this.onaudiostart?.());
      }
      stop() {}
      abort() {}
    }
    class Utterance {
      lang = "";
      voice: unknown = null;
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(readonly text: string) {}
    }
    const said: string[] = [];
    const cut: string[] = [];
    let current: Utterance | null = null;
    const synthesis = {
      getVoices: () => [{ lang: "ko-KR", name: "ko", localService: true }],
      addEventListener: () => {},
      removeEventListener: () => {},
      cancel: () => {
        if (current) cut.push(current.text);
        current = null;
      },
      speak: (utterance: Utterance) => {
        said.push(utterance.text);
        current = utterance;
        setTimeout(() => {
          if (current === utterance) utterance.onstart?.();
        });
      },
    };
    Object.defineProperty(window, "speechSynthesis", { value: synthesis, configurable: true });
    Object.assign(window, {
      SpeechRecognition: Recognition,
      webkitSpeechRecognition: Recognition,
      SpeechSynthesisUtterance: Utterance,
      qaVoice: {
        result: (text: string, final: boolean) => send(listeners.at(-1), text, final),
        late: (text: string) => send(listeners[0], text, true),
        fail: (error: string) => listeners.at(-1)?.onerror?.({ error }),
        said,
        cut,
      },
    });
  });
}

type Row = { id: number; role: string; content: string; created_at: string };

function addTurn(rows: Row[], question: string, answer = ANSWER) {
  for (const [role, content] of [
    ["user", question],
    ["assistant", answer],
  ])
    rows.push({ id: rows.length + 1, role, content, created_at: new Date().toISOString() });
}

/** PC 상담 화면을 손님으로 엽니다. 상담 서버로 간 글을 돌려줍니다. */
async function openPc(page: Page) {
  const asked: string[] = [];
  const messages: Row[] = [];
  await page.route("**/api/pc-consult/sessions**", async (route) => {
    const path = new URL(route.request().url()).pathname.split("/").at(-1);
    if (path === "sessions") return route.fulfill({ json: { session_id: "qa-voice" } });
    if (path === "stream")
      return route.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
    // 배포 사이트와 같이 서버 음성은 꺼 둡니다.
    if (path === "speech")
      return route.fulfill({ json: { enabled: false, dictionary: [], transcription: false } });
    if (path !== "messages") return route.abort();
    const body = route.request().postDataJSON();
    if (!body) return route.fulfill({ json: messages });
    asked.push(body.text);
    addTurn(messages, body.text);
    return route.fulfill({ json: { text: ANSWER, sources: [], messages } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
  return asked;
}

interface FurnitureVoice {
  /** GET /speech 의 답. 기본은 모두 꺼짐입니다. */
  status?: { enabled?: boolean; dictionary?: object[]; transcription?: boolean };
  /** 답 문장의 합성 결과. 200 이 아니면 그 상태를 돌려줍니다. 고정 문장("네, 잠시만요.")은 늘 소리를 줍니다. */
  speech?: number;
  transcription?: string;
  check?: (text: string) => object;
}

/** 가구 상담의 음성 주소를 대신합니다. 받은 요청을 순서대로 돌려줍니다. */
async function fakeFurnitureVoice(page: Page, voice: FurnitureVoice, answer: string) {
  const calls: { path: string; text?: string; type?: string }[] = [];
  await page.route("**/api/interior-consult/voice/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.split("/").at(-1)!;
    if (request.method() === "GET")
      return route.fulfill({
        json: { enabled: false, dictionary: [], transcription: false, ...voice.status },
      });
    // 서버와 같이 확인 헤더가 없는 쓰기 요청은 거절합니다.
    if (request.headers()["x-buildwise-customer-request"] !== "1")
      return route.fulfill({ status: 403, json: { detail: "확인 헤더가 없습니다." } });
    if (path === "transcription") {
      calls.push({ path, type: request.headers()["content-type"] });
      return route.fulfill({ json: { text: voice.transcription } });
    }
    const { text } = request.postDataJSON() as { text: string };
    calls.push({ path, text });
    if (path === "transcript-check")
      return route.fulfill({ json: voice.check?.(text) ?? { text, confirm: null, mentions: [] } });
    if (path !== "speech") return route.abort();
    if (voice.speech && voice.speech !== 200 && answer.includes(text))
      return route.fulfill({ status: voice.speech, json: { detail: "읽지 못했습니다." } });
    return route.fulfill({ contentType: "audio/wav", body: sineWav(0.6) });
  });
  return calls;
}

/** 가구 상담 화면을 로그인한 고객으로 엽니다. 예시 상품 화면은 답을 하지 않아 읽기를 볼 수 없습니다. */
async function openLoggedInFurniture(page: Page, voice: FurnitureVoice = {}, answer = ANSWER) {
  const calls = await fakeFurnitureVoice(page, voice, answer);
  const asked: string[] = [];
  const messages: Row[] = [];
  await page.route("**/api/customers/interior/session", (route) =>
    route.fulfill({
      json: { login_id: "qa-voice", company_id: 12, company_name: "시험 가구점" },
    }),
  );
  await page.route("**/api/interior-consult/sessions/*/messages", (route) =>
    route.fulfill({ json: { messages } }),
  );
  await page.route("**/api/interior-consult/messages", (route) => {
    const { question } = route.request().postDataJSON();
    asked.push(question);
    addTurn(messages, question, answer);
    return route.fulfill({
      json: {
        kind: "policy",
        text: answer,
        sources: [],
        memory: { requirements: {}, basket: {} },
      },
    });
  });
  await page.goto("/?storefront=interior#workspace");
  await expect(page.getByTestId("room-width")).toBeVisible();
  return { asked, calls };
}

const openFurniture = async (page: Page) => (await openLoggedInFurniture(page)).asked;

const mic = (page: Page) => page.getByTestId("voice-mic");
const status = (page: Page) => page.getByTestId("voice-status");
const customerLines = (page: Page, text: string) =>
  page.getByTestId("chat-user").filter({ hasText: text });

async function startListening(page: Page) {
  await mic(page).click();
  await expect(status(page)).toHaveText("듣는 중");
}

/** 음성 답을 켜고 물어, 답의 첫 문장을 읽는 중까지 갑니다. */
async function untilReading(page: Page, question: string) {
  const reply = page.getByTestId("voice-reply");
  if ((await reply.getAttribute("aria-pressed")) !== "true") await reply.click();
  await startListening(page);
  await page.evaluate((text) => window.qaVoice.result(text, true), question);
  await expect(page.getByTestId("voice-reading-mark")).toHaveText("읽는 중");
  await expect(status(page)).toHaveText("말하는 중");
}

/** 읽던 문장이 끊겼고 그 뒤로 새로 읽지 않는지 봅니다. */
async function expectSilence(page: Page) {
  await expect(page.getByTestId("voice-stop")).toHaveCount(0);
  await expect(page.getByTestId("voice-reading-mark")).toHaveCount(0);
  const said = await page.evaluate(() => [...window.qaVoice.said]);
  expect(await page.evaluate(() => window.qaVoice.cut.at(-1))).toBe(said.at(-1));
  await page.waitForTimeout(1500);
  expect(await page.evaluate(() => window.qaVoice.said)).toEqual(said);
}

const SCREENS = [
  { name: "PC", open: openPc, question: "주문하면 언제부터 준비해요" },
  { name: "가구", open: openFurniture, question: "주문하면 언제 받을 수 있어요" },
];

for (const { name, open, question } of SCREENS) {
  test.describe(`${name} 상담 화면, 마이크를 허용한 고객`, () => {
    test.use({ permissions: ["microphone"] });

    test("162, 163 마이크를 켜면 듣는 중이 되고, 끄면 마이크 켜기 단추로 바뀐다", async ({
      page,
    }) => {
      await fakeVoice(page);
      await open(page);
      await startListening(page);
      await expect(mic(page)).toHaveText("마이크 끄기");

      await mic(page).click();
      await expect(mic(page)).toHaveText("마이크 켜기");
      await expect(mic(page)).toHaveAttribute("aria-pressed", "false");
      await expect(status(page)).not.toHaveText("듣는 중");
    });

    test("164, 165 말하는 동안 받아쓴 글이 기록에 보이고, 말을 마치면 고객 말로 남는다", async ({
      page,
    }) => {
      await fakeVoice(page);
      await open(page);
      await startListening(page);

      await page.evaluate((text) => window.qaVoice.result(text, false), SPOKEN);
      const draft = page.getByTestId("voice-transcript");
      await expect(draft).toContainText("받아쓰는 중");
      await expect(draft).toContainText(SPOKEN);
      await expect(customerLines(page, SPOKEN)).toHaveCount(0);

      await page.evaluate((text) => window.qaVoice.result(text, true), SPOKEN);
      await expect(customerLines(page, SPOKEN)).toHaveCount(1);
      await expect(draft).toHaveCount(0);
    });

    test("166, 167 답을 읽는 중으로 보이고, 그만 읽기를 누르면 읽기가 멈춘다", async ({ page }) => {
      await fakeVoice(page);
      await open(page);
      await untilReading(page, question);

      await page.getByTestId("voice-stop").click();
      await expectSilence(page);
    });

    test("412 음성 인식 오류로 꺼진 마이크를 다시 켜면 듣는 중으로 돌아온다", async ({ page }) => {
      await fakeVoice(page);
      await open(page);
      await startListening(page);

      await page.evaluate(() => window.qaVoice.fail("audio-capture"));
      const notice = page.getByText("사용할 수 있는 마이크를 찾지 못했습니다.").first();
      await expect(notice).toBeVisible();
      await expect(mic(page)).toHaveAttribute("aria-pressed", "false");

      await startListening(page);
      await expect(notice).toHaveCount(0);
    });

    test("414 읽는 중에 음성 답을 끄면 읽기가 멈춘다", async ({ page }) => {
      await fakeVoice(page);
      await open(page);
      await untilReading(page, question);

      const reply = page.getByTestId("voice-reply");
      await reply.click();
      await expect(reply).toHaveAttribute("aria-pressed", "false");
      await expectSilence(page);
    });

    test("415 같은 확정 결과가 두 번 와도 고객 말은 한 번만 남고 한 번만 보낸다", async ({
      page,
    }) => {
      await fakeVoice(page);
      const asked = await open(page);
      await startListening(page);

      await page.evaluate((text) => {
        window.qaVoice.result(text, true);
        window.qaVoice.result(text, true);
      }, question);
      await expect.poll(() => asked).toEqual([question]);
      // 보낸 뒤에 앞 인식기가 같은 결과를 한 번 더 보내는 경우입니다.
      await page.evaluate((text) => window.qaVoice.late(text), question);
      await page.waitForTimeout(2500);
      await expect(customerLines(page, question)).toHaveCount(1);
      expect(asked).toEqual([question]);
    });

    test("이슈 206 누르고 말하는 중에 마이크를 켜면 마이크만 켜져 있다", async ({ page }) => {
      await fakeVoice(page);
      await open(page);
      const talk = page.getByTestId("voice-talk");
      await talk.click();
      await expect(talk).toHaveText("보내기");

      await startListening(page);
      await expect(mic(page)).toHaveAttribute("aria-pressed", "true");
      await expect(talk).toHaveText("누르고 말하기");
      await expect(talk).toHaveAttribute("aria-pressed", "false");
    });
  });

  test(`${name} 상담 화면, 171 마이크 권한을 막아 두면 마이크를 켤 때 허용 방법을 안내한다`, async ({
    page,
    context,
  }) => {
    // 다른 권한만 허용하면 Chrome 이 마이크를 거절 상태로 둡니다. 받아쓰기는 흉내 내지 않습니다.
    await context.grantPermissions(["geolocation"]);
    await open(page);
    const permission = await page.evaluate(async () => {
      const state = await navigator.permissions.query({ name: "microphone" as PermissionName });
      return state.state;
    });
    expect(permission).toBe("denied");

    await mic(page).click();
    await expect(
      page.getByText("마이크 또는 음성 인식 권한이 허용되지 않았습니다.").first(),
    ).toBeVisible();
    await expect(mic(page)).toHaveAttribute("aria-pressed", "false");
    await expect(status(page)).not.toHaveText("듣는 중");
  });
}

test.describe("로그인한 가구 상담의 서버 음성", () => {
  test.use({ permissions: ["microphone"] });

  /** 음성 답을 켜고 말로 묻습니다. */
  async function askAloud(page: Page, question: string) {
    const reply = page.getByTestId("voice-reply");
    if ((await reply.getAttribute("aria-pressed")) !== "true") await reply.click();
    await startListening(page);
    await page.evaluate((text) => window.qaVoice.result(text, true), question);
  }

  const browserSaid = (page: Page) => page.evaluate(() => window.qaVoice.said);

  test("답을 서버 음성으로 읽고, 시리즈 이름은 한글로 바꿔 보낸다", async ({ page }) => {
    await fakeVoice(page);
    const { asked, calls } = await openLoggedInFurniture(
      page,
      { status: { enabled: true, dictionary: [{ text: "MALM", spoken: "말름" }] } },
      "MALM 침대는 폭이 160cm예요.",
    );
    await askAloud(page, "침대 하나 골라 줘");
    await expect
      .poll(() => calls.filter((call) => call.path === "speech").map((call) => call.text))
      .toContain("말름 침대는 폭이 백육십 센티예요.");
    expect(asked).toEqual(["침대 하나 골라 줘"]);
    await expect(page.getByTestId("chat-assistant").last()).toContainText("MALM 침대");
    // 다 읽고 다시 듣습니다. 그동안 브라우저 음성은 한 번도 쓰지 않습니다.
    await expect(status(page)).toHaveText("듣는 중");
    expect(await browserSaid(page)).toEqual([]);
  });

  for (const [reason, code] of [
    ["합성 실패", 503],
    ["한도 초과", 429],
    ["로그인 만료", 401],
  ] as const)
    test(`${reason}(${code})면 그 문장을 브라우저가 읽는다`, async ({ page }) => {
      await fakeVoice(page);
      await openLoggedInFurniture(page, { status: { enabled: true }, speech: code });
      await askAloud(page, "주문하면 언제 받을 수 있어요");
      await expect.poll(() => browserSaid(page)).toEqual([ANSWER.split(". ")[0] + "."]);
      await expect(page.getByTestId("voice-reading-mark")).toHaveText("읽는 중");
    });

  // 배포 서버에서 서버 음성 설정을 켜기 전이 이 상태입니다. 확인과 읽기 사전은 설정과 상관없이 씁니다.
  test("서버 음성이 꺼져 있어도 말로 한 치수가 방 크기로 들어가고, 답은 브라우저가 한글 이름으로 읽는다", async ({
    page,
  }) => {
    await fakeVoice(page);
    const { asked, calls } = await openLoggedInFurniture(
      page,
      {
        status: { dictionary: [{ text: "MALM", spoken: "말름" }] },
        check: () => ({ text: "방은 가로 3.2m 세로 4m예요", confirm: null, mentions: [] }),
      },
      "MALM 침대는 폭이 160cm예요.",
    );
    await askAloud(page, "방은 가로 삼 미터 이십 세로 사 미터예요");
    await expect.poll(() => asked).toEqual(["방은 가로 3.2m 세로 4m예요"]);
    await expect(page.getByTestId("room-width")).toHaveValue("320");
    await expect.poll(() => browserSaid(page)).toEqual(["말름 침대는 폭이 백육십 센티예요."]);
    expect(calls.map((call) => call.path)).toEqual(["transcript-check"]);
  });

  test("누르고 말한 소리는 서버가 받아쓰고, 확인을 거쳐 보낸다", async ({ page }) => {
    const words = "주문하면 언제 받을 수 있어요";
    await fakeVoice(page);
    const { asked, calls } = await openLoggedInFurniture(page, {
      status: { transcription: true },
      transcription: words,
    });
    const talk = page.getByTestId("voice-talk");
    await talk.click();
    await expect(talk).toHaveText("보내기");
    await page.waitForTimeout(1200);
    await talk.click();
    await expect.poll(() => asked).toEqual([words]);
    expect(calls.map((call) => call.path)).toEqual(["transcription", "transcript-check"]);
    expect(calls[0].type).toMatch(/^audio\//);
  });

  test("헷갈리는 시리즈 이름은 보내기 전에 묻고, 고른 이름으로 보낸다", async ({ page }) => {
    await fakeVoice(page);
    const { asked } = await openLoggedInFurniture(page, {
      check: (text) => ({
        text,
        confirm: {
          heard: "팩스",
          question: "PAX 말씀이신가요?",
          options: [{ label: "PAX", text: "PAX 옷장 있어요" }],
        },
        mentions: [],
      }),
    });
    await startListening(page);
    await page.evaluate(() => window.qaVoice.result("팩스 옷장 있어요", true));
    await expect(page.getByTestId("voice-confirm")).toContainText("PAX 말씀이신가요?");
    expect(asked).toEqual([]);

    await page.getByTestId("voice-confirm-option").click();
    await expect.poll(() => asked).toEqual(["PAX 옷장 있어요"]);
  });

  test("로그인 상태를 확인하지 못한 동안에는 한 말을 음성 주소로도 보내지 않는다", async ({
    page,
  }) => {
    await fakeVoice(page);
    const { asked, calls } = await openLoggedInFurniture(page, { status: { enabled: true } });
    await startListening(page);
    await page.route("**/api/customers/interior/session", (route) =>
      route.fulfill({ status: 503, json: {} }),
    );
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page.getByText("로그인 상태를 확인할 수 없습니다.")).toBeVisible();
    const before = calls.length;
    await page.evaluate(() => window.qaVoice.result("침대 하나 골라 줘", true));
    await expect(
      page.getByText("대화를 저장하지 못했습니다. 다시 보내 주세요.").first(),
    ).toBeVisible();
    expect(asked).toEqual([]);
    expect(calls.slice(before)).toEqual([]);
  });

  test("예시 상품 화면은 음성 주소를 부르지 않는다", async ({ page }) => {
    await fakeVoice(page);
    const voiceCalls: string[] = [];
    page.on("request", (request) => {
      const { pathname } = new URL(request.url());
      if (/\/(speech|transcription|transcript-(check|correction))$/.test(pathname))
        voiceCalls.push(pathname);
    });
    await page.goto("/?storefront=interior&example#workspace");
    await expect(page.getByTestId("room-width")).toBeVisible();
    await askAloud(page, "침대 하나 골라 줘");
    // 말을 화면이 받은 뒤에는 상태 조회와 상품 이름 확인이 있었다면 이미 나갔습니다. 이 화면은 답을 하지 않습니다.
    await expect(customerLines(page, "침대 하나 골라 줘")).toHaveCount(1);
    expect(voiceCalls).toEqual([]);
  });
});
