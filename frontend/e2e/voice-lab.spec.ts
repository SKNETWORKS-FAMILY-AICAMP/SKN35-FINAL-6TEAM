import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import { sineWav } from "./sineWav";

/**
 * 음성 엔진 실험 화면(개발 서버 전용 ?voice-lab)에서 가짜 받아쓰기·읽기·감지기로 흐름을 확인합니다.
 * 백엔드가 필요 없고, 마이크나 스피커도 쓰지 않습니다.
 */

// 창 없는 Chrome 도 소리를 스피커로 냅니다. 시험 소리가 사람 귀에 나가지 않게 끕니다(재생 시간 계측은 그대로).
test.use({ launchOptions: { args: ["--mute-audio"] } });

/** 긴 실험 답(4문장)은 말하기용 다듬기로 앞 두 문장과 화면 안내 한 문장만 읽습니다. */
const LONG_SENTENCES = 3;
/** 서버 음성은 첫 문장 뒤를 이어서 한 번에 만듭니다. 위 세 문장이 두 덩어리가 됩니다. */
const LONG_PIECES = 2;
const MORE_ON_SCREEN = "자세한 내용은 화면에 적어 드렸어요.";
/** useVoiceConsultation 의 ACKS 와 같은 문장들. */
const ACK_PATTERN = /^(네, 잠시만요|네, 확인할게요|네, 알겠어요|좋아요, 잠시만요)\.$/;

declare global {
  interface Window {
    __voiceLab?: {
      say: (text: string) => boolean;
      /** 말소리 신호만 보냅니다(받아쓴 글은 아직 없음). */
      talk: () => boolean;
      interim: (text: string) => boolean;
      userSpeaks: () => boolean;
      voice: (speaking: boolean) => boolean;
      finished: () => number;
      keepInterimOnFinish: (value: boolean) => void;
      speaking: () => boolean;
      setLatency: (ms: number) => void;
      setLength: (length: "short" | "long" | "ask") => void;
      setLock: (on: boolean) => void;
      readings: () => { server: number; browser: number; fallback: number; fetchMs: number[] }[];
      activity: () => {
        startedAt: number | null;
        events: { speaking: boolean; at: number }[];
        ducks: { on: boolean; at: number }[];
      };
      ambient: (ms: number) => Promise<{
        seconds: number;
        floorDb: number | null;
        medianDb: number | null;
        p90Db: number | null;
        thresholdDb: number | null;
        starts: number;
        speechMs: number;
      } | null>;
      duck: (on: boolean) => boolean;
      ducks: () => { on: boolean; count: number };
      ambientTalk: () => boolean;
      learned: () => number;
    };
  }
}

async function open(page: Page, latencyMs: number, extra = "") {
  await page.goto(`/?voice-lab&fake-speech${extra}`);
  await expect(page.getByRole("heading", { name: "음성 엔진 실험실" })).toBeVisible();
  await page.waitForFunction(() => window.__voiceLab !== undefined);
  await page.evaluate((ms) => window.__voiceLab?.setLatency(ms), latencyMs);
  await page.getByTestId("voice-reply").click();
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
}

async function say(page: Page, text: string) {
  expect(await page.evaluate((value) => window.__voiceLab?.say(value) ?? false, text)).toBe(true);
}

const spoken = (page: Page) => page.getByTestId("voice-lab-spoken").locator("li");

/** 읽기가 끝나 다시 들을 때 말합니다(읽는 동안에는 받아쓰기를 쉬어 say 가 false). */
async function sayWhenHeard(page: Page, text: string) {
  await expect
    .poll(() => page.evaluate((value) => window.__voiceLab?.say(value) ?? false, text), {
      timeout: 5000,
      intervals: [50],
    })
    .toBe(true);
}

/** 기다리며 들을 때 말소리 신호만 보냅니다(말을 막 시작해 받아쓴 글은 아직 없음). */
async function talkWhenHeard(page: Page) {
  await expect
    .poll(() => page.evaluate(() => window.__voiceLab?.talk() ?? false), {
      timeout: 5000,
      intervals: [50],
    })
    .toBe(true);
}

/** 기다리며 들을 때 받아쓰는 중인 글(확정 전)만 보냅니다. 말 끝은 say 로 냅니다. */
async function interimWhenHeard(page: Page, text: string) {
  await expect
    .poll(() => page.evaluate((value) => window.__voiceLab?.interim(value) ?? false, text), {
      timeout: 5000,
      intervals: [50],
    })
    .toBe(true);
}

/** 소리가 나는 동안을 페이지 안에서 기다렸다가 바로 끼어듭니다(왕복 지연으로 짧은 반응을 놓치지 않게). */
async function interruptWhileSpeaking(page: Page) {
  const interrupted = await page.evaluate(
    () =>
      new Promise<boolean>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) resolve(lab.userSpeaks());
          else if (Date.now() - started > 5000) resolve(false);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(interrupted).toBe(true);
}

test("늦은 답에는 즉시 반응을 먼저 읽고, 답은 문장 순서대로 읽는다", async ({ page }) => {
  await open(page, 2000);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  // 즉시 반응을 읽는 동안에도 답은 아직 오지 않았으니 '답변 준비 중'입니다.
  await expect(page.getByTestId("voice-status")).toHaveText("답변 준비 중");
  await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).nth(1)).toContainText("실험용 답입니다.");
  await expect(spoken(page).last()).toContainText(MORE_ON_SCREEN);
  await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(0);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  const firstAudio = page.locator('[data-interval="firstAudio"] td').first();
  await expect(firstAudio).toHaveText("1");
});

test("빠른 답에는 즉시 반응 없이 바로 답을 읽는다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toContainText("실험용 답입니다.", { timeout: 3000 });
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
});

test("답을 읽는 중에 말하면 읽기를 멈추고 다시 듣는다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await interruptWhileSpeaking(page);
  // 말소리로 끊었다는 것을 보이고, 마이크는 그대로 듣습니다.
  await expect(page.getByTestId("voice-status")).toHaveText("끼어들기 감지");
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await page.waitForTimeout(1500);
  await expect(spoken(page)).toHaveCount(1);
  // 끊긴 답도 대화 기록에는 그대로 남습니다.
  await expect(page.locator("#conversation")).toContainText("판매가를 확인해 주세요.");
});

test("끼어들기 스위치를 끄면 읽는 중에 말소리가 나도 끝까지 읽는다", async ({ page }) => {
  await open(page, 100);
  const toggle = page.getByTestId("voice-barge-in");
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await say(page, "그래픽카드 추천해 주세요");
  // 스위치를 끄면 감지기를 멈춰서, 읽는 동안 말소리 신호를 보내도 받을 곳이 없습니다.
  const heardBySomeone = await page.evaluate(
    () =>
      new Promise<boolean>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) resolve(lab.userSpeaks());
          else if (Date.now() - started > 5000) resolve(true);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(heardBySomeone).toBe(false);
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(0);
});

