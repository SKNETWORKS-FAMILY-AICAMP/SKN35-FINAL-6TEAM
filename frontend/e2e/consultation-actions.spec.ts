import { fixtureParts } from "../src/features/pc-consult/fixtures/demoSnapshot.fixture";
import { expect, test, type Page } from "@playwright/test";

async function sayOrType(page: Page, text: string, speech: boolean | "start" = false) {
  if (!speech) {
    const input = page.getByTestId("chat-input");
    await input.fill(text);
    await input.press("Enter");
    return;
  }
  if (speech === "start")
    await page.getByRole("button", { name: "마이크 켜기", exact: true }).click();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.dataset.listening))
    .toBe("yes");
  await page.evaluate(
    (text) => window.dispatchEvent(new CustomEvent("test-speech", { detail: text })),
    text,
  );
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    class Recognition {
      onresult?: (event: { results: { isFinal: boolean; 0: { transcript: string } }[] }) => void;
      receive = (event: Event) =>
        this.onresult?.({
          results: [{ isFinal: true, 0: { transcript: (event as CustomEvent<string>).detail } }],
        });
      start() {
        document.documentElement.dataset.listening = "yes";
        window.addEventListener("test-speech", this.receive);
      }
      abort() {
        delete document.documentElement.dataset.listening;
        window.removeEventListener("test-speech", this.receive);
      }
    }
    Object.defineProperty(window, "SpeechRecognition", { value: Recognition });
  });
});

test("PC 음성·채팅·버튼이 같은 구성으로 견적 승인과 모의 결제까지 이어진다", async ({ page }) => {
  test.setTimeout(180000);
  await page.goto("/?demo&pace=300");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await sayOrType(page, "나 새 컴퓨터 맞추고 싶어", "start");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("checkbox", { name: /고사양 게임/ }).check();
  await sayOrType(page, "예산은 150만 원");
  for (let i = 0; i < 8; i++) {
    const card = page.locator(".pc-candidate.pc-recommended").first();
    await expect(card).toBeVisible({ timeout: 30000 });
    const name = await card.locator("h3").innerText();
    if (i === 1) await card.getByRole("button").click();
    else await sayOrType(page, i === 0 ? name + " 고르자" : "추천 부품으로 하자", i === 0);
    await expect(
      page.locator(".pc-candidate").getByRole("heading", { name, exact: true }),
    ).toHaveCount(0);
    if (i < 7) await expect(page.locator(".pc-build-list")).toContainText(name);
  }
  await expect(page.getByRole("button", { name: "이 견적으로 확정" })).toBeEnabled({
    timeout: 30000,
  });
  const steps = page.getByRole("navigation", { name: "부품 구성 순서" });
  const originalTotal = await page.locator(".pc-quote-total strong").innerText();
  await sayOrType(page, "남은 예산 얼마예요?");
  await expect(page.getByText(/^견적 합계는 ₩/).last()).toContainText(originalTotal);
  await expect(page.locator(".pc-quote-total strong")).toHaveText(originalTotal);
  await expect(page.getByRole("button", { name: /상향 후보 보기/ })).toHaveCount(0);
  await steps.getByRole("button", { name: /저장장치/ }).click();
  await expect(page.getByRole("heading", { name: "저장장치, 다시 골라 주세요." })).toBeVisible();
  await page.getByRole("button", { name: /견적으로 돌아가기/ }).click();
  for (const message of ["gpu성능을 높이고 싶어", "90만원이 남았으니까 gpu나 cpu성능을 올려보자"]) {
    await sayOrType(page, message);
    await expect(page.getByRole("heading", { name: "GPU, 다시 골라 주세요." })).toBeVisible();
    const reply = page.getByText(/하나만 바꾸면 GPU 최대/).last();
    await expect(reply).toContainText(originalTotal);
    if (message.includes("cpu")) await expect(reply).toContainText("또는 CPU 최대");
    await expect(page.getByText(/시연 자료에서는 성능 향상/)).toBeVisible();
    await expect(page.locator(".pc-candidate.pc-recommended")).toHaveCount(0);
    await expect(page.getByRole("button", { name: /상향 후보 보기/ })).toHaveCount(0);
    await steps.getByRole("button", { name: /CPU$/ }).click();
    await expect(page.getByRole("heading", { name: "CPU, 다시 골라 주세요." })).toBeVisible();
    await sayOrType(page, "SSD");
    await expect(steps.locator('[aria-current="step"]')).toContainText("저장장치");
    await page.getByRole("button", { name: /견적으로 돌아가기/ }).click();
    await expect(page.locator(".pc-quote-total strong")).toHaveText(originalTotal);
    await expect(page.getByRole("button", { name: "이 견적으로 확정" })).toBeEnabled();
  }
  await sayOrType(page, "승인할게");
  if (await dialog.getByRole("checkbox").isVisible()) await sayOrType(page, "조건에 동의할게");
  await expect(page.getByRole("heading", { name: "선택하신 견적을 승인했어요." })).toBeVisible();
  // 말로 한 결제는 한 번 더 묻고, 분명한 '네'에만 실행한다.
  const feedback = page.locator(".screen-command-feedback");
  const paid = page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" });
  await sayOrType(page, "결제할게", true);
  await expect(feedback).toContainText("정말 이 견적으로 결제할까요?");
  await sayOrType(page, "아니요", true);
  await expect(feedback).toContainText("결제하지 않았어요.");
  await expect(paid).toHaveCount(0);
  // 평소 음성 엔진이 바로 처리하는 '잠깐만요'도 묻는 동안에는 거절로 받는다.
  await sayOrType(page, "결제할게", true);
  await expect(feedback).toContainText("정말 이 견적으로 결제할까요?");
  await sayOrType(page, "잠깐만요", true);
  await expect(feedback).toContainText("결제하지 않았어요.");
  await expect(paid).toHaveCount(0);
  await sayOrType(page, "결제할게", true);
  await expect(feedback).toContainText("정말 이 견적으로 결제할까요?");
  await sayOrType(page, "네", true);
  await expect(paid).toBeVisible();
});

