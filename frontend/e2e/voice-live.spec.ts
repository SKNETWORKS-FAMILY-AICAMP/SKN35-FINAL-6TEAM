import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

/**
 * 실제 상담 서버로 하는 음성 끝단 시험(개발 서버 전용 ?voice-inject).
 * 받아쓰기만 시험이 넣는 글로 바꾸고, 상담 답(공용 DB·OpenAI)과 읽기(서버 음성 또는 브라우저)는 실제 경로를 씁니다.
 *
 * 여기서 잰 시간에는 받아쓰기 확정까지의 시간과 스피커 출력 지연이 빠져 있습니다("모의 입력, 재생 시작 기준").
 * 비용이 들어 VOICE_LIVE=1 일 때만 돕니다. 결과 턴 기록은 VOICE_LIVE_OUT 폴더(기본 test-results/voice-live)에 둡니다.
 *
 *   백엔드: BUILDWISE_TTS_PROVIDER=openai uv run --directory backend --frozen uvicorn app.main:app --port 8000
 *   화면:   npx vite --port 5173
 *   시험:   VOICE_LIVE=1 PLAYWRIGHT_CHANNEL=chrome npx playwright test e2e/voice-live.spec.ts
 *   전후 비교: VOICE_LIVE_SHAPE=off 로 한 번 더(말하기용 다듬기 끔)
 */

// 창 없는 Chrome 도 소리를 스피커로 냅니다. 시험 소리가 사람 귀에 나가지 않게 끕니다(재생 시간 계측은 그대로).
test.use({ launchOptions: { args: ["--mute-audio"] } });

test.skip(
  process.env.VOICE_LIVE !== "1",
  "실제 상담 서버와 OpenAI 비용이 드는 시험이라 VOICE_LIVE=1 일 때만 돕니다.",
);

/** 처음 상담하는 고객이 말할 법한 순서. 상품 결과를 미리 정해 두지 않습니다.
 * 마지막 "고마워요"는 화면이 바로 답해서 서버 턴 기록에는 남지 않습니다. */
export const SCENARIO = [
  "안녕하세요",
  "게임용 컴퓨터를 맞추려고 하는데 예산은 150만 원이에요",
  "주로 배틀그라운드를 하고 QHD 모니터를 써요",
  "그래픽카드는 RTX 5070 정도면 될까요",
  "AMD랑 인텔 중에 뭐가 나아요",
  "파워는 몇 와트가 적당해요",
  "램은 32기가로 해 주세요",
  "케이스는 흰색이 좋아요",
  "오늘 주문하면 언제 받아요",
  "고마워요",
];

declare global {
  interface Window {
    __voiceInject?: { say: (text: string) => boolean; listening: () => boolean };
  }
}

const status = (page: Page) => page.getByTestId("voice-status");

async function waitListening(page: Page, timeout: number) {
  await expect(status(page)).toHaveText("듣는 중", { timeout });
  await page.waitForFunction(() => window.__voiceInject?.listening() === true, null, { timeout });
}

test("실제 상담 서버로 10턴을 말하고 턴 기록을 내보낸다", async ({ page }, info) => {
  test.setTimeout(30 * 60_000);
  const shape = process.env.VOICE_LIVE_SHAPE === "off" ? "&speech-shape=off" : "";
  await page.goto(`/?voice-inject&voice-debug${shape}`);
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await page.getByTestId("voice-reply").click();
  await page.getByTestId("voice-mic").click();
  await waitListening(page, 20_000);

  const outcomes: { text: string; ok: boolean; ms: number }[] = [];
  for (const text of SCENARIO) {
    const started = Date.now();
    expect(await page.evaluate((value) => window.__voiceInject?.say(value) ?? false, text)).toBe(
      true,
    );
    // 보내기 → (즉시 반응) → 답 읽기 → 다시 듣기. 답이 늦어도 90초 넘김 안내 뒤에는 다시 듣습니다.
    await expect(status(page)).not.toHaveText("듣는 중", { timeout: 10_000 });
    let ok = true;
    try {
      await waitListening(page, 150_000);
    } catch {
      ok = false;
    }
    outcomes.push({ text, ok, ms: Date.now() - started });
    if (!ok) break;
  }

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "JSON 내보내기" }).click(),
  ]);
  const out = process.env.VOICE_LIVE_OUT ?? path.join("test-results", "voice-live");
  await mkdir(out, { recursive: true });
  const stamp = `${Date.now()}-${info.repeatEachIndex}${shape ? "-noshape" : ""}`;
  await download.saveAs(path.join(out, `turns-${stamp}.json`));
  await writeFile(path.join(out, `outcomes-${stamp}.json`), JSON.stringify(outcomes, null, 2));
  expect(outcomes.filter((item) => item.ok)).toHaveLength(SCENARIO.length);
});