test("기본 끼어들기(A)는 읽는 동안 받아쓰기를 쉬고 소리를 줄이지 않으며, 멈춘 시각을 기록에 남긴다", async ({
  page,
}) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<{ heard: boolean; duck: boolean } | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) resolve({ heard: lab.say("잠깐만요"), duck: lab.duck(true) });
          else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toEqual({ heard: false, duck: false });
  await interruptWhileSpeaking(page);
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await expect(page.getByTestId("voice-timing")).toContainText("끼어듦 멈춤");
  const parsed = await exportTimings(page);
  expect(parsed.meta).toMatchObject({ barge: "a" });
  expect(parsed.turns[0].barge).toEqual({ trigger: "voice", ducked: false, carried: 0 });
  expect(parsed.turns[0].marks).toHaveProperty("bargeVoice");
  expect(parsed.turns[0].marks).toHaveProperty("bargeStop");
});

test("끼어들기 B 는 사람 소리에 읽는 소리를 줄이고, 다른 말이 들리면 멈춰 그 말을 첫머리부터 보낸다", async ({
  page,
}) => {
  await open(page, 100, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<{ duck: boolean; on: boolean; heard: boolean } | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) {
            const duck = lab.duck(true);
            const on = lab.ducks().on;
            resolve({ duck, on, heard: lab.say("잠깐만요 예산 바꿀게요") });
          } else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toEqual({ duck: true, on: true, heard: true });
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  expect(await page.evaluate(() => window.__voiceLab?.ducks())).toEqual({ on: false, count: 1 });
  // 끼어든 말을 새로 켠 받아쓰기가 아니라 읽는 동안 듣던 받아쓰기에서 이어받아, 첫머리부터 보냅니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 6000 });
  await expect(page.getByTestId("chat-user").last()).toHaveText(/잠깐만요 예산 바꿀게요/);
  const parsed = await exportTimings(page);
  expect(parsed.meta).toMatchObject({ barge: "b" });
  expect(parsed.turns[0].barge).toEqual({ trigger: "text", ducked: true, carried: 10 });
  expect(parsed.turns[0].marks).toHaveProperty("duck");
});

test("끼어들기 B 는 읽는 문장(스피커 소리)만 들리면 소리를 줄였다가 되돌리고 끝까지 읽는다", async ({
  page,
}) => {
  await open(page, 100, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<boolean | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) {
            lab.duck(true);
            // 지금 읽는 첫 문장이 스피커로 되돌아와 받아쓰인 것입니다.
            const heard = lab.say("실험용 답입니다");
            lab.duck(false);
            resolve(heard && !lab.ducks().on);
          } else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toBe(true);
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(0);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  // 스피커 소리는 다음 말에 붙지 않습니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("끼어들기 B 는 사람 소리가 이어지면 멈추고, 그 전에 엿들은 말을 이어받는다", async ({
  page,
}) => {
  await open(page, 100, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<boolean | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) {
            // 소리를 줄이기 전에 들은 말은 그것만으로 멈추지 않습니다. 감지기가 400ms 를 채우면 멈춥니다.
            const heard = lab.say("예산 바꿀게요");
            const still = lab.speaking();
            resolve(heard && still && lab.userSpeaks());
          } else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toBe(true);
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 6000 });
  await expect(page.getByTestId("chat-user").last()).toHaveText(/예산 바꿀게요/);
  const parsed = await exportTimings(page);
  expect(parsed.turns[0].barge).toEqual({ trigger: "voice", ducked: false, carried: 6 });
});

test("끼어들기 B 는 즉시 반응('네, 잠시만요')을 읽는 중에 끼어든 말에서 읽던 소리를 걷어 낸다", async ({
  page,
}) => {
  await open(page, 2500, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<boolean | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          const ack = document.querySelector('[data-testid="voice-lab-spoken"] li')?.textContent;
          if (lab?.speaking() && ack) {
            lab.duck(true);
            // 스피커로 나간 즉시 반응이 먼저 받아쓰이고, 고객 말이 그 뒤에 붙습니다.
            const echo = ack.replace(/[,.]/g, "");
            resolve(lab.say(`${echo} 그거 말고 게이밍용으로`));
          } else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toBe(true);
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 8000 });
  // 읽던 즉시 반응('네, …')은 걷히고 고객 말만 다음 턴이 됩니다.
  await expect(page.getByTestId("chat-user").last().locator(".transcript-content")).toHaveText(
    "그거 말고 게이밍용으로",
  );
});

test("끼어들기 B 는 소리를 줄이기 조금 전에 들은 다른 말로도 바로 멈춘다", async ({ page }) => {
  await open(page, 100, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  const during = await page.evaluate(
    () =>
      new Promise<boolean | null>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) {
            const heard = lab.say("아니요 그거 말고요");
            resolve(heard && lab.duck(true));
          } else if (Date.now() - started > 5000) resolve(null);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(during).toBe(true);
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await expect(page.getByTestId("chat-user").last()).toHaveText(/아니요 그거 말고요/, {
    timeout: 6000,
  });
  const parsed = await exportTimings(page);
  expect(parsed.turns[0].barge).toMatchObject({ trigger: "text", ducked: true });
});

test("실제 말 끝 측정(voice-debug)은 끼어들기를 꺼도 목소리 끝 시각을 남기고, 읽기는 끝까지 한다", async ({
  page,
}) => {
  await open(page, 100, "&voice-debug");
  const toggle = page.getByTestId("voice-barge-in");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  // 감지기가 말소리(시작과 0.3초 뒤 끝)를 알린 뒤 받아쓴 글이 들어옵니다.
  expect(await page.evaluate(() => window.__voiceLab?.userSpeaks() ?? false)).toBe(true);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(0);
  await expect(page.getByTestId("voice-timing-checks")).toContainText("실제 말 끝을 잰 턴 1");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("voice-timing-export").click(),
  ]);
  const parsed = JSON.parse(await readFile((await download.path()) as string, "utf-8"));
  expect(parsed.voiceChecks.measured).toBe(1);
  const { voiceEnd, endpoint } = parsed.turns[0].marks;
  expect(voiceEnd).toBeLessThanOrEqual(endpoint);
});

/** 가짜 감지기로 목소리 시작이나 끝 신호 하나를 보냅니다. */
async function voice(page: Page, speaking: boolean) {
  expect(await page.evaluate((value) => window.__voiceLab?.voice(value) ?? false, speaking)).toBe(
    true,
  );
}

async function interim(page: Page, text: string) {
  expect(await page.evaluate((value) => window.__voiceLab?.interim(value) ?? false, text)).toBe(
    true,
  );
}

