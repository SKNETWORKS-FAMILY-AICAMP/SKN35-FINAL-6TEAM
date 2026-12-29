import { expect, test, type Page } from "@playwright/test";

const EXAMPLE = "/?demo&storefront=interior";
const ROLE_NAMES = { bed: "침대", desk: "책상", wardrobe: "옷장" } as const;

// 상품 사진은 판매처 주소라 시험에서는 부르지 않는다. 화면은 종류 그림으로 대신한다.
test.beforeEach(({ page }) => page.route(/ikea\.com/, (route) => route.abort()));

async function fillRoom(page: Page, width: string, depth: string) {
  await page.getByTestId("room-width").fill(width);
  await page.getByTestId("room-depth").fill(depth);
}

async function buy(page: Page, ...names: string[]) {
  for (const name of names)
    await page
      .locator(".ic-roles li", { hasText: name })
      .getByRole("button", { name: "살 거예요" })
      .click();
}

async function noSidewaysScroll(page: Page) {
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(extra).toBeLessThanOrEqual(0);
}

test("시연 주소에서도 개인 탭에서 판매점을 골라 PC 또는 가구 상담으로 들어간다", async ({
  page,
}) => {
  await page.goto("/?demo");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await expect(page.getByLabel("판매점 선택")).toHaveValue("pc");
  await expect(page.getByRole("button", { name: "개인용 시연으로 시작" })).toBeVisible();

  await page.getByLabel("판매점 선택").selectOption("interior");
  await expect(page.getByRole("button", { name: "개인용 시연으로 시작" })).toHaveCount(0);
  await page.getByLabel("아이디").fill("guest1");
  await page.getByLabel("비밀번호", { exact: true }).fill("demo-pass");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByTestId("test-data-badge")).toContainText("예시 상품 · 저장되지 않음");

  await page.getByRole("button", { name: "로그아웃" }).click();
  await expect(page.getByRole("button", { name: "개인용", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.getByLabel("판매점 선택")).toHaveValue("interior");
  await page.getByLabel("판매점 선택").selectOption("pc");
  await page.getByRole("button", { name: "개인용 시연으로 시작" }).click();
  await expect(page.locator(".pc-type-new")).toBeVisible();
  await expect(page.getByRole("button", { name: /1 방/ })).toHaveCount(0);
});

test("예시 상품으로 방, 가구, 막힌 배치 고치기, 견적까지 간다", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "개인용", exact: true }).click();
  await page.getByLabel("판매점 선택").selectOption("interior");
  await page.getByRole("button", { name: /로그인 없이 가구 상담 시작/ }).click();
  await expect(page.getByTestId("test-data-badge")).toContainText("예시 상품 · 저장되지 않음");
  await expect(page.getByRole("button", { name: "가구 고르기" })).toBeDisabled();

  await fillRoom(page, "330", "420");
  await buy(page, "침대", "책상");
  await page.getByLabel("가구에 쓸 돈").fill("300000");
  await page.getByRole("button", { name: "가구 고르기" }).click();

  await expect(page.getByRole("heading", { name: "침대 고르기" })).toBeVisible();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByRole("heading", { name: "책상 고르기" })).toBeVisible();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await expect(page.getByTestId("room-status")).toHaveText("걸리는 곳이 없습니다.");

  // 침대를 책상 자리로 옮기면 겹친다고 글로도 알려 준다.
  const desk = page.locator(".ic-step").getByRole("button", { name: /^책상 [0-9]/ });
  await desk.click();
  const left = await page.getByLabel("왼쪽 벽에서").inputValue();
  const top = await page.getByLabel("위쪽 벽에서").inputValue();
  await page
    .locator(".ic-step")
    .getByRole("button", { name: /^침대 [0-9]/ })
    .click();
  await page.getByLabel("왼쪽 벽에서").fill(left);
  await page.getByLabel("위쪽 벽에서").fill(top);
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("room-status")).not.toHaveText("걸리는 곳이 없습니다.");
  await expect(page.getByRole("heading", { name: /걸리는 곳 \d+군데/ })).toBeVisible();

  await page.getByRole("button", { name: "자동 배치" }).click();
  await expect(
    page.getByText("벽을 따라 자리를 찾는 규칙입니다. AI 추천이 아닙니다."),
  ).toBeVisible();
  await expect(page.getByTestId("room-status")).toHaveText("걸리는 곳이 없습니다.");

  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await expect(page.getByTestId("quote-total")).toContainText("원");
  await expect(page.getByText("배송비와 설치비", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await expect(page.getByTestId("quote-confirmed")).toContainText("판매점에는 보내지");

  // 새로고침해도 이어지고, 나가면 지워진다.
  await page.reload();
  await expect(page.getByRole("heading", { name: "견적", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await page.getByRole("button", { name: /로그인 없이 가구 상담 시작/ }).click();
  await expect(page.getByTestId("room-width")).toHaveValue("");
});

test("같은 의자를 두 개 고르면 방에 두 개 놓이고 견적은 단가 × 2다", async ({ page }) => {
  await page.goto(EXAMPLE);
  await fillRoom(page, "330", "420");
  await buy(page, "책상", "의자");
  const chairs = page.getByRole("group", { name: "의자 개수" });
  await expect(chairs.getByRole("button", { name: "의자 개수 줄이기" })).toBeDisabled();
  await chairs.getByRole("button", { name: "의자 개수 늘리기" }).click();
  await expect(page.getByTestId("count-chair")).toHaveText("2");
  await page.getByRole("button", { name: "가구 고르기" }).click();

  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByRole("heading", { name: "의자 고르기 · 2개" })).toBeVisible();
  await expect(page.getByTestId("candidate").first()).toContainText("× 2 =");
  await page.getByTestId("candidate").first().getByRole("button").click();

  // 첫 의자는 책상 앞에 앉고, 둘째는 따로 놓여 이름표가 붙는다.
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await expect(page.getByTestId("room-item-chair")).toBeAttached();
  await expect(page.getByTestId("room-item-chair-2")).toBeAttached();
  await expect(page.getByTestId("room-tag-chair-2")).toContainText("의자 2");
  await expect(page.getByTestId("room-tag-chair")).toHaveCount(0);
  // 고른 가구의 상품 사진 카드가 방 그림 구석에 붙고, 고른 가구를 따라 바뀐다.
  await page.getByTestId("room-tag-chair-2").click();
  await expect(page.getByTestId("photo-card")).toContainText("의자 2");

  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  const line = page.getByTestId("quote-line-chair");
  await expect(line).toContainText("× 2");
  const amount = (text: string | null) => Number(text?.replace(/[^0-9]/g, ""));
  const unit = amount((await line.locator(".ic-unit").textContent())!.split("×")[0]);
  const chairTotal = amount(await line.locator("strong").last().textContent());
  expect(chairTotal).toBe(unit * 2);
  const deskTotal = amount(
    await page.getByTestId("quote-line-desk").locator("strong").last().textContent(),
  );
  await expect(page.getByTestId("quote-total")).toHaveText(
    `${(deskTotal + chairTotal).toLocaleString("ko-KR")}원`,
  );
  await expect(page.locator(".ic-total")).toContainText("가구 3개 합계");
});

test("글쇠만으로 가구를 고르고 화면에서 누른 쪽으로 옮긴다", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(EXAMPLE);
  await fillRoom(page, "330", "420");
  await buy(page, "침대");
  await page.getByRole("button", { name: "가구 고르기" }).press("Enter");
  await page.getByTestId("candidate").first().getByRole("button").press("Enter");
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();

  const tag = page.getByTestId("room-tag-bed");
  for (const turn of [false, true]) {
    if (turn) await page.getByRole("button", { name: "시점 돌리기" }).press("Enter");
    await tag.focus();
    const before = (await tag.boundingBox())!;
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect
      .poll(async () => {
        const after = (await tag.boundingBox())!;
        return after.x - before.x + (after.y - before.y);
      })
      .toBeGreaterThan(0);
  }
  await page.keyboard.press("r");
  await expect(tag).toBeFocused();
});

test("문과 창이 같은 벽에서 겹치지 않게 하고, 겹치면 고칠 자리를 알려 준다", async ({ page }) => {
  await page.goto(EXAMPLE);
  await fillRoom(page, "300", "400");
  await buy(page, "침대");
  const door = page.locator(".ic-details").first();
  const alert = page.locator(".ic-step [role='alert']");
  await door.locator("summary").click();
  // 창이 있는 벽으로 옮기면 겹치지 않는 자리에 둔다.
  await door.getByText("위쪽 벽", { exact: true }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.locator(".rm-opening[data-bad]")).toHaveCount(0);

  await door.getByLabel("왼쪽 끝에서").fill("100");
  await expect(alert).toHaveText(/문과 창이 위쪽 벽에서 겹칩니다/);
  await expect(page.locator(".rm-opening[data-bad]")).toHaveCount(2);
  await expect(page.getByRole("button", { name: "가구 고르기" })).toBeDisabled();
  await door.getByRole("button", { name: "가까운 빈 자리로 옮기기" }).click();
  await expect(alert).toHaveCount(0);
  await expect(page.getByRole("button", { name: "가구 고르기" })).toBeEnabled();
});

test("배치에서 가구를 쪽으로 고르거나, 각도 칸·손잡이로 아무 각도로나 돌린다", async ({ page }) => {
  await page.goto(EXAMPLE);
  await fillRoom(page, "330", "420");
  await buy(page, "침대");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  await page.getByTestId("candidate").first().getByRole("button").click();
  // 고르자마자 그 가구 앞에 손잡이가 있다. 가구를 따로 누르지 않아도 된다.
  await expect(page.getByTestId("turn-handle")).toHaveAccessibleName("침대 돌리기");
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await expect(page.getByTestId("turn-handle")).toBeVisible();
  // 빈 바닥을 눌러 고른 것을 풀어도 첫 가구에 손잡이가 남는다.
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("turn-handle")).toBeVisible();

  await page.getByTestId("room-tag-bed").click();
  const facing = page.getByRole("group", { name: "방향: 머리를 두는 쪽" });
  const angle = page.getByTestId("angle-input");
  const handle = page.getByTestId("turn-handle");
  await facing.getByText("왼쪽", { exact: true }).click();
  await expect(facing.getByRole("radio", { name: "왼쪽" })).toBeChecked();
  await expect(angle).toHaveValue("270");
  // 돌리기 단추는 없고 손잡이만 있다. R 은 15도씩 돌린다.
  // 네 쪽 가운데 어디도 아니면 쪽 칸은 아무것도 고르지 않는다.
  await expect(page.getByTestId("turn-right")).toHaveCount(0);
  await page.getByTestId("room-tag-bed").press("r");
  await expect(angle).toHaveValue("285");
  await expect(facing.getByRole("radio", { checked: true })).toHaveCount(0);
  await page.getByTestId("room-tag-bed").press("Shift+R");
  await expect(facing.getByRole("radio", { name: "왼쪽" })).toBeChecked();
  await expect(page.getByTestId("room-status")).toHaveText("걸리는 곳이 없습니다.");

  // 각도 칸에 적으면 방 그림의 가구가 그 각도로 선다.
  await angle.fill("30");
  await expect(handle).toHaveAttribute("aria-valuenow", "30");
  await expect(page.getByTestId("room-item-bed")).toHaveAttribute(
    "style",
    /rotateZ\((30|390)deg\)/,
  );

  // 손잡이를 끌면 15도에 붙어 돈다.
  await handle.scrollIntoViewIfNeeded();
  const knob = (await handle.boundingBox())!;
  await page.mouse.move(knob.x + knob.width / 2, knob.y + knob.height / 2);
  await page.mouse.down();
  await page.mouse.move(knob.x + 140, knob.y - 90, { steps: 8 });
  await page.mouse.up();
  const turnedTo = Number(await handle.getAttribute("aria-valuenow"));
  expect(turnedTo).not.toBe(30);
  expect(turnedTo % 15).toBe(0);
  await expect(angle).toHaveValue(String(turnedTo));

  // 손잡이에서 화살표는 15도, Shift 와 함께 1도.
  await handle.focus();
  await page.keyboard.press("ArrowRight");
  await expect(handle).toHaveAttribute("aria-valuenow", String((turnedTo + 15) % 360));
  await page.keyboard.press("Shift+ArrowRight");
  await expect(handle).toHaveAttribute("aria-valuenow", String((turnedTo + 16) % 360));
});

