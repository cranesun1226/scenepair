import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, djangoUrl, operatorLogin } from "./qa";

test("locked metrics, bulk quote and keyboard selection fit advertiser screens", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await businessLogin(page);
  const wallet = await (
    await page.request.get(`${businessUrl}/api/business/credits/wallet/`)
  ).json();
  expect(wallet.payment_mode).toBe("test");
  expect(wallet.balance).toBe(0);
  await page.goto(`${businessUrl}/?tab=creators`);
  const api = await (
    await page.request.get(`${businessUrl}/api/business/creator-channels/`)
  ).json();
  expect(api.creators.length).toBeGreaterThan(0);
  for (const item of api.creators) {
    expect(item.access.state).toBe("LOCKED");
    for (const field of ["cpv", "target_cpv", "avg_views", "target_share"])
      expect(item[field]).toBeNull();
    for (const price of item.prices) expect(price.cpv).toBeNull();
  }
  const row = page.locator(".creator-row").filter({ hasText: "QA 라이프 채널" });
  await expect(row.getByRole("button", { name: "대화 이어가기" })).toBeVisible();
  await expect(row).toContainText("해제 후 확인");
  const selection = row.getByRole("checkbox", { name: "QA 라이프 채널 선택" });
  await selection.focus();
  await page.keyboard.press("Space");
  await expect(selection).toBeChecked();
  await page.getByRole("button", { name: "상위 10개", exact: true }).click();
  const quote = page.getByRole("dialog", { name: "채널 해제 확인" });
  await expect(quote).toContainText("광고 집행 예상 보수");
  await expect(quote).toContainText("채널 해제 비용");
  await expect(quote).toContainText("제외 9개");
  await expect(quote).toContainText("잔액이 부족합니다");
  await expect(quote.getByRole("button", { name: "1크레딧 사용하고 해제" })).toBeDisabled();
  await quote.getByRole("button", { name: "닫기" }).click();
  await expect(page.getByRole("button", { name: "상위 10개", exact: true })).toBeFocused();
  await expect(selection).toBeChecked();
  await page.reload();
  await expect(selection).toBeChecked();
  await expect(page.getByRole("group", { name: "협업 가능 인플루언서 목록" })).toHaveAttribute(
    "aria-busy",
    "false",
  );
  const filter = page.getByRole("button", { name: "필터", exact: true });
  const panel = page.locator(".chat-detail-panel");
  await filter.click();
  await page.getByRole("button", { name: "25~34세", exact: true }).click();
  await page.locator("#discovery-target-gender").click();
  await page.getByRole("option", { name: "여성", exact: true }).click();
  await expect(row).toContainText("타깃 CPV");
  await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBe(true);
    await expect(row.getByRole("checkbox", { name: "QA 라이프 채널 선택" })).toBeVisible();
    await filter.click();
    await expect(panel).toBeVisible();
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBe(true);
    await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
    await expect(filter).toBeFocused();
  }
  await page.locator("#discovery-ordering").click();
  await page.getByRole("option", { name: "타깃 CPV 낮은 순", exact: true }).click();
  await filter.click();
  const targetRange = panel
    .locator("fieldset")
    .filter({ has: page.locator("legend", { hasText: "타깃 CPV · 원" }) });
  await targetRange.getByRole("spinbutton").last().fill("9999");
  await expect(panel.getByLabel("적용한 검색 조건")).toContainText("타깃 CPV 0~9,999원");
  await page.getByRole("button", { name: "25~34세", exact: true }).click();
  await page.locator("#discovery-target-gender").click();
  await page.getByRole("option", { name: "전체", exact: true }).click();
  await expect(page.locator("#discovery-ordering")).toContainText("CPV 낮은 순");
  await expect(targetRange.getByRole("spinbutton").last()).toHaveValue("");
  await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
  await expect(filter).toBeFocused();
  await expect(page.locator(".creator-market").getByRole("alert")).toHaveCount(0);
  await expect(row).toContainText("해제 후 확인");
  // A cached selection from a different account must not be restored.
  await selection.check();
  await expect
    .poll(() =>
      page.evaluate(
        () => JSON.parse(sessionStorage.getItem("porturun.credit-selection") || "null")?.ids.length,
      ),
    )
    .toBe(1);
  await page.evaluate(() => {
    const key = "porturun.credit-selection";
    const saved = JSON.parse(sessionStorage.getItem(key)!);
    sessionStorage.setItem(
      key,
      JSON.stringify({ ...saved, accountScope: "synthetic-other-account" }),
    );
  });
  await page.reload();
  await expect(selection).not.toBeChecked();
  await selection.check();
  await page.evaluate(() =>
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" })),
  );
  await expect(selection).not.toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("porturun.credit-selection"))).toBeNull();
});