const finished = (page: Page) => page.evaluate(() => window.__voiceLab?.finished() ?? -1);

async function exportTimings(page: Page) {
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("voice-timing-export").click(),
  ]);
  return JSON.parse(await readFile((await download.path()) as string, "utf-8"));
}

test("말 끝 판정 B4(eot=b)는 확정 전 글도 목소리 끝에서 일찍 확정해 보낸다", async ({ page }) => {
  await open(page, 200, "&eot=b&voice-debug");
  await voice(page, true);
  await interim(page, "그래픽카드 추천해 주세요");
  await voice(page, false);
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 3000 });
  await expect(page.getByTestId("chat-user").first()).toContainText("그래픽카드 추천해 주세요");
  expect(await finished(page)).toBe(1);
  await expect(page.getByTestId("voice-timing-checks")).toContainText("일찍 확정 1");
  const parsed = await exportTimings(page);
  expect(parsed.meta.eot).toBe("b");
  expect(parsed.voiceChecks).toMatchObject({ measured: 1, flushed: 1, flushStall: 0 });
  const [turn] = parsed.turns;
  expect(turn).toMatchObject({
    endpointRule: "final",
    flush: { trigger: "voice", interim: false },
  });
  expect(turn.marks.voiceEnd).toBeLessThanOrEqual(turn.marks.flush);
  expect(turn.marks.flush).toBeLessThanOrEqual(turn.marks.endpoint);
});

test("말 끝 판정 B4 는 이어질 조짐이면 일찍 확정하지 않고 확정 결과를 기다린다", async ({
  page,
}) => {
  await open(page, 200, "&eot=b");
  await voice(page, true);
  await interim(page, "노트북을");
  await voice(page, false);
  await page.waitForTimeout(1800);
  expect(await finished(page)).toBe(0);
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  await say(page, "노트북을 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 3000 });
});

test("말 끝 판정 B4 는 소리가 이어져도 받아쓴 글이 멈추면 상한에서 판정한다(주변 소리)", async ({
  page,
}) => {
  await open(page, 200, "&eot=b&voice-debug");
  await voice(page, true);
  await interim(page, "그래픽카드 추천해 주세요");
  // 목소리 끝 신호가 오지 않습니다(주변 말소리가 이어지는 경우).
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 4000 });
  const parsed = await exportTimings(page);
  expect(parsed.turns[0].flush).toEqual({ trigger: "stall", interim: false });
});

test("기본 판정(A)은 감지기의 목소리 끝으로 받아쓰기를 일찍 확정하지 않는다", async ({ page }) => {
  await open(page, 200, "&voice-debug");
  await voice(page, true);
  await interim(page, "그래픽카드 추천해 주세요");
  await voice(page, false);
  await page.waitForTimeout(1500);
  expect(await finished(page)).toBe(0);
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  // 확정 결과가 오면 지금까지처럼 규칙 대기 뒤에 보내고, 일찍 확정 기록은 남지 않습니다.
  await say(page, "그래픽카드 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 3000 });
  const parsed = await exportTimings(page);
  expect(parsed.meta.eot).toBe("a");
  expect(parsed.turns[0].flush).toBeNull();
  expect(parsed.turns[0].marks.flush).toBeUndefined();
});

test("말 끝 판정 B4 는 브라우저가 확정하지 못한 잠정 글도 끝 신호에서 보내고 기록에 적는다", async ({
  page,
}) => {
  await open(page, 200, "&eot=b&voice-debug");
  await page.evaluate(() => window.__voiceLab?.keepInterimOnFinish(true));
  await voice(page, true);
  await interim(page, "그래픽카드 추천해 주세요");
  await voice(page, false);
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 3000 });
  await expect(page.getByTestId("chat-user").first()).toContainText("그래픽카드 추천해 주세요");
  await expect(page.getByTestId("voice-timing-checks")).toContainText("잠정 글 1");
  const parsed = await exportTimings(page);
  expect(parsed.turns[0].flush).toEqual({ trigger: "voice", interim: true });
});

test("말 끝 판정 B4 는 답을 기다리며 듣는 말은 일찍 확정하지 않는다", async ({ page }) => {
  await open(page, 3000, "&eot=b");
  await say(page, "그래픽카드 추천해 주세요");
  await expect(page.locator(".chat-pending")).toContainText("그래픽카드 추천해 주세요", {
    timeout: 3000,
  });
  await voice(page, true);
  await interimWhenHeard(page, "메모리는 얼마나 필요해요");
  await voice(page, false);
  await page.waitForTimeout(1200);
  expect(await finished(page)).toBe(0);
});

test("말 끝 판정 B4 로 일찍 확정한 말도 보내기 전에 상품 이름을 확인하고, 확인 질문의 짧은 답도 받는다", async ({
  page,
}) => {
  await open(page, 1000, "&fake-check&eot=b");
  const sent = page.getByTestId("chat-user");
  await voice(page, true);
  await interim(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await voice(page, false);
  const card = page.getByTestId("voice-confirm");
  await expect(card).toContainText("RTX 5080 Ti 제품은 찾지 못했어요", { timeout: 4000 });
  expect(await finished(page)).toBe(1);
  await expect(sent).toHaveCount(0);
  await expect(spoken(page).last()).toContainText("어느 쪽인가요", { timeout: 5000 });
  // 확인 질문을 다 읽고 다시 들을 때 답합니다(읽는 중에 소리를 내면 끼어들기가 됩니다).
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await voice(page, true);
  await interimWhenHeard(page, "두 번째 거요");
  await voice(page, false);
  await expect(sent.last()).toContainText("RTX 5070 Ti 가격 알려 주세요", { timeout: 4000 });
  expect(await finished(page)).toBe(2);
});

test("말 끝 판정 B4 는 상담원이 물은 뒤의 짧은 답을 가장 짧게 기다려 보낸다", async ({ page }) => {
  await open(page, 100, "&eot=b&voice-debug");
  await page.evaluate(() => window.__voiceLab?.setLength("ask"));
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).last()).toContainText("견적을 만들까요", { timeout: 5000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await voice(page, true);
  await interimWhenHeard(page, "네");
  await voice(page, false);
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 3000 });
  const parsed = await exportTimings(page);
  expect(parsed.turns.find((turn: { flush: unknown }) => turn.flush)).toMatchObject({
    endpointRule: "answer",
    flush: { trigger: "voice", interim: false },
  });
});

test("말 끝 판정 B4 는 끼어들기로 받은 말의 끝으로는 일찍 확정한다", async ({ page }) => {
  await open(page, 100, "&eot=b");
  await say(page, "그래픽카드 추천해 주세요");
  // 읽는 중에 말을 시작합니다(실험 화면은 끼어들기 스위치가 켜진 채로 열립니다).
  const started = await page.evaluate(
    () =>
      new Promise<boolean>((resolve) => {
        const begun = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) resolve(lab.voice(true));
          else if (Date.now() - begun > 5000) resolve(false);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(started).toBe(true);
  await interimWhenHeard(page, "노트북도 보여 주세요");
  await voice(page, false);
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 4000 });
  expect(await finished(page)).toBe(1);
});