test("창 크기와 바닥을 정하고, 방 그림에서 창을 벽을 따라 끌어 옮긴다", async ({ page }) => {
  await page.goto(EXAMPLE);
  await fillRoom(page, "300", "400");
  await page.getByTestId("window-height").fill("150");
  await page.getByTestId("window-sill").fill("60");
  await expect(page.getByText("위쪽 벽, 폭 130cm, 높이 150cm")).toBeVisible();
  // 창과 바닥에서 창까지를 더해 천장(230cm)을 넘으면 바닥에서 창까지를 줄인다.
  await page.getByTestId("window-height").fill("200");
  await expect(page.getByTestId("window-sill")).toHaveValue("30");
  await page.getByTestId("window-height").fill("250");
  await expect(page.getByText("30~230cm로 적어 주세요.")).toBeVisible();
  await page.getByTestId("window-height").fill("150");

  // 바닥 마감을 고르면 방 그림의 바닥이 바뀐다.
  await expect(page.locator(".rm-floor")).toHaveAttribute("data-floor", "oak");
  await page.getByRole("group", { name: "바닥" }).getByText("짙은 나무").click();
  await expect(page.locator(".rm-floor")).toHaveAttribute("data-floor", "walnut");

  await page.getByRole("group", { name: "창이 있는 벽" }).getByText("아래쪽 벽").click();
  await page.getByRole("button", { name: "위에서 보기" }).click();
  const tag = page.getByTestId("opening-tag-window");
  const offset = page.getByTestId("window-offset");
  const before = Number(await offset.inputValue());

  // 글쇠로는 5cm, Shift 와 함께 1cm.
  await tag.focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(offset).toHaveValue(String(before - 1));

  // 문 쪽으로 끌면 겹친다고 알리고, 빈 자리로 옮기면 풀린다.
  await tag.scrollIntoViewIfNeeded();
  const box = (await tag.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x - 700, box.y + box.height / 2, { steps: 10 });
  await page.mouse.up();
  await expect(offset).toHaveValue("0");
  await expect(tag).toHaveAttribute("data-bad", "true");
  await expect(page.getByRole("alert")).toContainText("겹칩니다");
  await page.getByRole("button", { name: "가까운 빈 자리로 옮기기" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("휴대폰 폭에서 방이 위에 붙고 옆으로 밀리지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(EXAMPLE);
  await fillRoom(page, "300", "400");
  await buy(page, "침대", "옷장");
  await noSidewaysScroll(page);
  await page.getByRole("button", { name: "가구 고르기" }).click();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByTestId("room-tag-bed")).toBeInViewport();
  await noSidewaysScroll(page);
  await expect(page.getByRole("heading", { name: "옷장 고르기" })).toBeVisible();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await noSidewaysScroll(page);
  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await noSidewaysScroll(page);
});

test("로그인한 고객은 판매점 상품을 고르고, 상담 자료가 없어도 견적까지 간다", async ({ page }) => {
  const session = { login_id: "fixture-customer", company_id: 12, company_name: "가상 가구점" };
  const questions: string[] = [];
  const history: { id: number; role: string; content: string; created_at: string }[] = [];
  let receipt: {
    items: { name: string; sku: string; unit_price: number; quantity: number }[];
    quote_id: string;
    agreed_at: string;
    room_mm: number[];
    total_amount: number;
  } | null = null;
  await page.route("**/api/interior-consult/sessions/*/messages", (route) =>
    route.fulfill({ json: { messages: history } }),
  );
  await page.route("**/api/interior-consult/purchases**", (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({ json: receipt ? [receipt] : [] });
    const body = route.request().postDataJSON();
    expect(body.items).toEqual([{ sku: "bed-1", role: "bed", unit_price: 120000, quantity: 1 }]);
    receipt = {
      ...body,
      items: [{ ...body.items[0], name: "가상 침대" }],
      agreed_at: new Date().toISOString(),
      total_amount: 120000,
    };
    return route.fulfill({ json: receipt });
  });
  await page.route("**/api/interior-consult/quotes/confirm", (route) =>
    route.fulfill({ json: route.request().postDataJSON().quote_id }),
  );
  let productsDown = true;
  let expired = false;
  await page.route("**/api/customers/interior/session", (route) =>
    route.fulfill({ json: session }),
  );
  await page.route("**/api/interior-consult/products**", (route) => {
    if (productsDown) return route.fulfill({ status: 503, json: { detail: "secret" } });
    const role = new URL(route.request().url()).searchParams.get("role") as keyof typeof ROLE_NAMES;
    return route.fulfill({
      json: {
        price_note: "시험 가격 기준",
        items: [
          {
            sku: `${role}-1`,
            role,
            name: `가상 ${ROLE_NAMES[role]}`,
            product_type: null,
            color: "white",
            price: 120_000,
            width_mm: 1000,
            depth_mm: 2000,
            height_mm: 500,
            image_url: null,
            source_url: null,
            stock: 2,
          },
        ],
      },
    });
  });
  await page.route("**/api/interior-consult/messages", (route) => {
    const request = route.request();
    expect(request.headers()["x-buildwise-customer-request"]).toBe("1");
    const body = request.postDataJSON();
    expect(body.screen_reply).toBeUndefined();
    expect(JSON.parse(body.screen_note)).toMatchObject({
      room_mm: [3300, 4200],
      subtotal_krw: 120000,
    });
    questions.push(body.question);
    if (expired) return route.fulfill({ status: 401, json: {} });
    if (questions.length === 1) {
      expect(body.memory).toBeNull();
      expect(body.session_id).toBeTruthy();
      expect(body.turn_id).toBeTruthy();
      history.push(
        { id: 1, role: "user", content: body.question, created_at: new Date().toISOString() },
        {
          id: 2,
          role: "assistant",
          content: "3만 원입니다.",
          created_at: new Date().toISOString(),
        },
      );
      return route.fulfill({
        json: {
          kind: "policy",
          text: "3만 원입니다.",
          sources: [
            {
              title: "배송 정책 (v2)",
              url: "https://example.test/shipping",
              text: "이전 기록의 문서 발췌문",
            },
          ],
          memory: { requirements: { active: true }, basket: {} },
        },
      });
    }
    expect(body.memory.requirements.active).toBe(true);
    if (questions.length === 3)
      return route.fulfill({
        status: 503,
        json: { detail: "상담 자료를 아직 연결하지 않았습니다." },
      });
    return route.fulfill({ status: 503, json: { detail: "secret" } });
  });

  await page.goto("/?storefront=interior#workspace");
  await expect(page.getByTestId("test-data-badge")).toContainText("판매점 상품 · 상담 기록 저장");
  await fillRoom(page, "330", "420");
  await buy(page, "침대");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  await expect(page.getByRole("alert")).toContainText("상품을 불러올 수 없습니다");
  await expect(page.getByText("secret")).toHaveCount(0);
  productsDown = false;
  await page.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(page.getByText("시험 가격 기준")).toBeVisible();
  await page.getByTestId("candidate").first().getByRole("button").click();

  const input = page.getByLabel("채팅 입력");
  await input.fill("배송비는 얼마예요?");
  await input.press("Enter");
  await expect(page.getByTestId("chat-log")).toContainText("3만 원입니다.");
  await expect(
    page.getByRole("list", { name: "답변 근거" }).getByRole("link", { name: "배송 정책 (v2)" }),
  ).toHaveAttribute("href", "https://example.test/shipping");
  await expect(page.getByText("이전 기록의 문서 발췌문")).toHaveCount(0);
  await input.fill("침대 머리는 어디로 두면 좋을까요?");
  await input.press("Enter");
  const chatError = page.getByRole("region", { name: "음성 상담" }).getByRole("alert");
  await expect(chatError).toBeVisible();
  await expect(chatError).toContainText("상담 모델, 자료 또는 대화 저장소");
  await expect(page.getByText("secret")).toHaveCount(0);

  await input.fill("당연히 400,600 cm지");
  await input.press("Enter");
  await expect(page.getByTestId("voice-status")).toHaveText("상담 요청 실패");
  await expect(chatError).toContainText("상담 자료를 불러오지 못했어요");

  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await expect(page.getByTestId("quote-total")).toHaveText("120,000원");

  // 로그인이 끝나도 적어 둔 것은 남아 다시 로그인하면 이어진다.
  expired = true;
  await input.fill("매트리스는 어떤 게 좋을까요?");
  await input.press("Enter");
  await expect(page.getByRole("form", { name: "개인용 로그인" })).toBeVisible();
  await expect(page.getByText("로그인이 만료되었습니다.")).toBeVisible();
  await page.getByLabel("아이디", { exact: true }).fill(session.login_id);
  await page.getByLabel("비밀번호", { exact: true }).fill("test-password-123");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.getByTestId("quote-total")).toHaveText("120,000원");
  await expect(page.getByTestId("chat-log")).toContainText("3만 원입니다.");
  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await page.getByRole("button", { name: "결제하기", exact: true }).click();
  await page.getByRole("button", { name: "동의하고 결제하기" }).click();
  await expect(page.getByRole("dialog")).toContainText("결제가 성공적으로 되었습니다!");
  await page.getByRole("button", { name: "홈으로 가기" }).click();

  const past = { session_id: "5f0c1f0e-0000-4000-8000-000000000001", status: "completed" };
  const saidAt = "2026-11-30T03:00:00Z";
  await page.route("**/api/customers/interior/consultations", (route) =>
    route.fulfill({ json: [{ ...past, created_at: saidAt, first_message: "침대를 찾아요" }] }),
  );
  await page.route("**/api/customers/interior/consultations/*/messages", (route) =>
    route.fulfill({ json: [{ role: "assistant", content: "지난 답변", created_at: saidAt }] }),
  );
  await page.route("**/api/customers/interior/profile", (route) =>
    route.fulfill({ json: { ...session, joined_at: saidAt } }),
  );
  await page.getByRole("button", { name: "마이페이지" }).click();
  const myPage = page.getByRole("dialog", { name: "마이페이지" });
  await expect(myPage).toContainText("상담 완료");
  await myPage.getByRole("button", { name: /침대를 찾아요/ }).click();
  await expect(myPage).toContainText("지난 답변");
  await myPage.getByRole("button", { name: "구매 내역" }).click();
  await expect(myPage).toContainText("가상 침대");
  await expect(myPage).toContainText("120,000원");
  await myPage.getByRole("button", { name: "내 정보" }).click();
  await expect(myPage).toContainText(session.login_id);
  await myPage.getByRole("button", { name: "창 닫기" }).click();

  const completed: string[] = [];
  await page.route("**/api/interior-consult/sessions/*/complete", (route) => {
    completed.push(route.request().url());
    return route.fulfill({ status: 204 });
  });
  await page.getByRole("button", { name: "상담 완료", exact: true }).click();
  await page.getByRole("button", { name: "상담 끝내기" }).click();
  await page.getByRole("button", { name: "새 상담 시작" }).click();
  await expect(page.getByRole("heading", { name: "방 크기부터 알려 주세요" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(completed).toHaveLength(1);
});

test("상담이 길어져도 화면은 늘지 않고, 접었다 펴면 대화가 남는다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 860 });
  await page.goto(EXAMPLE);
  const input = page.getByLabel("채팅 입력");
  const log = page.locator(".consultation-transcript .transcript-log");
  for (let turn = 1; turn <= 6; turn += 1) {
    await input.fill(`${turn}번째 말: ${"통로가 좁지 않게 놓아 주세요. ".repeat(4)}`);
    await input.press("Enter");
    await expect(log).toContainText(`${turn}번째 말`);
  }
  const overflow = () =>
    page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
  expect(await overflow()).toBeLessThanOrEqual(0);

  await page.getByRole("button", { name: "상담 닫기" }).click();
  await expect(input).toBeHidden();
  await page.getByRole("button", { name: "상담 열기" }).click();
  await expect(log).toContainText("1번째 말");
  expect(await overflow()).toBeLessThanOrEqual(0);
});

test("휴대폰에서는 상담이 아래 판이고 합계 띠는 그 위에 남는다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 780 });
  await page.goto(EXAMPLE);
  await fillRoom(page, "330", "420");
  await buy(page, "침대");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  const sheet = page.locator(".consult-dock");
  await expect(sheet).toHaveAttribute("data-size", "peek");
  await expect(page.getByLabel("채팅 입력")).toBeVisible();
  await expect
    .poll(async () => {
      const sum = (await page.locator(".ic-sum").boundingBox())!;
      const panel = (await sheet.boundingBox())!;
      return Math.round(sum.y + sum.height - panel.y);
    })
    .toBeLessThanOrEqual(1);

  const grip = page.locator(".consult-dock-grip");
  const box = (await grip.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 12);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, box.y - 150, { steps: 4 });
  await page.mouse.up();
  await expect(sheet).toHaveAttribute("data-size", "half");
  await grip.press("Enter");
  await expect(sheet).toHaveAttribute("data-size", "peek");
  await noSidewaysScroll(page);
});

/** 침대와 책상을 하나씩 골라 견적 화면까지 간다. 책상을 마지막에 고른다 */
async function toQuote(page: Page) {
  await page.goto(EXAMPLE);
  await fillRoom(page, "330", "420");
  await buy(page, "침대", "책상");
  await page.getByLabel("가구에 쓸 돈").fill("300000");
  await page.getByRole("button", { name: "가구 고르기" }).click();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await page.getByTestId("candidate").first().getByRole("button").click();
  await expect(page.getByRole("heading", { name: "배치 확인", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "이대로 견적 보기" }).click();
  await expect(page.getByTestId("quote-total")).toContainText("원");
}

const steps = (page: Page) => page.getByRole("navigation", { name: "상담 단계" });

test("견적에서 가구 줄의 바꾸기는 그 가구의 상품 고르기를 연다", async ({ page }) => {
  await toQuote(page);
  // 마지막에 고른 가구가 책상이라, 전에는 어느 줄을 눌러도 책상 고르기가 열렸다.
  await page.getByTestId("quote-line-bed").getByRole("button", { name: "침대 바꾸기" }).click();
  await expect(page.getByRole("heading", { name: "침대 고르기" })).toBeVisible();
  await steps(page).getByRole("button", { name: /견적/ }).click();
  await page.getByTestId("quote-line-desk").getByRole("button", { name: "책상 바꾸기" }).click();
  await expect(page.getByRole("heading", { name: "책상 고르기" })).toBeVisible();
});

test("확인한 견적은 배치를 바꾸면 풀리고, 견적 화면이 다시 확인하라고 알려 준다", async ({
  page,
}) => {
  await toQuote(page);
  await expect(page.getByTestId("quote-reopened")).toHaveCount(0);
  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await expect(page.getByTestId("quote-confirmed")).toBeVisible();
  await expect(page.getByRole("button", { name: "결제하기" })).toBeEnabled();

  await steps(page).getByRole("button", { name: /배치/ }).click();
  await page
    .locator(".ic-step")
    .getByRole("button", { name: /^책상 [0-9]/ })
    .click();
  // 벽에 붙어 있으면 안쪽으로, 아니면 벽 쪽으로 조금 옮긴다. 범위를 벗어난 값은 입력 칸이 받지 않는다.
  const left = page.getByLabel("왼쪽 벽에서");
  const x = Number(await left.inputValue());
  await left.fill(String(x >= 10 ? x - 10 : x + 10));
  await page.keyboard.press("Tab");
  await expect(page.getByTestId("room-status")).toHaveText("걸리는 곳이 없습니다.");

  await steps(page).getByRole("button", { name: /견적/ }).click();
  await expect(page.getByTestId("quote-reopened")).toContainText("다시 확인");
  await expect(page.getByRole("button", { name: "결제하기" })).toBeDisabled();

  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await expect(page.getByTestId("quote-reopened")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "결제하기" })).toBeEnabled();
});

test("모의 결제 창의 합계는 견적의 개별 상품 가격보다 크게 보인다", async ({ page }) => {
  await toQuote(page);
  await page.getByRole("button", { name: /구성으로 확인/ }).click();
  await page.getByRole("button", { name: "결제하기" }).click();
  const total = page.getByRole("dialog").locator(".pc-confirm-total");
  await expect(total).toBeVisible();
  const size = (locator: ReturnType<Page["locator"]>) =>
    locator.evaluate((element) => parseFloat(getComputedStyle(element).fontSize));
  const price = await size(page.getByTestId("quote-line-bed").locator("strong").last());
  expect(await size(total)).toBeGreaterThan(price);
});
