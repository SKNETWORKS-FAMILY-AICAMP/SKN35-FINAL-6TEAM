import { readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { expect, test, type Browser, type BrowserType, type Page } from "@playwright/test";

/**
 * 끼어들기 감지기(마이크 소리 크기)를 Chrome 가짜 마이크로 되풀이해 시험합니다(?voice-lab&fake-speech&real-detector).
 * 받아쓰기와 읽기는 가짜이고 감지기만 진짜입니다. 소리 파일은 시험이 만들고 Chrome 이 끝없이 되풀이해 넣습니다.
 * 말소리 파일: 조용함 2초, 말소리, 조용함 2.5초. 말소리는 기본으로 모음 소리를 합성한 흉내(1.5초)이고,
 * FAKE_MIC_SPEECH 에 16kHz 모노 16비트 WAV 경로를 주면 그 소리(예: 음성 합성기로 만든 한국어 문장)를 넣습니다.
 * 사람 목소리와, 스피커 소리가 마이크로 되돌아와 끼어들기로 잘못 보는 경우는 이 시험으로 잴 수 없습니다(실제 기기에서 잽니다).
 */

const RATE = 16_000;
const QUIET_BEFORE_S = 2;
const QUIET_AFTER_S = 2.5;
/** 긴 실험 답(4문장)은 앞 두 문장과 화면 안내 한 문장만 읽습니다. */
const LONG_SENTENCES = 3;

/** 모음 다섯 개의 첫 세 포먼트(Hz). */
const VOWELS = [
  [730, 1090, 2440],
  [270, 2290, 3010],
  [570, 840, 2410],
  [530, 1840, 2480],
  [300, 870, 2240],
];

/** 성대 펄스(120Hz 안팎)를 포먼트 공명기 세 개로 거른 음절을 0.2초씩 잇습니다. */
function speechLike(seconds: number): Float32Array {
  const out = new Float32Array(Math.round(RATE * seconds));
  const syllable = 0.2;
  const gap = 0.04;
  let time = 0;
  let vowel = 0;
  while (time + syllable <= seconds) {
    const formants = VOWELS[vowel++ % VOWELS.length];
    const start = Math.round(time * RATE);
    const length = Math.round(syllable * RATE);
    let signal = new Float32Array(length);
    let phase = 0;
    for (let index = 0; index < length; index++) {
      phase += (120 + 15 * Math.sin((2 * Math.PI * 3 * index) / RATE)) / RATE;
      if (phase >= 1) {
        phase -= 1;
        signal[index] = 1;
      }
    }
    for (const [frequency, bandwidth] of formants.map((f, i) => [f, 80 + 20 * i])) {
      const c = -Math.exp((-2 * Math.PI * bandwidth) / RATE);
      const b =
        2 * Math.exp((-Math.PI * bandwidth) / RATE) * Math.cos((2 * Math.PI * frequency) / RATE);
      const a = 1 - b - c;
      const filtered = new Float32Array(length);
      for (let index = 0; index < length; index++)
        filtered[index] =
          a * signal[index] +
          b * (index > 0 ? filtered[index - 1] : 0) +
          c * (index > 1 ? filtered[index - 2] : 0);
      signal = filtered;
    }
    for (let index = 0; index < length; index++) {
      const envelope = Math.min(1, index / (0.02 * RATE), (length - index) / (0.03 * RATE));
      out[start + index] += signal[index] * envelope;
    }
    time += syllable + gap;
  }
  let peak = 0;
  for (const value of out) peak = Math.max(peak, Math.abs(value));
  for (let index = 0; index < out.length; index++) out[index] = (out[index] / (peak || 1)) * 0.5;
  return out;
}

/** 아주 작은 잡음(약 -70dBFS). 매번 같은 값이 나오게 고정한 난수를 씁니다. */
function quiet(seconds: number): Float32Array {
  const out = new Float32Array(Math.round(RATE * seconds));
  let seed = 12345;
  for (let index = 0; index < out.length; index++) {
    seed = (seed * 1103515245 + 12345) % 2 ** 31;
    out[index] = (seed / 2 ** 31 - 0.5) * 0.001;
  }
  return out;
}

/**
 * 벽 너머 세탁기 같은 낮은 웅웅 소리(40~90Hz). 통이 돌듯 0.8초 주기로 커졌다 작아지고, 1.2초마다 쿵 소리가 납니다.
 * 소리 크기는 -22dBFS 안팎이라, 대역을 가리지 않고 재면 말소리 문턱(-55dBFS)을 크게 넘습니다.
 */
function rumble(seconds: number): Float32Array {
  const out = quiet(seconds);
  const tones = [41, 58, 73, 89];
  const fade = 0.05 * RATE;
  for (let index = 0; index < out.length; index++) {
    const time = index / RATE;
    const swell = 0.55 + 0.45 * Math.sin(2 * Math.PI * 0.8 * time);
    let hum = 0;
    tones.forEach((frequency, order) => {
      hum += Math.sin(2 * Math.PI * frequency * time + order) / tones.length;
    });
    const sinceThump = time % 1.2;
    const thump =
      sinceThump < 0.25
        ? Math.sin((Math.PI * sinceThump) / 0.25) ** 2 * Math.sin(2 * Math.PI * 55 * time)
        : 0;
    const edge = Math.min(1, index / fade, (out.length - index) / fade);
    out[index] += (0.25 * swell * hum + 0.3 * thump) * edge;
  }
  return out;
}

function wav(parts: Float32Array[]): Buffer {
  const total = parts.reduce((sum, part) => sum + part.length, 0);
  const data = Buffer.alloc(total * 2);
  let offset = 0;
  for (const part of parts)
    for (const value of part) {
      data.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(value * 32767))), offset);
      offset += 2;
    }
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + data.length, 4);
  header.write("WAVEfmt ", 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(1, 22);
  header.writeUInt32LE(RATE, 24);
  header.writeUInt32LE(RATE * 2, 28);
  header.writeUInt16LE(2, 32);
  header.writeUInt16LE(16, 34);
  header.write("data", 36);
  header.writeUInt32LE(data.length, 40);
  return Buffer.concat([header, data]);
}