test("payment retry reuses the saved order and cancellation leaves credits unchanged", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await businessLogin(page);
  const before = await (
    await page.request.get(`${businessUrl}/api/business/credits/wallet/`)
  ).json();
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/business/credits/orders/", async (route) => {
    requests.push(route.request().postDataJSON());
    const response = await route.fetch();
    expect(response.status()).toBeLessThan(300);
    if (requests.length === 1) await route.abort("connectionfailed");
    else await route.fulfill({ response });
  });
  await page.route("https://js.tosspayments.com/v2/standard", (route) =>
    route.fulfill({
      contentType: "application/javascript",
      body: `let renders = 0;
      window.TossPayments = () => ({ widgets: () => ({
        setAmount: async () => {},
        renderPaymentMethods: async ({ selector }) => {
          if (++renders === 1) throw new Error("synthetic widget failure");
          document.querySelector(selector).textContent = "테스트 카드";
          return { destroy() {}, getSelectedPaymentMethod: async () => ({ code: "CARD" }) };
        },
        renderAgreement: async () => ({ destroy() {} }),
        requestPayment: async ({ orderId, failUrl, windowTarget }) => {
          if (windowTarget !== "self") throw new Error("unexpected payment window");
          location.assign(failUrl + "&code=PAY_PROCESS_CANCELED&orderId=" + encodeURIComponent(orderId));
        }
      }) });`,
    }),
  );
  await page.goto(`${businessUrl}/?tab=credits`);
  await page.getByRole("button", { name: "충전", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "크레딧 충전" });
  await expect(dialog.getByRole("button", { name: "결제 수단 선택" })).toBeDisabled();
  await dialog.getByRole("checkbox", { name: /상품 예시와 비용/ }).check();
  await dialog.getByRole("button", { name: "결제 수단 선택" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: "결제 수단 선택" }).click();
  await expect(dialog.getByRole("alert")).toContainText("결제창을 불러오지 못했습니다");
  expect(requests).toHaveLength(2);
  expect(requests[1]).toEqual(requests[0]);
  const pending = await (
    await page.request.get(`${businessUrl}/api/business/credits/wallet/`)
  ).json();
  expect(pending.orders).toHaveLength(before.orders.length + 1);
  expect(pending.balance).toBe(before.balance);
  await dialog.getByRole("button", { name: "결제창 다시 불러오기" }).click();
  const pay = dialog.getByRole("button", { name: "10,000원 결제", exact: true });
  await expect(pay).toBeEnabled();
  await pay.click();
  await expect(page.getByRole("status")).toContainText(
    "결제가 취소되었거나 완료되지 않았습니다. 잔액은 충전되지 않았습니다.",
  );
  await expect(page).toHaveURL(`${businessUrl}/payments/return`);
  const after = await (
    await page.request.get(`${businessUrl}/api/business/credits/wallet/`)
  ).json();
  expect(after.balance).toBe(before.balance);
  expect(after.entries).toEqual(before.entries);
  expect(requests).toHaveLength(2);
});

test("restricted session storage does not prevent discovery or keyboard selection", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    Object.defineProperty(window, "sessionStorage", {
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    });
  });
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  const selection = page.getByRole("checkbox", { name: "QA 라이프 채널 선택" });
  await selection.focus();
  await page.keyboard.press("Space");
  await expect(selection).toBeChecked();
  await expect(page.getByRole("button", { name: "선택 해제" })).toBeEnabled();
  expect(errors).toEqual([]);
});

