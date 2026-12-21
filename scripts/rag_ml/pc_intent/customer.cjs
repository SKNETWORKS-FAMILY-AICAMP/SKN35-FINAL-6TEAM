// 실제 React 고객 화면과 루프백 상담 API를 같은 게스트 세션에서 검사한다.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const root = path.resolve(__dirname, "../../../frontend");
const frontend = require("node:module").createRequire(path.join(root, "package.json"));
const { chromium } = frontend("playwright");
const { createServer } = frontend("vite");

async function inspect(browser, origin, scenario, revise) {
  const page = await browser.newPage({ baseURL: origin, viewport: { width: 1440, height: 960 } });
  const started = Date.now();
  const elapsed = () => Math.round((Date.now() - started) / 10) / 100;
  const emit = (data) => console.log(JSON.stringify({ case: scenario.id, seconds: elapsed(), ...data }));
  const requests = [],
    errors = [];
  let stage = "입장";
  page.setDefaultTimeout(120000);
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (/\/(?:confirm|purchases)(\/|$)/.test(url.pathname)) {
      errors.push("승인·주문 요청");
      return route.abort();
    }
    return route.continue();
  });
  page.on("response", (response) => {
    const req = response.request();
    const url = new URL(response.url());
    if (!url.pathname.startsWith("/api/pc-consult/sessions") || req.method() !== "POST") return;
    const endpoint = url.pathname.split("/").at(-1);
    const body = req.postDataJSON();
    const record = { endpoint, body, path: url.pathname };
    requests.push(record);
    record.ready = response
      .json()
      .then((data) => {
        record.data = data;
        if (!response.ok()) errors.push(endpoint + " " + response.status() + " " + data.detail);
        const first = data.passed?.find((c) => c.recommended);
        emit({
          endpoint,
          status: response.status(),
          category: body?.category,
          budget: body?.survey?.budget,
          action: data.action,
          answer: data.text,
          first: first?.part.name,
          validation: first?.validation.status,
          criteria: data.passed && !first ? data.criteria?.slice(0, 2) : undefined,
          detail: data.detail,
        });
      })
      .catch((e) => errors.push(e.message));
  });
  const sync = async () => {
    await Promise.all(requests.map((r) => r.ready));
    assert.deepEqual(errors, []);
  };
  async function say(text) {
    await page.getByTestId("chat-input").fill(text);
    await page.getByTestId("chat-send").click();
  }
  const alert = page.locator(".pc-app [role=alert], .chat .error, .pc-empty").first();
  async function visible(locator) {
    await locator.or(alert).first().waitFor({ state: "visible", timeout: 240000 });
    await sync();
    if (await alert.isVisible()) throw Error(await alert.innerText());
    assert(await locator.isVisible(), stage);
  }
  async function draft(budget) {
    const table = page.locator(".pc-quote-table");
    await visible(table);
    const rows = requests.filter((r) => r.endpoint === "quotes");
    const { data: q, body } = rows.at(-1);
    const sessions = requests.filter((r) => r.endpoint === "sessions");
    assert.equal(sessions.length, 1);
    const session = sessions[0].data.session_id;
    assert(requests.every((r) => r.endpoint === "sessions" || r.path.includes("/" + session + "/")));
    assert.equal(q.consultation_id, session);
    assert.equal(q.status, "DRAFT");
    assert.equal(q.currency, "KRW");
    const v = q.validation;
    assert.equal(v.basis, "api");
    assert.equal(v.status, "PASS");
    assert.equal(v.workflow_status, "completed");
    assert(v.checks.length && v.checks.every((c) => c.status === "PASS"));
    const memory = v.checks.filter((c) => c.code === "RAM_QVL");
    assert.equal(memory.length, 1);
    assert(memory[0].sources.some((s) => s.title.trim() && new URL(s.url).protocol === "https:"));
    assert.equal(body.survey.budget, budget);
    assert.equal(
      q.items.reduce((total, p) => total + p.quantity * p.unit_price, 0),
      q.total_amount,
    );
    assert(q.total_amount > 0 && q.total_amount <= budget);
    const plan = requests.findLast((r) => r.endpoint === "plan");
    assert.equal(
      Object.values(plan.data.allocations).reduce((a, b) => a + b, 0),
      budget,
    );
    assert.equal(plan.data.steps.length, 8);
    assert.deepEqual(Object.keys(body.selected).sort(), [...plan.data.steps].sort());
    const text = await table.innerText();
    const automatic = q.version === 1;
    const candidates = requests.slice(requests.indexOf(plan)).filter((r) => r.endpoint === "candidates");
    for (const [category, id] of Object.entries(body.selected)) {
      const item = q.items.find((p) => p.category === category && p.part_id === id);
      const option = candidates
        .findLast((r) => r.body.category === category)
        ?.data.passed.find((c) => c.part.part_id === id);
      assert(
        item &&
          option &&
          option.part.source_key === item.source_key &&
          item.unit_price === option.part.current_price,
        category,
      );
      assert.equal(option.validation.status, "PASS");
      assert(
        option.validation.checks.length &&
          option.validation.checks.every((c) => c.status === "PASS" || c.status === "PENDING"),
      );
      if (automatic) {
        assert(option.recommended && option.reason.trim(), category);
        const rank = option.validation.checks.find((c) => c.code === "DESIGN_RANK" && c.status === "PASS");
        assert(
          rank?.sources.some((s) => s.title.trim() && new URL(s.url).protocol === "https:"),
          category,
        );
      }
      assert(text.includes(item.part_name_snapshot), category);
      assert(text.includes(item.unit_price.toLocaleString("ko-KR")), category);
    }
    assert(
      (await page.locator(".pc-quote-document-amount").innerText()).includes(
        q.total_amount.toLocaleString("ko-KR"),
      ),
    );
    const reasons = table.getByText("추천 이유와 출처 보기", { exact: true });
    if (automatic) assert.equal(await reasons.count(), plan.data.steps.length);
    else assert(await reasons.count());
    const reason = table.locator("details").filter({ hasText: "추천 이유와 출처 보기" }).first();
    await reasons.first().click();
    await reason.locator('a[href^="https://"]').first().waitFor({ state: "visible", timeout: 5000 });
    await reasons.first().click();
    await table.getByText("메모리 호환 근거 보기").click();
    assert(await table.locator('a[href^="https://"]:visible').count());
    await table.getByText("메모리 호환 근거 보기").click();
    emit({
      draft: rows.length,
      version: q.version,
      proofs: await reasons.count(),
      status: v.status,
      checks: v.checks.length,
      amount: q.total_amount,
      budget,
      items: q.items.length,
      board: q.items.find((p) => p.category === "motherboard").part_name_snapshot,
    });
    return q;
  }
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "개인용", exact: true }).click();
    await page.getByRole("button", { name: "로그인 없이 PC 상담 시작" }).click();
    stage = "자유 질문";
    const chat = page.waitForResponse(
      (r) => r.url().endsWith("/messages") && r.request().method() === "POST",
    );
    await say("조립 PC 상담은 처음이에요. 견적을 받으려면 어떤 정보를 준비하면 될까요?");
    const first = await (await chat).json();
    assert(first.text?.trim() && !first.action);
    await page
      .getByTestId("chat-assistant")
      .filter({ hasText: first.text.slice(0, 12) })
      .last()
      .waitFor();
    stage = "자유 대화와 예산 질문";
    await say(scenario.opening);
    await visible(page.locator("#pc-budget"));
    assert.equal(await page.locator("#pc-budget").inputValue(), "");
    assert((await page.locator(".screen-command-feedback").innerText()).includes("예산"));
    assert.equal(requests.filter((r) => r.endpoint === "plan").length, 0);
    stage = "설계와 추천";
    await say(scenario.answer);
    await visible(page.getByTestId("pc-candidate").first());
    assert(await page.locator(".pc-recommended").count(), "첫 후보 추천 누락");
    const plan = requests.find((r) => r.endpoint === "plan");
    for (const key of ["purposes", "budget", "frameRate", "resolution", "workScale"])
      assert.deepEqual(plan.body.survey[key], scenario.survey[key], key);
    assert(await page.locator('.pc-recommended a[href^="https://"]').count());
    stage = "추천 위임과 견적";
    await say(scenario.delegation);
    const quote = await draft(scenario.survey.budget);
    assert(
      requests.some((r) => r.endpoint === "messages" && r.data.action === "apply_recommended_build"),
      "상담 서버의 추천 위임 누락",
    );
    if (revise) {
      stage = "견적 후 자유 질문";
      const ask = page.waitForResponse(
        (r) => r.url().endsWith("/messages") && r.request().method() === "POST",
      );
      await say("지금 견적에서 처음 말씀드린 본체 예산이 얼마였죠?");
      const answer = await (await ask).json();
      assert(answer.text?.trim() && !answer.action);
      await page
        .getByTestId("chat-assistant")
        .filter({ hasText: answer.text.slice(0, 12) })
        .last()
        .waitFor();
      assert(
        answer.text.replaceAll(",", "").includes(String(scenario.survey.budget) + "원") ||
          answer.text.includes(String(scenario.survey.budget / 10000) + "만"),
        "예산 회상 불일치",
      );
      let current = quote;
      for (const [category, label] of [
        ["storage", "저장장치"],
        ["motherboard", "메인보드"],
      ]) {
        stage = "다른 " + label + " 선택";
        const previous = current.items.find((i) => i.category === category);
        await page.getByRole("button", { name: label + " 변경 요청" }).click();
        await page.getByRole("button", { name: "설계팀에 변경 요청" }).click();
        await visible(page.getByTestId("pc-candidate").first());
        const options = requests.findLast(
          (r) => r.endpoint === "candidates" && r.body.category === category,
        ).data.passed;
        const other = options.find(
          (c) =>
            c.part.part_id !== previous.part_id &&
            c.validation.status === "PASS" &&
            c.validation.checks.every((check) => check.status === "PASS" || check.status === "PENDING"),
        );
        assert(other, "다른 검증 완료 " + label + " 후보 없음");
        const target = page.getByRole("button", { name: other.part.name + " 선택", exact: true }).first();
        await target.click({ timeout: 5000 });
        const updated = await draft(scenario.survey.budget);
        assert.equal(updated.items.find((p) => p.category === category).part_id, other.part.part_id);
        assert.equal(updated.version, current.version + 1);
        emit({ changed: label, before: previous.part_name_snapshot, after: other.part.name });
        current = updated;
      }
      stage = "예산 변경과 재설계";
      const changed = scenario.survey.budget + 335000;
      const replanned = page.waitForResponse((r) => r.url().endsWith("/plan"));
      await say(
        "본체 예산을 " +
          Math.floor(changed / 10000) +
          "만 " +
          (changed % 10000) / 1000 +
          "천 원으로 변경해서 다시 설계해 주세요.",
      );
      await replanned;
      await draft(changed);
      const reply = requests.findLast((r) => r.endpoint === "messages").data;
      assert(!/[?？]|까요/.test(reply.text), "재설계 중 재질문");
    }
    await sync();
    emit({ result: "PASS" });
    return true;
  } catch (e) {
    emit({
      result: "FAIL",
      stage,
      error: e.message.slice(0, 440),
      screen: (
        await page
          .locator("body")
          .innerText()
          .catch(() => "")
      ).slice(-520),
    });
    return false;
  } finally {
    await page.close();
  }
}

async function main() {
  const [port, ...names] = process.argv.slice(2);
  assert(/^\d+$/.test(port) && +port > 0 && +port <= 65535, "검수용 루프백 API 포트를 지정하세요.");
  const scenarios = JSON.parse(
    execFileSync(process.execPath, [path.join(__dirname, "rehearsal.cjs")], { encoding: "utf8" }),
  );
  assert(names.every((n) => scenarios.some((s) => s.id === n)));
  const cases = scenarios.filter((s) => !names.length || names.includes(s.id));
  process.env.VITE_API_PROXY_TARGET = "http://127.0.0.1:" + port;
  const server = await createServer({
    root,
    server: { host: "127.0.0.1", port: 0, strictPort: false, watch: null, hmr: false, open: false },
    logLevel: "error",
  });
  let browser;
  try {
    await server.listen();
    browser = await chromium.launch({
      channel: process.env.PLAYWRIGHT_CHANNEL || "chrome",
      headless: true,
    });
    const origin = "http://127.0.0.1:" + server.httpServer.address().port;
    for (const scenario of cases) {
      if (!(await inspect(browser, origin, scenario, scenario.id === "fhd"))) process.exitCode = 1;
    }
  } finally {
    await browser?.close();
    await server.close();
  }
}
main().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