/** 16kHz 모노 16비트 WAV 의 소리만 읽습니다. 다른 형식이면 멈춥니다. */
function readPcm16(file: string): Float32Array {
  const bytes = readFileSync(file);
  if (bytes.toString("ascii", 0, 4) !== "RIFF" || bytes.toString("ascii", 8, 12) !== "WAVE")
    throw new Error(`WAV 파일이 아닙니다: ${file}`);
  let offset = 12;
  let format: { channels: number; rate: number; bits: number } | null = null;
  while (offset + 8 <= bytes.length) {
    const id = bytes.toString("ascii", offset, offset + 4);
    const size = bytes.readUInt32LE(offset + 4);
    const body = offset + 8;
    if (id === "fmt ")
      format = {
        channels: bytes.readUInt16LE(body + 2),
        rate: bytes.readUInt32LE(body + 4),
        bits: bytes.readUInt16LE(body + 14),
      };
    if (id === "data") {
      if (!format || format.channels !== 1 || format.rate !== RATE || format.bits !== 16)
        throw new Error(`16kHz 모노 16비트 WAV 만 받습니다: ${file}`);
      const count = Math.floor(Math.min(size, bytes.length - body) / 2);
      const out = new Float32Array(count);
      for (let index = 0; index < count; index++)
        out[index] = bytes.readInt16LE(body + index * 2) / 32768;
      return out;
    }
    offset = body + size + (size % 2);
  }
  throw new Error(`소리 자료가 없습니다: ${file}`);
}

const SPEECH = process.env.FAKE_MIC_SPEECH
  ? readPcm16(process.env.FAKE_MIC_SPEECH)
  : speechLike(1.5);