test("approval revoked in Admin preserves access to existing credits and disables new topups", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await businessLogin(page);
  const session = await (await page.request.get(`${businessUrl}/api/business/auth/me/`)).json();
  const legal = await (await page.request.get(`${businessUrl}/api/legal/`)).json();
  const saved = await page.request.post(`${businessUrl}/api/business/credits/orders/`, {
    headers: { "X-CSRFToken": session.csrf_token },
    data: {
      quantity: 1,
      client_key: crypto.randomUUID(),
      purchase: {
        version: legal.documents.purchase.version,
        hash: legal.documents.purchase.hash,
        immediate_supply: true,
      },
    },
  });
  expect(saved.status()).toBe(201);
  const operator = await page.context().newPage();
  await operatorLogin(operator, "qa-local-operator-manager");
  await operator.goto(
    `${djangoUrl}/vhxnfjsqnwkehlwk!/matching/businessaccount/?q=${encodeURIComponent(session.business.name)}`,
  );
  await operator.locator("#result_list tbody tr").first().locator("a:visible").first().click();
  const reviewUrl = operator.url();
  await operator.locator("#id_status").selectOption("NEEDS_INFO");
  await operator.locator("#id_review_note").fill("격리된 결제 회귀 검증");
  await operator.locator('input[name="_save"]').first().click();
  await expect(operator.locator(".messagelist")).toContainText("성공적으로");
  try {
    await page.goto(businessUrl);
    await page.getByRole("button", { name: "기존 크레딧 내역·환불" }).click();
    await expect(page.getByRole("heading", { name: "크레딧", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "충전", exact: true })).toBeDisabled();
    await expect(page.getByText("충전·환불", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "광고주 확인으로 돌아가기" }).click();
    await expect(page.getByRole("button", { name: "기존 크레딧 내역·환불" })).toBeVisible();
  } finally {
    await operator.goto(reviewUrl);
    await operator.locator("#id_status").selectOption(session.business.status);
    await operator.locator("#id_review_note").fill("격리된 결제 회귀 검증 후 원상 복원");
    await operator.locator('input[name="_save"]').first().click();
    await expect(operator.locator(".messagelist")).toContainText("성공적으로");
    await operator.close();
  }
});

test("late wallet response cannot restore protected selection after access reset", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await businessLogin(page);
  let arrived = () => {};
  const started = new Promise<void>((resolve) => {
    arrived = resolve;
  });
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let completed = () => {};
  const finished = new Promise<void>((resolve) => {
    completed = resolve;
  });
  await page.route("**/api/business/credits/wallet/**", async (route) => {
    const response = await route.fetch();
    arrived();
    await held;
    try {
      await route.fulfill({ response });
    } catch {
      /* The reset may already have aborted the browser request. */
    } finally {
      completed();
    }
  });
  await page.goto(`${businessUrl}/?tab=creators`);
  await started;
  await page.evaluate(() =>
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" })),
  );
  release();
  await finished;
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(page.getByRole("checkbox", { name: "QA 라이프 채널 선택" })).not.toBeVisible();
  await expect(page.locator(".credit-selection-tools")).not.toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("porturun.credit-selection"))).toBeNull();
});

test("구매 확인이 없는 구형 주문의 반환 화면은 새 승인을 반복하지 않고 새 충전 경로를 안내한다", async ({
  page,
}) => {
  await businessLogin(page);
  const orderId = "00000000-0000-0000-0000-000000000123";
  let confirmations = 0;
  await page.route(`**/api/business/credits/orders/${orderId}/confirm/`, (route) => {
    confirmations++;
    return route.fulfill({ status: 403, json: { error: "PURCHASE_CONFIRMATION_REQUIRED" } });
  });
  await page.goto(
    `${businessUrl}/payments/return?orderId=${orderId}&paymentKey=synthetic-unconfirmed&amount=1000`,
  );
  await expect(page.getByRole("status")).toContainText("새 승인을 진행하지 않았습니다");
  await expect(page.getByRole("status")).toContainText("가입·구매 확인 후 새 충전 주문");
  await expect(
    page.getByRole("link", { name: "가입 확인·새 충전으로 진행", exact: true }),
  ).toHaveAttribute("href", "/?tab=credits");
  await expect(page).toHaveURL(`${businessUrl}/payments/return`);
  await page.getByRole("link", { name: "가입 확인·새 충전으로 진행", exact: true }).click();
  await expect(page).toHaveURL(`${businessUrl}/?tab=credits`);
  await expect(page.getByRole("heading", { name: "크레딧", exact: true })).toBeVisible();
  expect(confirmations).toBe(1);
});