test("대화로 확인한 방과 보유 가구가 설문에 반영되고 추천 세 개가 방에 미리 보인다", async ({
  page,
}) => {
  const products = [
    { role: "bed", name: "VIHALS Day-bed frame", product_type: "Day-bed frame" },
    {
      role: "wardrobe",
      name: "JONAXEL Wardrobe combination",
      product_type: "Wardrobe combination",
    },
    { role: "sofa", name: "KIVIK 3-seat sofa", product_type: "3-seat sofa" },
  ].map((p) => ({
    ...p,
    sku: p.role,
    source_url: `https://example.test/products/${p.role}`,
    image_url: null,
    color: "white",
    stock: 1,
    price: 100000,
    width_mm: 1200,
    depth_mm: 600,
    height_mm: 850,
  }));
  const prompt = "먼저 단위가 무엇인지 알려 주세요(600×700 mm인지, cm인지, 또는 다른 단위인지).";
  const first = "방크기는 600,700 정도 되고 책상이랑 의자는 집에 있어.";
  const second =
    "당연히 cm지. 그리고 난 침대, 옷장, 소파를 사고 싶어. 전체적인 예산은 500만원정도야";
  await page.route("**/api/customers/interior/session", (r) =>
    r.fulfill({
      json: { login_id: "fixture-customer", company_id: 12, company_name: "가상 가구점" },
    }),
  );
  await page.route("**/api/interior-consult/sessions/*/messages", (r) =>
    r.fulfill({ json: { messages: [], memory: null } }),
  );
  await page.route("**/api/interior-consult/products**", (r) =>
    r.fulfill({
      json: {
        items: products.filter(
          (p) => p.role === new URL(r.request().url()).searchParams.get("role"),
        ),
        price_note: null,
      },
    }),
  );
  let release!: () => void;
  const replyReady = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/interior-consult/messages", async (route) => {
    const { question, screen_note } = route.request().postDataJSON();
    const screen = JSON.parse(screen_note);
    expect(screen.owned_mm).toEqual({ desk: {}, chair: {} });
    if (question === first) {
      expect(screen.room_mm).toEqual([6000, 7000]);
      return route.fulfill({
        json: {
          kind: "consultation",
          text: prompt,
          sources: [],
          memory: { requirements: { active: true }, basket: { categories: [] } },
        },
      });
    }
    expect(question).toBe(second);
    expect(screen).toMatchObject({
      room_mm: [6000, 7000],
      budget_krw: 5000000,
      wanted: ["bed", "wardrobe", "sofa"],
      selected_skus: {},
      recommendation: "preview",
    });
    await replyReady;
    return route.fulfill({
      json: {
        kind: "quote",
        text: "침대와 옷장, 소파를 추천해요.",
        sources: products.map((p) => ({ title: p.name, url: p.source_url })),
        memory: {
          requirements: { active: true, room_mm: [6000, 7000] },
          basket: { categories: screen.wanted, budget: 5000000 },
        },
      },
    });
  });
  await page.goto("/?storefront=interior#workspace");
  const input = page.getByLabel("채팅 입력");
  await sayOrType(page, first, "start");
  await expect(page.getByTestId("chat-log")).toContainText(prompt);
  for (const name of ["책상", "의자"])
    await expect(
      page.locator(".ic-roles li", { hasText: name }).getByRole("button", { name: "집에 있어요" }),
    ).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("room-width")).toHaveValue("600");
  await input.fill(second);
  await input.press("Enter");
  await expect(page.getByRole("button", { name: "1 방" })).toBeEnabled();
  await page.getByRole("button", { name: "1 방" }).click();
  await expect(page.getByTestId("room-width")).toHaveValue("600");
  await expect(page.getByTestId("room-depth")).toHaveValue("700");
  await expect(page.getByLabel("가구에 쓸 돈")).toHaveValue("5,000,000");
  for (const name of ["침대", "옷장", "소파"])
    await expect(
      page.locator(".ic-roles li", { hasText: name }).getByRole("button", { name: "살 거예요" }),
    ).toHaveAttribute("aria-pressed", "true");
  release();
  const offers = page.getByRole("region", { name: "상담 추천 가구" });
  await expect(offers.getByRole("button")).toHaveCount(3);
  await expect(
    page.getByLabel(/가로 600cm 세로 700cm 방, 가구 3개, 추천 배치 미리보기/),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "4 견적" })).toBeDisabled();
  await page.getByRole("button", { name: "가구 고르기", exact: true }).click();
  await input.fill("KIVIK 선택");
  await input.press("Enter");
  await expect(page.getByText(/선택한 가구 · KIVIK/)).toBeVisible();
  await expect(offers.getByRole("button")).toHaveCount(2);
});