test("말 끝 판정 B4 는 상담원이 읽는 중에 시작된 소리의 끝으로는 일찍 확정하지 않는다", async ({
  page,
}) => {
  await open(page, 100, "&eot=b");
  const toggle = page.getByTestId("voice-barge-in");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await say(page, "그래픽카드 추천해 주세요");
  // 읽는 동안 소리가 시작됩니다. 끼어들기를 꺼 두었으니 스피커 소리일 수 있습니다.
  const started = await page.evaluate(
    () =>
      new Promise<boolean>((resolve) => {
        const begun = Date.now();
        const tick = () => {
          const lab = window.__voiceLab;
          if (lab?.speaking()) resolve(lab.voice(true));
          else if (Date.now() - begun > 5000) resolve(false);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(started).toBe(true);
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  await interim(page, "노트북도 보여 주세요");
  await voice(page, false);
  await page.waitForTimeout(1500);
  expect(await finished(page)).toBe(0);
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("즉시 반응 중에 말하면 반응만 멈추고 기다리며 듣는다", async ({ page }) => {
  await open(page, 2000);
  await say(page, "그래픽카드 추천해 주세요");
  await interruptWhileSpeaking(page);
  await expect(spoken(page).first()).toHaveAttribute("data-cancelled", "true");
  await expect(page.getByTestId("voice-status")).toHaveText("답변 준비 중");
  // 끊은 뒤 들은 말이 없으면(맞장구도 취소도 아님) 온 답은 그대로 읽습니다.
  await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).nth(1)).toContainText("실험용 답입니다.");
});

test("답을 기다리는 동안 '음' 같은 맞장구는 넘기고 답을 그대로 읽는다", async ({ page }) => {
  await open(page, 2500);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await sayWhenHeard(page, "음");
  await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).nth(1)).toContainText("실험용 답입니다.");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("답을 기다리는 동안 '취소'라고 하면 짧게 답하고, 온 답은 화면에만 둔다", async ({ page }) => {
  await open(page, 2500);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await sayWhenHeard(page, "취소");
  await expect(spoken(page).nth(1)).toHaveText("네, 앞 답은 읽지 않을게요.", { timeout: 4000 });
  await expect(page.getByTestId("voice-notice")).toContainText("화면에만 둘게요");
  await expect(page.locator("#conversation")).toContainText("판매가를 확인해 주세요.", {
    timeout: 6000,
  });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 3000 });
  await page.waitForTimeout(800);
  await expect(spoken(page)).toHaveCount(2);
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("음성 답을 꺼서 즉시 반응이 없는 턴도 보낸 뒤 바로 기다리며 듣는다", async ({ page }) => {
  await open(page, 3000);
  await page.getByTestId("voice-reply").click();
  await expect(page.getByTestId("voice-reply")).toHaveAttribute("aria-pressed", "false");
  await say(page, "그래픽카드 추천해 주세요");
  // 대화 기록의 고객 말은 답과 함께 붙으므로, 보내는 중 말풍선으로 보낸 것을 확인합니다.
  await expect(page.locator(".chat-pending")).toContainText("그래픽카드 추천해 주세요");
  // 답이 오기 전에 바로 들어야 합니다(기다리지 않고 한 번만 말해 봅니다).
  await say(page, "취소");
  await expect(page.getByTestId("voice-notice")).toContainText("화면에만 둘게요");
  await expect(page.locator("#conversation")).toContainText("판매가를 확인해 주세요.", {
    timeout: 6000,
  });
  await page.waitForTimeout(500);
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("답이 왔을 때 고객이 막 말을 시작했으면 받아쓴 말을 기다렸다가 처리한다", async ({ page }) => {
  await open(page, 2000);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await talkWhenHeard(page);
  await expect(page.locator("#conversation")).toContainText("판매가를 확인해 주세요.", {
    timeout: 6000,
  });
  // 답이 와도 바로 읽지 않습니다. 읽으면 받아쓰기가 멈춰 고객 말을 놓칩니다.
  await page.waitForTimeout(400);
  await expect(spoken(page)).toHaveCount(1);
  await say(page, "취소");
  await expect(spoken(page).nth(1)).toHaveText("네, 앞 답은 읽지 않을게요.", { timeout: 4000 });
  await page.waitForTimeout(800);
  await expect(spoken(page)).toHaveCount(2);
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("말소리 신호만 있고 받아쓴 말이 없으면 잠깐 기다린 뒤 답을 읽는다", async ({ page }) => {
  await open(page, 2000);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await talkWhenHeard(page);
  await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).nth(1)).toContainText("실험용 답입니다.");
});

test("답을 기다리는 동안 새 질문을 하면 앞 답은 읽지 않고 이어서 보낸다", async ({ page }) => {
  // 안내는 앞 답이 오면 바로 지워집니다. 줄 세운 뒤 안내를 볼 틈이 넉넉하도록 앞 답을 4초 늦춥니다.
  await open(page, 4000);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await sayWhenHeard(page, "그럼 메모리는 얼마나 필요해요?");
  await expect(spoken(page).nth(1)).toHaveText("네, 이어서 볼게요.", { timeout: 4000 });
  await expect(page.getByTestId("voice-notice")).toContainText("이어서 보낼게요");
  // 앞 답이 오면 그 답은 화면에만 두고 줄 세운 질문을 바로 보냅니다.
  await expect(page.locator(".chat-pending")).toContainText("그럼 메모리는 얼마나 필요해요?", {
    timeout: 8000,
  });
  // 줄 세운 질문을 보낸 뒤에도 그 답을 기다리며 듣습니다. 맞장구는 넘깁니다.
  await sayWhenHeard(page, "음");
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 8000 });
  await expect(page.getByTestId("chat-user").last()).toContainText(
    "그럼 메모리는 얼마나 필요해요?",
  );
  // 새 질문의 답만 읽습니다(즉시 반응은 줄 세울 때 이미 했습니다).
  await expect(spoken(page)).toHaveCount(2 + LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).filter({ hasText: "실험용 답입니다." })).toHaveCount(1);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  await expect(page.getByTestId("chat-user")).toHaveCount(2);
});

test("끼어들기 B 는 보낸 음성 턴으로 손님 목소리를 배우고, 먼 주변 말소리가 잦으면 마이크 가까이에서 말해 달라고 안내한다", async ({
  page,
}) => {
  await open(page, 100, "&barge=b");
  await say(page, "그래픽카드 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  expect(await page.evaluate(() => window.__voiceLab?.learned())).toBe(1);
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
  // 두 번까지는 안내하지 않고 셉니다.
  for (let index = 0; index < 2; index++)
    expect(await page.evaluate(() => window.__voiceLab?.ambientTalk())).toBe(true);
  await expect(page.getByTestId("voice-notice")).toHaveCount(0);
  expect(await page.evaluate(() => window.__voiceLab?.ambientTalk())).toBe(true);
  await expect(page.getByTestId("voice-notice")).toHaveText(
    "주변 말소리가 들려요. 마이크 가까이에서 말씀하시거나 '누르고 말하기'를 써 주세요.",
  );
  await expect(page.getByTestId("voice-ambient-talk")).toContainText("3번");
  const parsed = await exportTimings(page);
  expect(parsed.ambientTalk).toBe(3);
  // 주변 말소리는 대화로 보내지 않습니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("기본 방식(A)은 손님 목소리를 배우지 않고 주변 말소리 신호도 받지 않는다", async ({
  page,
}) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  expect(await page.evaluate(() => window.__voiceLab?.learned())).toBe(0);
  expect(await page.evaluate(() => window.__voiceLab?.ambientTalk())).toBe(false);
  await expect(page.getByTestId("voice-ambient-talk")).toHaveCount(0);
});

test("서버 받아쓰기가 없으면 누르고 말하기는 브라우저 받아쓰기로, 누른 동안 들은 말을 보내기에서 보낸다", async ({
  page,
}) => {
  await open(page, 100);
  const talk = page.getByTestId("voice-talk");
  await expect(talk).toHaveText("누르고 말하기");
  await talk.click();
  // 누르고 말하는 동안에는 손 안 대고 듣기(마이크)를 끕니다. 말 끝은 보내기로 정합니다.
  await expect(talk).toHaveText("보내기");
  await expect(talk).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "false");
  // 아직 확정하지 않은 글입니다. 보내기를 누르면 브라우저가 들은 데까지 확정해 줍니다.
  await interim(page, "예산은 150만 원이고 게임용이에요");
  await page.waitForTimeout(1500);
  // 말을 멈춰도 보내기 전에는 보내지 않습니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  await talk.click();
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 4000 });
  await expect(page.getByTestId("chat-user").first()).toContainText(
    "예산은 150만 원이고 게임용이에요",
  );
  await expect(spoken(page).first()).toContainText("실험용 답입니다.", { timeout: 4000 });
});