const SPEECH_S = SPEECH.length / RATE;
const SPEECH_FILE = path.join(tmpdir(), "buildwise-fake-mic-speech.wav");
const QUIET_FILE = path.join(tmpdir(), "buildwise-fake-mic-quiet.wav");
writeFileSync(SPEECH_FILE, wav([quiet(QUIET_BEFORE_S), SPEECH, quiet(QUIET_AFTER_S)]));
writeFileSync(QUIET_FILE, wav([quiet(QUIET_BEFORE_S + SPEECH_S + QUIET_AFTER_S)]));
/** 세탁기 소리 파일: 조용함 2초, 낮은 웅웅 소리 4초, 조용함 2.5초. 웅웅 소리가 답 읽기와 겹칩니다. */
const RUMBLE_S = 4;
const RUMBLE_FILE = path.join(tmpdir(), "buildwise-fake-mic-rumble.wav");
writeFileSync(RUMBLE_FILE, wav([quiet(QUIET_BEFORE_S), rumble(RUMBLE_S), quiet(QUIET_AFTER_S)]));

/** 소리 파일마다 Chrome 을 따로 띄웁니다(가짜 마이크 파일은 실행 인자라 시험마다 다릅니다). 창 없이, 소리는 끕니다. */
async function chromeWithMic(
  chromium: BrowserType,
  channel: string | undefined,
  file: string,
): Promise<Browser> {
  return chromium.launch({
    channel,
    args: [
      "--mute-audio",
      "--use-fake-ui-for-media-stream",
      "--use-fake-device-for-media-stream",
      `--use-file-for-fake-audio-capture=${file}`,
    ],
  });
}

const spoken = (page: Page) => page.getByTestId("voice-lab-spoken").locator("li");
const activity = (page: Page) =>
  page.evaluate(() => window.__voiceLab?.activity() ?? { startedAt: null, events: [], ducks: [] });

/** 마이크를 켜면 감지기가 가짜 마이크를 열고, 그때부터 소리 파일이 처음부터 들어옵니다. */
async function openAndAsk(page: Page, extra = "") {
  await page.goto(`/?voice-lab&fake-speech&real-detector${extra}`);
  await expect(page.getByRole("heading", { name: "음성 엔진 실험실" })).toBeVisible();
  await page.waitForFunction(() => window.__voiceLab !== undefined);
  // 답을 0.6초 뒤에 줘서, 답 읽기가 소리 파일의 말소리 구간(켠 뒤 2초부터)과 겹치게 합니다.
  await page.evaluate(() => window.__voiceLab?.setLatency(600));
  await expect(page.getByTestId("voice-barge-in")).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("voice-reply").click();
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
  expect(await page.evaluate(() => window.__voiceLab?.say("그래픽카드 추천해 주세요"))).toBe(true);
}

test("말소리를 가짜 마이크로 넣으면 말소리 구간에서만 감지하고, 그때 읽던 말을 멈춘다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, SPEECH_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openAndAsk(page);
    await expect
      .poll(async () => (await activity(page)).events.length, { timeout: 10_000 })
      .toBeGreaterThan(0);
    const { startedAt, events } = await activity(page);
    expect(startedAt).not.toBeNull();
    expect(events[0].speaking).toBe(true);
    const offset = events[0].at - (startedAt ?? 0);
    // 앞 2초는 조용한 구간입니다. 감지는 말소리가 0.3초 이어진 뒤에 나고, 장치를 여는 시간만큼 늦습니다.
    expect(offset).toBeGreaterThan(QUIET_BEFORE_S * 1000);
    expect(offset).toBeLessThan((QUIET_BEFORE_S + SPEECH_S) * 1000);
    await expect(page.getByTestId("voice-status")).toHaveText("끼어들기 감지");
    // 끼어든 뒤에는 남은 문장을 읽지 않습니다. 끝까지 읽었다면 끝났을 시각(켠 뒤 5초)까지 기다려 봅니다.
    // 문장 사이 틈에 끼어들면 끊긴 문장 없이 멈추므로, 끊김 표시 대신 읽은 문장 수로 확인합니다.
    const now = await page.evaluate(() => Date.now());
    await page.waitForTimeout(Math.max(0, (startedAt ?? now) + 5000 - now));
    expect(await spoken(page).count()).toBeLessThan(1 + LONG_SENTENCES);
    await expect(page.getByTestId("voice-mic")).toHaveAttribute("aria-pressed", "true");
    test.info().annotations.push({ type: "감지까지(켠 뒤 ms)", description: String(offset) });
  } finally {
    await browser.close();
  }
});