for (const bulk of [false, true])
  test(
    bulk
      ? "인테리어 상담 추천을 말로 수락하면 검증한 가구가 견적에 담긴다"
      : "인테리어 화면 순서로 선택한 상품과 승인·구매의 세션 및 금액이 같다",
    async ({ page }) => {
      const customer = { login_id: "fixture", company_id: 12, company_name: "시험 가구점" };
      const purchases: unknown[] = [];
      const approvals: unknown[] = [];
      await page.route("**/api/customers/interior/session", (route) =>
        route.fulfill({ json: customer }),
      );
      await page.route("**/api/interior-consult/sessions/*/messages", (route) =>
        route.fulfill({ json: { messages: [] } }),
      );
      const delegate = "남은 가구까지 전부 맡길게요";
      const priceQuestion = "지금 보여준 조합 가격이 얼마예요?";
      await page.route("**/api/interior-consult/messages", (route) => {
        const { question, screen_note } = route.request().postDataJSON();
        if (question === delegate || question === priceQuestion)
          expect(JSON.parse(screen_note)).toMatchObject({
            recommendation: "interpret",
            offered_skus: { desk: "desk-2" },
          });
        return route.fulfill({
          json: {
            kind: question === priceQuestion ? "consultation" : "quote",
            text:
              question === priceQuestion ? "상품 합계는 2만 원입니다." : "방 조건을 확인했습니다.",
            action: question === delegate ? "apply_recommended_build" : null,
            sources: bulk
              ? [{ title: "시험 책상 2", url: "https://example.test/furniture/2" }]
              : [],
            memory: {},
          },
        });
      });
      await page.route("**/api/interior-consult/products**", (route) =>
        route.fulfill({
          json: {
            items: [1, 2].map((n) => ({
              role: "desk",
              sku: "desk-" + n,
              name: "시험 책상 " + n,
              color: "white",
              product_type: null,
              image_url: null,
              source_url: "https://example.test/furniture/" + n,
              price: 10000 * n,
              width_mm: 800,
              depth_mm: 500,
              height_mm: 700,
              stock: 1,
            })),
          },
        }),
      );
      await page.route("**/api/interior-consult/quotes/confirm", (route) => {
        const body = route.request().postDataJSON();
        approvals.push(body);
        return route.fulfill({ json: body.quote_id });
      });
      await page.route("**/api/interior-consult/purchases", (route) => {
        purchases.push(route.request().postDataJSON());
        return route.fulfill({ json: {} });
      });
      await page.goto("/?storefront=interior#workspace");
      if (bulk) {
        await sayOrType(page, "300,600");
        await expect(page.getByTestId("room-width")).toHaveValue("300");
        await sayOrType(page, "책상 30만 원 안에서");
      } else await sayOrType(page, "방 330×420, 책상 30만 원 안에서");
      const second = page
        .getByTestId("candidate")
        .filter({ has: page.locator('h3[title="시험 책상 2"]') });
      await expect(second).toBeVisible();
      const price = await second.locator(".ic-card-side > strong").innerText();
      const name = await second.locator("h3").getAttribute("title");
      if (bulk) {
        await expect(
          page.getByRole("region", { name: "상담 추천 가구" }).getByRole("button"),
        ).toHaveCount(1);
        await sayOrType(page, priceQuestion);
        await expect(page.getByTestId("chat-log")).toContainText("상품 합계는 2만 원입니다.");
        await expect(page.getByTestId("quote-total")).toHaveCount(0);
        await sayOrType(page, delegate, "start");
      } else {
        await sayOrType(page, "두 번째 책상으로 하자", "start");
        await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
        await expect(page.locator(".screen-command-feedback")).toContainText(name!);
        await page.getByRole("button", { name: "이대로 견적 보기" }).click();
      }
      await expect(page.getByTestId("quote-total")).toHaveText(price);
      await sayOrType(page, "결제할게");
      expect(purchases).toHaveLength(0);
      if (bulk) {
        // 말로 한 승인도 한 번 더 묻는다. 글로 한 승인(아래)은 묻지 않고 바로 실행한다.
        await sayOrType(page, "견적 저장해 줘", true);
        await expect(page.locator(".screen-command-feedback")).toContainText(
          "정말 이 견적을 저장할까요?",
        );
        expect(approvals).toHaveLength(0);
        await sayOrType(page, "네", true);
      } else await sayOrType(page, "이 견적 승인할게");
      await expect(page.getByTestId("quote-confirmed")).toBeVisible();
      await page.getByRole("button", { name: "결제하기", exact: true }).click();
      await sayOrType(page, "결제할게", true);
      await expect(page.locator(".screen-command-feedback")).toContainText(
        "정말 이 견적으로 결제할까요?",
      );
      expect(purchases).toHaveLength(0);
      await sayOrType(page, "네", true);
      await expect(
        page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" }),
      ).toBeVisible();
      expect(approvals).toHaveLength(1);
      expect(purchases).toEqual(approvals);
      expect(purchases[0]).toMatchObject({
        session_id: expect.any(String),
        quote_id: expect.any(String),
        items: [
          {
            role: "desk",
            sku: "desk-" + name!.at(-1),
            unit_price: Number(price.replace(/\D/g, "")),
          },
        ],
      });
    },
  );