test("'다시 말해 줘'는 상담 서버로 보내지 않고 방금 답을 다시 읽는다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await sayWhenHeard(page, "다시 말해 줘");
  await expect(spoken(page)).toHaveCount(2 * LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).nth(LONG_SENTENCES)).toContainText("실험용 답입니다.");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
});

test("'고마워요'에는 상담 서버를 부르지 않고 바로 답한다", async ({ page }) => {
  await open(page, 100);
  await say(page, "고마워요");
  await expect(spoken(page).first()).toHaveText("천만에요. 더 궁금한 게 있으면 말씀해 주세요.", {
    timeout: 3000,
  });
  await expect(page.getByTestId("voice-notice")).toContainText("천만에요");
  await page.waitForTimeout(500);
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
});

test("읽는 중에 끼어들어 '그만'이라고 하면 보내지 않고 멈춘 상태로 둔다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await interruptWhileSpeaking(page);
  await sayWhenHeard(page, "그만");
  await expect(page.getByTestId("voice-status")).toHaveText("음성 중단", { timeout: 4000 });
  await page.waitForTimeout(500);
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");
});

test("방금 읽은 문장이 다시 들리면 스피커 소리로 보고 보내지 않는다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await sayWhenHeard(page, MORE_ON_SCREEN);
  // 말 끝 판정(0.55초)이 지나도 보내지 않고 다시 듣습니다.
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  // 고객의 다른 말은 그대로 보냅니다.
  await say(page, "메모리도 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 3000 });
});

test("읽는 중에 글로 보내면 읽기를 멈춘다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(1, { timeout: 3000 });
  await page.getByPlaceholder("예: 노트북 추천, 예산 300만 원").fill("파워만 바꿔 주세요");
  await page.getByTestId("chat-send").click();
  // 글로 보낸 턴의 답이 처음부터 다시 읽힐 때까지, 앞 답의 마지막 문장은 읽히지 않아야 합니다.
  await expect(spoken(page).filter({ hasText: "실험용 답입니다." })).toHaveCount(2, {
    timeout: 5000,
  });
  const texts = await spoken(page).allTextContents();
  const restart = texts.findLastIndex((text) => text.startsWith("실험용 답입니다."));
  expect(texts.slice(0, restart).some((text) => text.includes(MORE_ON_SCREEN))).toBe(false);
});

test("턴 시간 기록을 글 없이 JSON 으로 내보낸다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("voice-timing-export").click(),
  ]);
  const body = await readFile((await download.path()) as string, "utf-8");
  const parsed = JSON.parse(body);
  expect(parsed.format).toBe("buildwise-voice-timing/1");
  expect(parsed.turns[0]).toMatchObject({ source: "voice", endpointRule: "final" });
  expect(parsed.turns[0].marks).toHaveProperty("firstContentAudio");
  expect(body).not.toContain("그래픽카드");
  expect(body).not.toContain("실험용 답");
});

test("주변 소리 재기는 소리 크기와 말소리로 잡힌 횟수만 남기고 내보내기에 싣는다", async ({
  page,
}) => {
  await open(page, 100);
  // 가짜 감지기는 조용한 방(-62dB 안팎)에 0.6초 말소리 하나를 섞어 바로 판정합니다.
  await page.getByTestId("voice-ambient-start").click();
  await expect(page.getByTestId("voice-ambient")).toContainText(
    "말하지 않았는데 말소리로 잡힘 1번",
  );
  await expect(page.getByTestId("voice-ambient-start")).toHaveText("주변 소리 재기(30초)");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("voice-timing-export").click(),
  ]);
  const parsed = JSON.parse(await readFile((await download.path()) as string, "utf-8"));
  expect(parsed.ambient).toHaveLength(1);
  expect(parsed.ambient[0]).toMatchObject({ seconds: 30, starts: 1 });
  expect(parsed.ambient[0].floorDb).toBeLessThan(parsed.ambient[0].thresholdDb);
});