test("조용한 소리만 넣으면 말소리로 보지 않고 답을 끝까지 읽는다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, QUIET_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openAndAsk(page);
    await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 10_000 });
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 10_000 });
    // 소리 파일 한 바퀴(6초)가 다 지날 때까지 기다린 뒤에도 신호가 없어야 합니다.
    const { startedAt } = await activity(page);
    expect(startedAt).not.toBeNull();
    const loopMs = (QUIET_BEFORE_S + SPEECH_S + QUIET_AFTER_S) * 1000;
    const now = await page.evaluate(() => Date.now());
    await page.waitForTimeout(Math.max(0, (startedAt ?? now) + loopMs + 500 - now));
    expect((await activity(page)).events).toEqual([]);
    await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(
      0,
    );
    // 마이크를 열지 못해 감지기가 꺼진 것이 아니어야 합니다.
    await expect(page.getByText("마이크를 열지 못해")).toHaveCount(0);
  } finally {
    await browser.close();
  }
});

test("세탁기 같은 낮은 웅웅 소리만 넣으면 말소리로 보지 않고 답을 끝까지 읽는다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, RUMBLE_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openAndAsk(page);
    await expect(spoken(page)).toHaveCount(1 + LONG_SENTENCES, { timeout: 10_000 });
    await expect(page.getByTestId("voice-status")).toHaveText("듣는 중", { timeout: 10_000 });
    // 소리 파일 한 바퀴가 다 지날 때까지 기다린 뒤에도 신호가 없어야 합니다.
    const { startedAt } = await activity(page);
    expect(startedAt).not.toBeNull();
    const loopMs = (QUIET_BEFORE_S + RUMBLE_S + QUIET_AFTER_S) * 1000;
    const now = await page.evaluate(() => Date.now());
    await page.waitForTimeout(Math.max(0, (startedAt ?? now) + loopMs + 500 - now));
    expect((await activity(page)).events).toEqual([]);
    await expect(page.locator('[data-testid="voice-lab-spoken"] li[data-cancelled]')).toHaveCount(
      0,
    );
    await expect(page.getByText("마이크를 열지 못해")).toHaveCount(0);
  } finally {
    await browser.close();
  }
});

test("끼어들기 B 는 말소리 0.15초에 읽는 소리를 줄이고 0.4초에 멈춘다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, SPEECH_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openAndAsk(page, "&barge=b");
    await expect
      .poll(async () => (await activity(page)).events.length, { timeout: 10_000 })
      .toBeGreaterThan(0);
    await expect(page.getByTestId("voice-status")).toHaveText("끼어들기 감지");
    const { startedAt, events, ducks } = await activity(page);
    expect(events[0].speaking).toBe(true);
    // 줄이기가 먼저, 멈춤(시작 신호)이 뒤입니다.
    expect(ducks.length).toBeGreaterThan(0);
    expect(ducks[0].on).toBe(true);
    const duckAt = ducks[0].at - (startedAt ?? 0);
    const stopAt = events[0].at - (startedAt ?? 0);
    expect(duckAt).toBeGreaterThan(QUIET_BEFORE_S * 1000);
    // 소리 파일은 마이크가 열린 뒤에 시작해 켠 시각보다 늦습니다. 그래서 멈춤은 줄인 때를 기준으로 봅니다.
    // 줄이기(사람 소리 0.15초)와 멈춤(0.4초) 사이는 0.25초 안팎이고, 말소리(1.4초)가 끝나기 전입니다.
    expect(stopAt - duckAt).toBeGreaterThan(150);
    expect(stopAt - duckAt).toBeLessThan(600);
    expect(await page.evaluate(() => window.__voiceLab?.ducks())).toEqual({ on: false, count: 1 });
    // 시간 표에는 끼어든 목소리부터 읽기 멈춤까지와, 소리를 줄였다는 것이 남습니다.
    await expect(page.getByTestId("voice-timing")).toContainText("(소리 줄임)");
    test.info().annotations.push({
      type: "줄임에서 멈춤까지(ms)",
      description: String(Math.round(stopAt - duckAt)),
    });
  } finally {
    await browser.close();
  }
});