for (const [mode, title] of [
  [
    "manual",
    "PC 고객의 승인·구매는 화면에 고른 후보와 같은 세션·견적을 사용하고 저장 실패를 재시도한다",
  ],
  ["stale", "늦게 도착한 위임 응답은 고객이 직접 바꾼 부품 화면에서 실행하지 않는다"],
  ["semantic", "현재 후보에서 음성으로 선택을 위임하면 모델 응답으로 추천 구성 견적을 연다"],
  ["delegate", "PC 상담 추천 전체 구성은 검색 근거와 호환성 검증을 거쳐 견적으로 이동한다"],
  ["recommended", "PC 추천 수락은 채팅과 음성으로 표시된 추천 부품을 고르고 견적 초안을 갱신한다"],
] as const)
  test(title, async ({ page }) => {
    const bulk = mode !== "manual";
    let retryGpu = mode === "semantic";
    const id = "pc-mixed-session";
    const cpus = fixtureParts.filter((p) => p.category === "cpu").slice(0, 2);
    const selected = cpus[1];
    const gpu = fixtureParts.find(
      (p) => p.category === "gpu" && p.current_price && p.current_price <= 2000000,
    )!;
    const validation = {
      status: "PASS",
      checks: [
        {
          code: "DESIGN_RANK",
          status: "PASS",
          message: "시험 검색 근거",
          sources: [{ title: "시험 근거", url: "https://example.test/spec" }],
        },
      ],
      basis: "api",
    };
    const quoteId = "mixed-quote";
    const quoteFor = (cpu: typeof selected, version: number) => {
      const parts = bulk ? [gpu, cpu] : [cpu];
      return {
        quote_id: quoteId,
        consultation_id: id,
        version,
        status: "DRAFT",
        currency: "KRW",
        created_at: new Date().toISOString(),
        total_amount: parts.reduce((sum, p) => sum + p.current_price!, 0),
        validation: {
          ...validation,
          workflow_status: "completed",
          checks: [
            {
              code: "RAM_QVL",
              status: "PASS",
              message: "시험 조합의 메모리 검증",
              sources: [{ title: "시험 호환표", url: "https://example.test/qvl" }],
            },
          ],
        },
        items: parts.map((p) => ({
          part_id: p.part_id,
          source_key: p.source_key,
          category: p.category,
          part_name_snapshot: p.name,
          unit_price: p.current_price!,
          quantity: 1,
        })),
      };
    };
    const customer = { login_id: "fixture", company_id: 11, company_name: "시험 PC점" };
    let chatPosts = 0;
    let releaseDecision: () => void = () => {};
    const pendingDecision = new Promise<void>((resolve) => {
      releaseDecision = resolve;
    });
    let approved = 0,
      attempts = 0;
    await page.route("**/api/customers/pc/session", (r) => r.fulfill({ json: customer }));
    await page.route("**/api/pc-consult/sessions", (r) => r.fulfill({ json: { session_id: id } }));
    await page.route("**/api/pc-consult/sessions/" + id + "/**", async (r) => {
      const url = new URL(r.request().url()).pathname;
      if (url.endsWith("/stream"))
        return r.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
      if (url.endsWith("/messages")) {
        if (r.request().method() === "POST") {
          chatPosts++;
          if (mode === "semantic" || mode === "stale") {
            if (mode === "stale") await pendingDecision;
            return r.fulfill({
              json: {
                text: "검증합니다.",
                sources: [],
                action: "apply_recommended_build",
                messages: [
                  {
                    id: 2,
                    role: "assistant",
                    content: "검증합니다.",
                    sources: [],
                    created_at: new Date().toISOString(),
                  },
                ],
              },
            });
          }
          return r.fulfill({ status: 503, json: { detail: "시험 상담 응답 실패" } });
        }
        return r.fulfill({ json: [] });
      }
      const body = r.request().postDataJSON();
      if (url.endsWith("/plan")) {
        expect(body.survey).toMatchObject({
          budget: bulk ? 5000000 : 1500000,
          purposes: ["gaming"],
        });
        return r.fulfill({
          json: {
            steps: bulk ? ["cpu", "gpu"] : ["cpu"],
            reasons: {},
            criteria: [],
            allocations: { cpu: bulk ? 1100000 : 1500000, gpu: 400000 },
          },
        });
      }
      if (url.endsWith("/rebalance")) {
        expect(body).toMatchObject({
          category: "gpu",
          amount: 2000000,
          survey: { budget: 5000000 },
        });
        return r.fulfill({
          json: {
            allocations: { cpu: 3000000, gpu: 2000000 },
            alternatives: [],
            feasible: true,
            beforeTotal: 5000000,
            afterTotal: 5000000,
            explanation: "시험 배분",
          },
        });
      }
      if (url.endsWith("/candidates") && body.category === "gpu") {
        expect(body.budget).toBe(2000000);
        if (retryGpu) {
          retryGpu = false;
          return r.fulfill({ status: 503, json: { detail: "시험 GPU 조회 일시 오류" } });
        }
      }
      if (url.endsWith("/candidates"))
        return r.fulfill({
          json: {
            basis: "api",
            passed: (body.category === "gpu" ? [gpu] : cpus).map((part) => ({
              part,
              validation,
              reason: "시험 검색 근거",
              recommended:
                part === (body.note === "시험 대안" ? cpus[0] : selected) || part === gpu,
            })),
            needsReview: [],
            criteria: [],
            sortLabel: "시험 순서",
            rejectedCount: 0,
            missingColorCount: 0,
          },
        });
      if (url.endsWith("/quotes")) {
        const cpu = body.version === 2 ? cpus[0] : selected;
        expect(body.selected).toEqual({
          cpu: cpu.part_id,
          ...(bulk ? { gpu: gpu.part_id } : {}),
        });
        return r.fulfill({ json: quoteFor(cpu, body.version) });
      }
      if (url.endsWith("/quotes/1/confirm")) {
        expect(body.quote_id).toBe(quoteId);
        approved++;
        return r.fulfill({
          json: {
            storage: "session",
            message: "시험 승인",
            quote: { ...quoteFor(selected, 1), status: "CONFIRMED" },
          },
        });
      }
      if (url.endsWith("/purchases")) {
        expect(body).toEqual({ quote_id: quoteId });
        attempts++;
        return attempts === 1
          ? r.fulfill({ status: 503, json: { detail: "시험 저장 실패" } })
          : r.fulfill({ json: {} });
      }
      return r.abort();
    });
    await page.goto("/?storefront=pc#workspace");
    await sayOrType(
      page,
      bulk
        ? "나 500만원 선에서 고성능게임을 하고 싶은데 이에 알맞은 부품 추천해줘"
        : "150만 원 안에서 게임용 PC 맞춰줘",
    );
    await expect(page.getByRole("heading", { name: selected.name, exact: true })).toBeVisible();
    if (bulk) {
      await sayOrType(page, "gpu에 한 200 써도 돼");
      await expect(page.locator(".screen-command-feedback")).toContainText("2,000,000원");
      await sayOrType(page, "어 맞아");
      await expect(page.locator(".screen-command-feedback")).toContainText("적용했습니다");
      await expect(page.getByRole("heading", { name: selected.name, exact: true })).toBeVisible();
    }
    if (mode === "recommended") {
      await sayOrType(page, "컴퓨터 청소는 얼마나 자주 하면 좋을까요?");
      await expect(page.getByRole("alert").filter({ hasText: "시험 상담 응답 실패" })).toHaveCount(
        1,
      );
      await sayOrType(page, "AI가 추천해주는걸로 선택하자.");
    } else if (mode === "stale") {
      await sayOrType(page, "남은 선택은 전부 맡길게요");
      await expect.poll(() => chatPosts).toBe(1);
      const card = page
        .locator(".pc-candidate")
        .filter({ has: page.getByRole("heading", { name: selected.name, exact: true }) });
      await card.getByRole("button").first().click();
      await expect(page.locator(".pc-candidate h3").first()).toHaveText(gpu.name);
      const refresh = page.waitForResponse(
        (r) => r.url().endsWith("/candidates") && r.request().postDataJSON().category === "gpu",
      );
      releaseDecision();
      await refresh;
      await expect(page.locator(".pc-candidate h3").first()).toHaveText(gpu.name);
      await expect(page.locator(".pc-quote-table")).toHaveCount(0);
      expect([approved, attempts]).toEqual([0, 0]);
      return;
    } else if (mode === "semantic") {
      await sayOrType(page, "조건을 보고 한 대분을 대신 골라주세요", "start");
      await expect(page.getByRole("alert")).toContainText("시험 GPU 조회 일시 오류");
      await page.getByRole("button", { name: "다시 시도", exact: true }).click();
    } else {
      await sayOrType(
        page,
        bulk ? "뭐 없어 나머지는다 너가 알아서 해줘 나 이런거 잘 몰라" : "두 번째 CPU로 하자",
        "start",
      );
    }
    await expect(page.locator(".pc-quote-table")).toContainText(selected.name);
    if (mode === "recommended") {
      await expect(page.getByRole("alert").filter({ hasText: "시험 상담 응답 실패" })).toHaveCount(
        0,
      );
      await sayOrType(page, "추천한 걸로 하자");
      await expect(page.locator(".screen-command-feedback")).toContainText("이미 견적에");
      await page.getByRole("button", { name: "CPU 변경 요청" }).click();
      await page.getByRole("textbox", { name: "바라는 조건" }).fill("시험 대안");
      await page.getByRole("button", { name: "설계팀에 변경 요청" }).click();
      await expect(page.locator(".pc-recommended")).toContainText(cpus[0].name);
      await sayOrType(page, "네가 추천해 준 것으로 골라 줘", "start");
      await expect(page.locator(".pc-quote-table")).toContainText(cpus[0].name);
      await expect(page.locator(".pc-quote-table")).toContainText(gpu.name);
      expect([chatPosts, approved, attempts]).toEqual([1, 0, 0]);
      return;
    }
    if (bulk) {
      await expect(page.locator(".pc-quote-table")).toContainText(gpu.name);
      if (mode === "semantic") {
        expect([chatPosts, approved, attempts]).toEqual([1, 0, 0]);
        return;
      }
      await sayOrType(page, "1080p 로 해줘 그럼");
      await expect(page.locator(".pc-quote-table")).toContainText(gpu.name);
      await expect(page.locator(".screen-command-feedback")).toContainText("이미");
      await sayOrType(page, "견적 저장해 줘");
      await sayOrType(page, "결제해 줘", true);
      await expect(page.locator(".screen-command-feedback")).toContainText(
        "정말 이 견적으로 결제할까요?",
      );
      expect(attempts).toBe(0);
      await sayOrType(page, "네", true);
      await expect(page.getByRole("alert")).toContainText("시험 저장 실패");
      await sayOrType(page, "결제할게");
      await expect(
        page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" }),
      ).toBeVisible();
      expect(approved).toBe(1);
      expect(attempts).toBe(2);
      return;
    }
    await page.getByRole("button", { name: "이 견적으로 확정" }).click();
    // 승인 전부터 입력 중이던 문장이 새 결제 화면에서 자동으로 실행되어서는 안 된다.
    await page.getByTestId("chat-input").fill("결제할게");
    await page.getByRole("button", { name: "확인하고 견적 승인" }).click();
    await expect(page.getByRole("heading", { name: "결제할 견적을 확인해 주세요." })).toBeVisible();
    await page.getByTestId("chat-input").press("Enter");
    await expect(page.locator(".screen-command-feedback")).toContainText(
      "입력하는 동안 화면이 바뀌었습니다",
    );
    expect(attempts).toBe(0);
    await sayOrType(page, "결제할게");
    await expect(page.getByRole("alert")).toContainText("시험 저장 실패");
    await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toHaveCount(
      0,
    );
    await page.getByRole("button", { name: "결제하기", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "결제가 성공적으로 되었습니다!" })).toBeVisible();
    expect(approved).toBe(1);
    expect(attempts).toBe(2);
  });

