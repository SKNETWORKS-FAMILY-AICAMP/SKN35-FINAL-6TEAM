// Run from the repository root with node --test. No backend, DB or live account.
import { strict as assert } from "node:assert";
import { createRequire } from "node:module";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const root = fileURLToPath(new URL("../../../../frontend/", import.meta.url));
const fromFrontend = createRequire(path.join(root, "package.json"));
const { chromium, expect } = fromFrontend("@playwright/test");
const { build } = await import(
  pathToFileURL(fromFrontend.resolve("vite")).href
);
const question = "가벼운 작업에서도 꺼지나요?";
const entry = path.join(root, "qa-consult-entry.ts").replaceAll("\\", "/");
let browser, script, style;

before(async () => {
  // Build only the consultation component in memory. No app or dev server is started.
  const { output } = await build({
    root,
    configFile: false,
    envFile: false,
    publicDir: false,
    logLevel: "error",
    plugins: [
      {
        name: "consultation-fixture",
        resolveId(id) {
          if (id === entry) return entry;
        },
        load(id) {
          if (id !== entry) return;
          return `
          import { createElement } from "react";
          import { createRoot } from "react-dom/client";
          import { LiveWorkspace } from "./src/features/pc-consult/IntegratedWorkspace";
          import { createApiSource } from "./src/features/pc-consult/data/apiSource";
          import { initialOfficeState } from "./src/features/office/officeState";
          import { initialConsultState, consultReducer } from "./src/features/pc-consult/state";
          // Expose the actual reducer only in this in-memory fixture.
          window.checkStage = (step) => {
            const home = consultReducer(initialConsultState(), {type: "ENTER", account: "personal"});
            const draft = consultReducer(home, {type: "CHOOSE_MODE", mode: "new"});
            if (step === 1) return draft.screen;
            const review = consultReducer(draft, {type: "SURVEY_REVIEW",
              survey: {...draft.survey, budget: 1000000, purposes: ["video"]}});
            if (step === 2) return review.screen;
            return consultReducer(review, {type: "EDIT_SURVEY"}).screen;
          };
          const id = "test-session";
          const session = { id, api: createApiSource(id), office: initialOfficeState() };
          createRoot(document.getElementById("root")).render(createElement(LiveWorkspace, {
            session, onOffice() {}, onPurchaseHome() {}
          }));
        `;
        },
      },
    ],
    build: {
      write: false,
      minify: false,
      cssCodeSplit: false,
      rollupOptions: {
        input: entry,
        output: { format: "iife", codeSplitting: false },
      },
    },
  });
  script = output.find((item) => item.type === "chunk" && item.isEntry).code;
  style = output.find((item) => item.fileName.endsWith(".css"))?.source;
  browser = await chromium.launch({
    channel: process.env.QA_BROWSER || "chrome",
  });
});
after(async () => {
  await browser?.close();
});

async function mount(t) {
  const page = await browser.newPage({
    viewport: { width: 1400, height: 920 },
  });
  t.after(() => page.close());
  page.setDefaultTimeout(6000);
  page.on("pageerror", (e) => t.diagnostic(e.message));
  await page.route("**/*", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== "http://localhost") return route.abort();
    if (url.pathname === "/")
      return route.fulfill({
        contentType: "text/html",
        body: '<!doctype html><div id="root"></div>',
      });
    if (url.pathname === "/api/pc-consult/sessions/test-session/messages") {
      return route.fulfill({
        json: req.method() === "GET" ? [] : { messages: [] },
      });
    }
    if (
      req.method() === "POST" &&
      url.pathname === "/api/pc-consult/sessions/test-session/plan"
    )
      return route.fulfill({ status: 422, json: { detail: question } });
    return route.abort();
  });
  await page.goto("http://localhost/");
  if (style) await page.addStyleTag({ content: String(style) });
  await page.addScriptTag({ content: script });
  await page.getByRole("button", { name: /새 PC 구성하기/ }).click();
  return { page, dialog: page.getByRole("dialog") };
}

async function fill(dialog) {
  await dialog.locator("#pc-budget").fill("1000000");
  await dialog.getByRole("checkbox", { name: /동영상 편집/ }).check();
}
async function review(dialog) {
  await fill(dialog);
  await dialog.locator(".pc-survey button[type=submit]").click();
}
async function fold(dialog) {
  await dialog.getByRole("button", { name: "설문 창 접기" }).click();
}

test("UT-MD-13-01 신규 PC 선택 시 설문 창 표시", async (t) => {
  const { page, dialog } = await mount(t);
  assert.equal(await page.evaluate(() => window.checkStage(1)), "survey");
  await expect(dialog.locator(".pc-survey")).toBeVisible();
});
test("UT-MD-13-02 설문 제출 시 확인 화면 표시", async (t) => {
  const { page, dialog } = await mount(t);
  assert.equal(await page.evaluate(() => window.checkStage(2)), "review");
  await review(dialog);
  await expect(dialog.locator(".pc-review")).toBeVisible();
});
test("UT-MD-13-03 입력 내용 고치기 선택 시 설문으로 복귀", async (t) => {
  const { page, dialog } = await mount(t);
  assert.equal(await page.evaluate(() => window.checkStage(3)), "survey");
  await review(dialog);
  await dialog.getByRole("button", { name: "입력 내용 고치기" }).click();
  await expect(dialog.locator(".pc-survey")).toBeVisible();
});
test("UT-MD-13-04 설문을 접으면 채팅 입력 가능", async (t) => {
  const { page, dialog } = await mount(t);
  await fold(dialog);
  await page.getByTestId("chat-input").fill("상담을 이어갈게요");
  await expect(page.getByTestId("chat-input")).toHaveValue("상담을 이어갈게요");
});
test("UT-MD-13-05 설문 재개 시 작성 중인 예산 유지", async (t) => {
  const { page, dialog } = await mount(t);
  await fill(dialog);
  await fold(dialog);
  await page.getByRole("button", { name: "설문 계속 작성" }).click();
  await expect(dialog.locator("#pc-budget")).toHaveValue("1,000,000");
});
test("UT-MD-13-06 채팅 요청에 설문 조건 포함", async (t) => {
  const { page, dialog } = await mount(t);
  await fill(dialog);
  await fold(dialog);
  await page.getByTestId("chat-input").fill("설문지에 적었잖아요");
  const [sent] = await Promise.all([
    page.waitForRequest(
      (r) => r.method() === "POST" && r.url().endsWith("/messages"),
    ),
    page.getByTestId("chat-send").click(),
  ]);
  const { budget, purposes } = sent.postDataJSON().survey;
  assert.deepEqual(
    { budget, purposes },
    { budget: 1000000, purposes: ["video"] },
  );
});
test("UT-MD-13-07 설계 요청의 추가 질문을 확인 창에 표시", async (t) => {
  const { dialog } = await mount(t);
  await review(dialog);
  await dialog.locator(".pc-review .pc-primary").click();
  await expect(dialog.getByRole("alert")).toHaveText(question);
});