/** 주변 소리 재기를 진짜 감지기로 ms 동안 돌립니다. 마이크(받아쓰기)는 켜지 않습니다. */
async function measureAmbient(page: Page, ms: number) {
  await page.goto("/?voice-lab&fake-speech&real-detector");
  await page.waitForFunction(() => window.__voiceLab !== undefined);
  return page.evaluate((value) => window.__voiceLab?.ambient(value) ?? null, ms);
}

test("주변 소리 재기는 가짜 마이크의 말소리 구간을 한 번 잡고 그 길이를 잰다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, SPEECH_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    // 조용함 2초, 말소리, 조용함 1초까지만 잽니다(다음 바퀴의 말소리 전).
    const stats = await measureAmbient(page, (QUIET_BEFORE_S + SPEECH_S + 1) * 1000);
    expect(stats).not.toBeNull();
    expect(stats?.starts).toBe(1);
    // 첫 큰 프레임부터 마지막 큰 프레임까지입니다. 음절 사이 틈은 이어진 말소리로 봅니다.
    expect(stats?.speechMs).toBeGreaterThan(SPEECH_S * 1000 * 0.6);
    expect(stats?.speechMs).toBeLessThan(SPEECH_S * 1000 + 500);
    expect(stats?.floorDb ?? 0).toBeLessThan(stats?.thresholdDb ?? 0);
    expect(stats?.thresholdDb ?? 0).toBeGreaterThanOrEqual(-55);
    test.info().annotations.push({ type: "주변 소리", description: JSON.stringify(stats) });
  } finally {
    await browser.close();
  }
});

test("주변 소리 재기는 조용한 소리를 말소리로 잡지 않는다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, QUIET_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    const stats = await measureAmbient(page, (QUIET_BEFORE_S + SPEECH_S + 1) * 1000);
    expect(stats).toMatchObject({ starts: 0, speechMs: 0 });
    expect(stats?.medianDb ?? 0).toBeLessThan(-55);
    test.info().annotations.push({ type: "주변 소리", description: JSON.stringify(stats) });
  } finally {
    await browser.close();
  }
});

/** 마이크만 켜서 듣는 중으로 둡니다. 답을 읽지 않으므로 음성 칸은 계속 듣는 중 모양입니다. */
async function openListening(page: Page) {
  await page.goto("/?voice-lab&fake-speech&real-detector");
  await expect(page.getByRole("heading", { name: "음성 엔진 실험실" })).toBeVisible();
  await page.waitForFunction(() => window.__voiceLab !== undefined);
  await page.getByTestId("voice-mic").click();
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
}

interface MeterWindow {
  __meterLevels?: number[];
}

/** 기다린 뒤에도 표시판이 소리 크기를 받는 상태인지 봅니다. 중간에 닫혀 0에 머문 것과 가립니다. */
async function expectStillMetering(page: Page) {
  await expect(page.locator(".voice-console")).toHaveAttribute("data-meter", "on");
  await expect(page.getByTestId("voice-core")).toHaveAttribute("data-level", /^[0-4]$/);
  await expect(page.getByTestId("voice-status")).toHaveText("듣는 중");
}