test("PC 교체 상담은 증상과 보유 모델을 기억하고 뒤에 말한 예산으로 후보 화면을 연다", async ({
  page,
}) => {
  const session = "spoken-upgrade";
  const cpu = { ...fixtureParts.find((p) => p.category === "cpu")!, name: "AMD Ryzen 5 5600" };
  const gpu = { ...fixtureParts.find((p) => p.category === "gpu")!, name: "GeForce RTX 3060" };
  await page.route("**/api/customers/pc/session", (r) =>
    r.fulfill({ json: { login_id: "fixture", company_id: 11, company_name: "시험 PC점" } }),
  );
  await page.route("**/api/pc-consult/sessions", (r) =>
    r.fulfill({ json: { session_id: session } }),
  );
  await page.route("**/api/pc-consult/sessions/" + session + "/**", (r) => {
    const url = new URL(r.request().url());
    if (url.pathname.endsWith("/stream"))
      return r.fulfill({ contentType: "text/event-stream", body: ": test\n\n" });
    if (url.pathname.endsWith("/messages")) return r.fulfill({ json: [] });
    if (url.pathname.endsWith("/parts"))
      return r.fulfill({ json: [url.searchParams.get("category") === "cpu" ? cpu : gpu] });
    if (url.pathname.endsWith("/plan")) {
      expect(r.request().postDataJSON().survey).toMatchObject({
        mode: "replacement",
        budget: 800000,
        purposes: ["gaming"],
        problems: ["gaming"],
        owned: { gpu: { part_id: gpu.part_id }, cpu: { part_id: cpu.part_id } },
      });
      return r.fulfill({
        json: { steps: ["gpu"], allocations: { gpu: 800000 }, reasons: {}, criteria: [] },
      });
    }
    if (url.pathname.endsWith("/candidates"))
      return r.fulfill({
        json: {
          basis: "api",
          passed: [],
          needsReview: [],
          rejectedCount: 0,
          missingColorCount: 0,
          sortLabel: "시험",
          criteria: [],
        },
      });
    return r.abort();
  });
  await page.goto("/?storefront=pc#workspace");
  await sayOrType(page, "RTX 3060이랑 라이젠 5600 쓰는데 게임이 렉 걸려", "start");
  await expect(page.getByRole("dialog")).toContainText("보유");
  await sayOrType(page, "예산 80만 원");
  await expect(page.getByRole("heading", { name: /GPU 후보|그래픽카드 후보/ })).toBeVisible();
});