for (const width of [1440, 390]) {
  test(`${width}px 에서 가로로 넘치지 않는다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page, 100);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });
}

// --- 서버 음성 경로(?tts=server). 서버는 page.route 로 흉내 내고, 재생은 실제 오디오로 합니다. ---

const SPEECH_ROUTE = "**/api/pc-consult/sessions/voice-lab/speech";
const ACK_TEXTS = new Set([
  "네, 잠시만요.",
  "네, 확인할게요.",
  "네, 알겠어요.",
  "좋아요, 잠시만요.",
  // 답이 늦을 때 읽는 고정 문장. 즉시 반응처럼 미리 받아 둡니다(voiceState.ts).
  "아직 답을 만들고 있어요.",
  "조금만 기다려 주세요.",
  "답이 많이 늦어지고 있어요. 답이 오면 화면에 글로 보여 드릴게요.",
  // 확인 질문에 "아니요"라고 했을 때 다시 묻는 말.
  "그럼 모델 이름을 한 번 더 말씀해 주시거나, 아래 입력칸에 적어 주세요.",
  // 기다리는 동안 취소, 새 질문, 인사에 바로 하는 말.
  "네, 앞 답은 읽지 않을게요.",
  "네, 이어서 볼게요.",
  "천만에요. 더 궁금한 게 있으면 말씀해 주세요.",
]);

interface SpeechServer {
  requests: { text: string; at: number }[];
  content: () => { text: string; at: number }[];
}

async function fakeSpeechServer(
  page: Page,
  options: { status?: number; delayMs?: number; seconds?: number; acksOk?: boolean } = {},
): Promise<SpeechServer> {
  const requests: { text: string; at: number }[] = [];
  await page.route(SPEECH_ROUTE, async (route) => {
    const request = route.request();
    if (request.method() === "GET") {
      await route.fulfill({ json: { enabled: true, dictionary: [] } });
      return;
    }
    const text = (request.postDataJSON() as { text: string }).text;
    requests.push({ text, at: Date.now() });
    await new Promise((resolve) => setTimeout(resolve, options.delayMs ?? 150));
    const failing = options.status && options.status !== 200;
    if (failing && !(options.acksOk && ACK_TEXTS.has(text))) {
      await route.fulfill({ status: options.status, body: "실패" }).catch(() => undefined);
      return;
    }
    await route
      .fulfill({ status: 200, contentType: "audio/wav", body: sineWav(options.seconds ?? 0.3) })
      .catch(() => undefined);
  });
  return { requests, content: () => requests.filter((item) => !ACK_TEXTS.has(item.text)) };
}

async function openServerVoice(page: Page, latencyMs: number, mic = true) {
  await page.goto("/?voice-lab&fake-speech&tts=server");
  await expect(page.getByRole("heading", { name: "음성 엔진 실험실" })).toBeVisible();
  await page.waitForFunction(() => window.__voiceLab !== undefined);
  await page.evaluate((ms) => window.__voiceLab?.setLatency(ms), latencyMs);
  await page.getByTestId("voice-reply").click();
  if (mic) {
    await page.getByTestId("voice-mic").click();
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  }
}

const readings = (page: Page) =>
  page.evaluate(() => {
    const all = window.__voiceLab?.readings() ?? [];
    return all.reduce(
      (sum, item) => ({
        server: sum.server + item.server,
        browser: sum.browser + item.browser,
        fallback: sum.fallback + item.fallback,
      }),
      { server: 0, browser: 0, fallback: 0 },
    );
  });

test("서버 음성으로 첫 문장을 먼저 읽고, 이어서 만든 나머지는 미리 받는다", async ({ page }) => {
  const server = await fakeSpeechServer(page, { delayMs: 200 });
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect
    .poll(() => readings(page), { timeout: 10_000 })
    .toMatchObject({
      server: LONG_PIECES,
      browser: 0,
    });
  const content = server.content();
  expect(content.map((item) => item.text)).toHaveLength(LONG_PIECES);
  expect(content[0].text).toContain("실험용 답입니다.");
  expect(content[0].text).not.toContain("그래픽카드 메모리");
  expect(content[1].text).toContain("그래픽카드 메모리");
  expect(content[1].text).toContain(MORE_ON_SCREEN);
  // 답이 오자마자 두 덩어리를 같이 요청합니다.
  expect(content[1].at - content[0].at).toBeLessThan(150);
  await expect(spoken(page)).toHaveCount(0);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 8000 });
});

test("서버 음성이 실패하면 브라우저가 문장마다 읽는다", async ({ page }) => {
  // 즉시 반응은 성공하고 답 문장만 실패하게 해서, 닫힌 회로에서 실제로 넘어가는 경로를 봅니다.
  await fakeSpeechServer(page, { status: 503, acksOk: true });
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 10_000 });
  await expect(spoken(page).first()).toContainText("실험용 답입니다.");
  const counts = await readings(page);
  expect(counts.server).toBe(0);
  expect(counts.fallback).toBeGreaterThan(0);
  expect(counts.browser).toBe(LONG_PIECES);
});

test("서버 실패로 브라우저가 읽는 중에 그만 읽기를 누르면 멈춘다", async ({ page }) => {
  await fakeSpeechServer(page, { status: 503, acksOk: true });
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  // 브라우저(가짜) 읽기가 소리를 내는 동안 페이지 안에서 바로 누릅니다(왕복 지연으로 문장이 바뀌지 않게).
  const countAtStop = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const button = document.querySelector<HTMLButtonElement>('[data-testid="voice-stop"]');
          if (window.__voiceLab?.speaking() && button) {
            button.click();
            resolve(document.querySelectorAll('[data-testid="voice-lab-spoken"] li').length);
          } else if (Date.now() - started > 8000) resolve(-1);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(countAtStop).toBeGreaterThan(0);
  await expect(page.getByTestId("voice-status")).toHaveText("음성 중단");
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(1);
  await page.waitForTimeout(1500);
  await expect(spoken(page)).toHaveCount(countAtStop);
});

test("서버 음성을 읽는 중에 그만 읽기를 누르면 더 재생하지 않는다", async ({ page }) => {
  await fakeSpeechServer(page, { delayMs: 100, seconds: 2 });
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  // 서버 음성이 재생되기 시작하면 페이지 안에서 바로 누르고, 그때까지 읽은 문장 수를 기록합니다.
  const serverAtStop = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        const started = Date.now();
        const tick = () => {
          const server = (window.__voiceLab?.readings() ?? []).reduce(
            (sum, item) => sum + item.server,
            0,
          );
          const button = document.querySelector<HTMLButtonElement>('[data-testid="voice-stop"]');
          if (server >= 1 && button) {
            button.click();
            resolve(server);
          } else if (Date.now() - started > 8000) resolve(-1);
          else setTimeout(tick, 2);
        };
        tick();
      }),
  );
  expect(serverAtStop).toBeGreaterThan(0);
  await expect(page.getByTestId("voice-status")).toHaveText("음성 중단");
  await page.waitForTimeout(2500);
  expect(await readings(page)).toMatchObject({ server: serverAtStop, browser: 0 });
});

test("답 소리가 나기 전에는 답변 준비 중, 소리가 나면 말하는 중으로 보인다", async ({ page }) => {
  await fakeSpeechServer(page, { delayMs: 1500, seconds: 2 });
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  const voiceConsole = page.locator(".voice-console");
  // 답은 왔고 읽을 소리를 받는 중입니다. 이때 '말하는 중'이라고 하지 않습니다.
  await expect(voiceConsole).toHaveAttribute("data-phase", "speaking", { timeout: 5000 });
  await expect(page.getByTestId("voice-status")).toHaveText("답변 준비 중");
  await expect(page.getByTestId("voice-status")).toHaveText("말하는 중", { timeout: 8000 });
  await expect(voiceConsole).toHaveAttribute("data-status", "speaking");
});

test("마이크 없이 글만 보내도 서버 음성으로 읽는다", async ({ page }) => {
  await fakeSpeechServer(page);
  await openServerVoice(page, 100, false);
  await page.getByPlaceholder("예: 노트북 추천, 예산 300만 원").fill("그래픽카드 추천해 주세요");
  await page.getByTestId("chat-send").click();
  await expect
    .poll(async () => (await readings(page)).server, { timeout: 10_000 })
    .toBe(LONG_PIECES);
  await expect(spoken(page)).toHaveCount(0);
});

test("서버 음성으로 이어 읽은 글의 끝 문장이 다시 들려도 스피커 소리로 보고 보내지 않는다", async ({
  page,
}) => {
  await fakeSpeechServer(page);
  await openServerVoice(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect
    .poll(async () => (await readings(page)).server, { timeout: 10_000 })
    .toBe(LONG_PIECES);
  await sayWhenHeard(page, MORE_ON_SCREEN);
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  await expect(page.getByTestId("chat-user")).toHaveCount(1);
  await say(page, "메모리도 추천해 주세요");
  await expect(page.getByTestId("chat-user")).toHaveCount(2, { timeout: 3000 });
});

test("긴 답은 화면에 전부 두고 소리로는 앞부분과 화면 안내만 읽는다", async ({ page }) => {
  await open(page, 100);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page)).toHaveCount(LONG_SENTENCES, { timeout: 8000 });
  await expect(spoken(page).last()).toHaveText(MORE_ON_SCREEN);
  const texts = await spoken(page).allTextContents();
  expect(texts.some((text) => text.includes("판매가를 확인해 주세요."))).toBe(false);
  await expect(page.locator("#conversation")).toContainText("판매가를 확인해 주세요.");
});

test("답을 받는 동안 대화 칸이 잠겨도(설계 수정) 마이크를 끄지 않고 답을 읽은 뒤 다시 듣는다", async ({
  page,
}) => {
  await open(page, 1500);
  await page.evaluate(() => window.__voiceLab?.setLock(true));
  await say(page, "예산 200만 원으로 바꿔 줘");
  // 잠긴 동안에는 글 입력칸도 막힙니다(설계 수정 중과 같은 상태).
  await expect(page.getByPlaceholder("예: 노트북 추천, 예산 300만 원")).toBeDisabled({
    timeout: 3000,
  });
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 10_000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 10_000 });
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");
  await say(page, "고마워요");
});

test("음성 상담 끝내기는 마이크와 읽기를 끄고 다시 켜면 새로 듣는다", async ({ page }) => {
  await open(page, 100);
  await page.getByTestId("voice-end").click();
  await expect(page.getByTestId("voice-notice")).toContainText("음성 상담을 끝냈어요");
  await expect(page.getByTestId("voice-status")).toHaveText("음성 중단");
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByTestId("voice-reply")).toHaveAttribute("aria-pressed", "false");
  await page.getByTestId("voice-reply").click();
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).last()).toHaveText(MORE_ON_SCREEN, { timeout: 8000 });
});

test("듣는 동안 음성 칸이 켜지고 기록 맨 아래에 '듣고 있어요'가 보이며, 받아쓴 말이 오면 그 자리를 넘긴다", async ({
  page,
}) => {
  await open(page, 1500);
  const voiceConsole = page.locator(".voice-console");
  await expect(voiceConsole).toHaveAttribute("data-listening", "true");
  // 가짜 감지기는 소리 크기를 주지 않아 표시판은 정해진 움직임을 보입니다.
  await expect(voiceConsole).not.toHaveAttribute("data-meter");
  await expect(page.getByTestId("voice-core")).not.toHaveAttribute("data-level");
  const cue = page.getByTestId("voice-listening");
  await expect(cue).toContainText("듣고 있어요");
  // 고객 말로 세지 않습니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  await interim(page, "그래픽카드");
  await expect(page.getByTestId("voice-transcript")).toContainText("그래픽카드");
  await expect(cue).toHaveCount(0);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(page.getByTestId("voice-status")).toHaveText("말하는 중", { timeout: 10_000 });
  await expect(voiceConsole).not.toHaveAttribute("data-listening");
  await expect(cue).toHaveCount(0);
});

test("받아쓴 글을 고친 뒤 보내고, 말로 상담하는 동안 대화를 크게 보인다", async ({ page }) => {
  await open(page, 1000, "&fake-correction");
  const panel = page.locator("#conversation");
  await expect(panel).toHaveAttribute("data-voice-chat", "true");
  await expect(page.locator(".voice-notes")).toBeHidden();
  await say(page, "보성능 컴퓨터 추천해 주세요");
  await expect(page.getByTestId("voice-correcting")).toContainText("보성능 컴퓨터 추천해 주세요");
  await expect(page.getByTestId("chat-user").last()).toContainText("고성능 컴퓨터 추천해 주세요", {
    timeout: 5000,
  });
  await expect(page.getByTestId("voice-correcting")).toHaveCount(0);
  await expect(page.getByTestId("chat-assistant")).toHaveCount(1, { timeout: 8000 });
  await page.getByTestId("voice-end").click();
  await expect(panel).not.toHaveAttribute("data-voice-chat", "true");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("voice-timing-export").click(),
  ]);
  const parsed = JSON.parse(await readFile((await download.path()) as string, "utf-8"));
  expect(parsed.turns[0].marks).toHaveProperty("correctionStart");
  expect(parsed.turns[0].marks).toHaveProperty("corrected");
});

test("카탈로그에 없는 번호는 보내기 전에 묻고, 고른 후보를 보낸다", async ({ page }) => {
  await open(page, 1000, "&fake-check");
  const sent = page.getByTestId("chat-user");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  const card = page.getByTestId("voice-confirm");
  await expect(card).toContainText("RTX 5080 Ti 제품은 찾지 못했어요");
  await expect(spoken(page).last()).toContainText("어느 쪽인가요", { timeout: 5000 });
  await expect(sent).toHaveCount(0);
  await page.getByTestId("voice-confirm-option").filter({ hasText: "RTX 5070 Ti" }).click();
  await expect(sent.last()).toContainText("RTX 5070 Ti 가격 알려 주세요");
  await expect(card).toHaveCount(0);
  await expect(page.getByTestId("chat-assistant")).toHaveCount(1, { timeout: 8000 });
});

test("상품 이름을 확인하는 사이 '취소'라고 하면 확인 질문 없이 들은 그대로 보내고 답은 화면에만 둔다", async ({
  page,
}) => {
  await open(page, 200, "&fake-check");
  await say(page, "천천히 알티엑스 오공팔공 티아이 가격 알려 주세요");
  // 말 끝을 판정해 확인을 시작한 뒤(즉시 반응을 읽음), 확인이 끝나기 전에 취소합니다.
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await sayWhenHeard(page, "취소");
  await expect(page.getByTestId("voice-notice")).toContainText("화면에만 둘게요");
  // 확인이 끝나도 고객이 듣지 못한 질문을 남기지 않고, 처음 요청을 보냅니다.
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 5000 });
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5080 Ti 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
  await expect(page.getByTestId("chat-assistant")).toHaveCount(1, { timeout: 5000 });
  await page.waitForTimeout(500);
  await expect(spoken(page).filter({ hasText: "어느 쪽인가요" })).toHaveCount(0);
  await expect(spoken(page).filter({ hasText: "실험용 답입니다." })).toHaveCount(0);
});

test("확인하는 사이 말을 시작해 확인이 끝난 뒤 '취소'로 맺어도 확인 질문 없이 처음 요청을 보낸다", async ({
  page,
}) => {
  await open(page, 200, "&fake-check");
  await say(page, "천천히 알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  // 확인 결과(2.5초)가 오기 전에 말을 시작하고, 결과가 온 뒤까지 말을 이어 갑니다.
  await interimWhenHeard(page, "취");
  await page.waitForTimeout(3000);
  // 고객이 말하는 동안에는 확인 질문을 읽지도, 카드를 띄우지도 않습니다.
  await expect(spoken(page).filter({ hasText: "어느 쪽인가요" })).toHaveCount(0);
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
  await say(page, "취소");
  await expect(page.getByTestId("voice-notice")).toContainText("화면에만 둘게요");
  await expect(page.getByTestId("chat-user")).toHaveCount(1, { timeout: 5000 });
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5080 Ti 가격 알려 주세요");
  await page.waitForTimeout(500);
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
  await expect(spoken(page).filter({ hasText: "어느 쪽인가요" })).toHaveCount(0);
});

test("확인하는 사이 맞장구만 했으면 그 말이 끝난 뒤 확인 질문을 한다", async ({ page }) => {
  await open(page, 200, "&fake-check");
  await say(page, "천천히 알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await interimWhenHeard(page, "음");
  await page.waitForTimeout(3000);
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
  await say(page, "음");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 3000 });
  await expect(spoken(page).filter({ hasText: "어느 쪽인가요" })).toHaveCount(1, { timeout: 3000 });
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
});

test("확인 질문에 말로 답하면 그 후보를 보낸다", async ({ page }) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(spoken(page).last()).toContainText("어느 쪽인가요", { timeout: 5000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "두 번째 거요");
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5070 Ti 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
});

test("확인 질문에 번호를 다시 말하면 처음 문장에 넣어 보낸다", async ({ page }) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await expect(page.getByTestId("voice-confirm")).toBeVisible();
  await say(page, "오공칠공 티아이요");
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5070 Ti 가격 알려 주세요");
});

test("확인 질문에 '네'라고만 하면 어느 쪽인지 다시 묻고, 아니라며 고쳐 말한 후보를 처음 요청에 넣어 보낸다", async ({
  page,
}) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 5000 });
  await expect(spoken(page).last()).toContainText("어느 쪽인가요", { timeout: 5000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "네");
  await expect(spoken(page).last()).toContainText("어느 쪽인지 모델 이름이나", { timeout: 5000 });
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "아니요, 5070 Ti요");
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5070 Ti 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
});

test("확인이 실패하면 처음 질문을 다시 묻고, 세 번째에도 풀리지 않으면 처음 요청을 그대로 보낸다", async ({
  page,
}) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 5000 });
  await expect(spoken(page).last()).toContainText("어느 쪽인가요", { timeout: 5000 });
  const retries = spoken(page).filter({ hasText: "그럼 모델 이름을" });
  for (const round of [1, 2]) {
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
    await say(page, "확인 실패요");
    await expect(retries).toHaveCount(round, { timeout: 5000 });
    await expect(page.getByTestId("voice-text-suggest")).toBeVisible();
    await expect(page.getByTestId("chat-user")).toHaveCount(0);
  }
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "확인 실패요");
  await expect(page.getByTestId("chat-user").last()).toContainText("RTX 5080 Ti 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
});

test("확인 질문 뒤 상품 없이 길게 말하면 새 요청으로 보고 그 말을 보낸다", async ({ page }) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(page.getByTestId("voice-confirm")).toBeVisible({ timeout: 5000 });
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "그냥 예산 이백만 원으로 맞춰 주세요");
  await expect(page.getByTestId("chat-user").last()).toContainText(
    "그냥 예산 이백만 원으로 맞춰 주세요",
  );
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
});

test("답을 기다리는 중에 음성 상담을 끝내면 늦게 온 답은 화면에만 두고 읽지 않는다", async ({
  page,
}) => {
  await open(page, 2500);
  await say(page, "그래픽카드 추천해 주세요");
  await expect(spoken(page).first()).toHaveText(ACK_PATTERN, { timeout: 3000 });
  await page.getByTestId("voice-end").click();
  await expect(page.getByTestId("voice-status")).toHaveText("음성 중단");
  const before = await spoken(page).count();
  await expect(page.getByTestId("chat-assistant")).toHaveCount(1, { timeout: 8000 });
  // 답이 온 뒤 잠시 기다려도 새로 읽은 문장이 없어야 합니다.
  await page.waitForTimeout(800);
  await expect(spoken(page)).toHaveCount(before);
  await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "false");
});

test("직접 고치기는 질문을 거두고 입력칸에 글을 채우며, 아니라고 거듭하면 글 입력을 권한다", async ({
  page,
}) => {
  await open(page, 200, "&fake-check");
  await say(page, "알티엑스 오공팔공 티아이 가격 알려 주세요");
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 5000 });
  await say(page, "아니요");
  await expect(page.getByTestId("voice-text-suggest")).toBeVisible({ timeout: 5000 });
  await expect(page.getByTestId("chat-user")).toHaveCount(0);
  await page.getByTestId("voice-confirm-edit").click();
  await expect(page.getByTestId("voice-confirm")).toHaveCount(0);
  await expect(page.getByTestId("chat-input")).toHaveValue("RTX 5080 Ti 가격 알려 주세요");
});