/** 표시판이 실제 소리 크기를 받기 시작한 뒤부터, 막대 단계가 바뀔 때마다 모읍니다. */
async function watchLevels(page: Page) {
  await expect(page.getByTestId("voice-core")).toHaveAttribute("data-level", /^[0-4]$/, {
    timeout: 5_000,
  });
  await page.evaluate(() => {
    const target = document.querySelector('[data-testid="voice-core"]');
    if (!target) throw new Error("표시판이 없습니다");
    const seen: number[] = [];
    const read = () => {
      const value = target.getAttribute("data-level");
      if (value !== null) seen.push(Number(value));
    };
    read();
    new MutationObserver(read).observe(target, {
      attributes: true,
      attributeFilter: ["data-level"],
    });
    (window as MeterWindow).__meterLevels = seen;
  });
  return () => page.evaluate(() => [...((window as MeterWindow).__meterLevels ?? [])]);
}

test("말소리를 넣으면 듣는 중 표시판 막대가 소리만큼 올랐다가 조용해지면 내려온다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, SPEECH_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openListening(page);
    await expect(page.locator(".voice-console")).toHaveAttribute("data-listening", "true");
    // 받아쓴 말이 오기 전에는 기록 맨 아래에도 듣고 있다고 보입니다.
    await expect(page.getByTestId("voice-listening")).toContainText("듣고 있어요");
    const levels = await watchLevels(page);
    // 소리 파일 한 바퀴(약 6초) 안에 말소리 구간이 있습니다.
    await expect
      .poll(async () => Math.max(...(await levels())), { timeout: 10_000 })
      .toBeGreaterThanOrEqual(3);
    // 말소리 뒤 조용한 구간(2.5초)에서는 0단계로 내려옵니다.
    await expect.poll(async () => (await levels()).at(-1), { timeout: 5_000 }).toBe(0);
    // 기록 아래 표시도 같은 소리 크기 단계를 씁니다.
    await expect(page.getByTestId("voice-listening")).toHaveAttribute("data-level", /^[0-4]$/);
    test
      .info()
      .annotations.push({ type: "막대 단계", description: JSON.stringify(await levels()) });
  } finally {
    await browser.close();
  }
});

test("조용한 소리만 넣으면 듣는 중 표시판 막대가 0단계에 머문다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, QUIET_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openListening(page);
    const levels = await watchLevels(page);
    await page.waitForTimeout((QUIET_BEFORE_S + SPEECH_S + QUIET_AFTER_S) * 1000 + 500);
    expect(Math.max(...(await levels()))).toBe(0);
    await expect(page.getByTestId("voice-listening")).toBeVisible();
    await expectStillMetering(page);
    // 답을 읽는 동안에는 재지 않고, 음성 칸도 듣는 중 모양을 끕니다.
    await page.getByTestId("voice-reply").click();
    expect(
      await page.evaluate(() => window.__voiceLab?.say("그래픽카드 추천해 주세요") ?? false),
    ).toBe(true);
    await expect(page.getByTestId("voice-status")).toHaveText("말하는 중", { timeout: 15_000 });
    await expect(page.getByTestId("voice-core")).not.toHaveAttribute("data-level");
    await expect(page.locator(".voice-console")).not.toHaveAttribute("data-listening");
    await expect(page.getByTestId("voice-listening")).toHaveCount(0);
  } finally {
    await browser.close();
  }
});

test("세탁기 같은 낮은 웅웅 소리에는 듣는 중 표시판 막대가 거의 움직이지 않는다", async ({
  playwright,
  channel,
  baseURL,
}) => {
  const browser = await chromeWithMic(playwright.chromium, channel, RUMBLE_FILE);
  try {
    const page = await browser.newPage({ baseURL });
    await openListening(page);
    const levels = await watchLevels(page);
    await page.waitForTimeout((QUIET_BEFORE_S + RUMBLE_S + QUIET_AFTER_S) * 1000 + 500);
    const seen = await levels();
    expect(Math.max(...seen)).toBeLessThanOrEqual(1);
    await expectStillMetering(page);
    test.info().annotations.push({ type: "막대 단계", description: JSON.stringify(seen) });
  } finally {
    await browser.close();
  }
});
