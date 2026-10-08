import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

const siteUrl = process.env.QA_SITE_URL || "http://localhost:3000";

test("public merchant and legal documents agree across entry points and screen sizes", async ({
  page,
}) => {
  const response = await page.request.get(`${businessUrl}/api/legal/`);
  expect(response.ok()).toBe(true);
  const content = await response.json();
  expect(JSON.stringify(content)).not.toMatch(/evidence_reference|secret_key|reviewed_by/);
  expect(content.operator.registration_number).toBe("622-33-01831");
  for (const url of [
    siteUrl,
    creatorUrl,
    businessUrl,
    `${siteUrl}/terms`,
    `${siteUrl}/privacy`,
    `${siteUrl}/pricing`,
  ]) {
    await page.goto(url);
    // 하단(약관 링크·사업자 정보) 또는 가입 화면의 사업자 정보 어느 쪽이든 같은 공개 원본을 쓴다.
    await expect(page.getByText(/사업자등록번호 622-33-01831/).first()).toBeVisible();
    await expect(
      page.getByRole("link", { name: "010-5375-3595", exact: true }).first(),
    ).toHaveAttribute("href", "tel:010-5375-3595");
    await expect(
      page.getByRole("link", { name: "leehaksun@porturun.com", exact: true }).first(),
    ).toHaveAttribute("href", "mailto:leehaksun@porturun.com");
    await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true);
    }
  }
  await expect(page.getByRole("table")).toContainText("168시간");
  await expect(page.getByRole("table")).toContainText("1,000원");
  await expect(page.getByText(/법정 반환 권리를 없애지 않습니다/)).toBeVisible();
});

test("signup separates age and terms from privacy notice and supports keyboard confirmation", async ({
  page,
}) => {
  await page.goto(businessUrl);
  const signup = page.locator(".legal-signup");
  const checks = signup.getByRole("checkbox");
  await expect(checks).toHaveCount(2);
  for (const check of await checks.all()) {
    await expect(check).not.toBeChecked();
    await expect(check).toHaveAttribute("required", "");
  }
  const ageLine = checks.first().locator("..");
  await expect
    .poll(() =>
      ageLine.evaluate((label) => {
        const control = label.querySelector("input")!.getBoundingClientRect();
        const text = label.querySelector("span")!.getBoundingClientRect();
        return control.right <= text.left && Math.abs(control.top - text.top) < 8;
      }),
    )
    .toBe(true);
  await expect(signup.getByRole("link", { name: "개인정보처리방침" })).toBeVisible();
  await expect(signup).toContainText("선택적 이용 분석은 기본 꺼짐");
  await expect(page.getByLabel("사업자등록번호", { exact: true })).toBeVisible();
  await expect(page.getByLabel("등록상 대표자", { exact: true })).toBeVisible();
  await checks.first().focus();
  await page.keyboard.press("Space");
  await expect(checks.first()).toBeChecked();
  await expect(checks.last()).not.toBeChecked();
  await page.goto(`${businessUrl}/?auth=login`);
  await expect(page.locator(".business-identity")).toContainText("포투런");
  await expect(page.locator(".legal-signup")).toHaveCount(0);
});

test("optional analysis and private sharing remain separate and withdrawal takes effect immediately", async ({
  page,
}) => {
  test.skip(process.env.QA_CREDIT_UI !== "1", "독립 과금 테스트 DB에서만 실행합니다.");
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=settings`);
  const analysis = page.getByRole("checkbox", { name: "선택적 이용 분석", exact: true });
  await expect(page.getByRole("button", { name: "분석 선택 저장" })).toBeEnabled();
  await expect(analysis).not.toBeChecked();
  await analysis.check();
  await page.getByRole("button", { name: "분석 선택 저장" }).click();
  await expect(page.getByText(/현재 이용 분석 수집은 중지되어 있습니다/)).toBeVisible();
  const state = await (
    await page.request.get(`${creatorUrl}/api/account/legal-acceptances/`)
  ).json();
  expect(state.analytics_consent).toBe(true);
  expect(state.analytics_allowed).toBe(false);
  await analysis.uncheck();
  await Promise.all([
    page.waitForEvent("load"),
    page.getByRole("button", { name: "분석 선택 저장" }).click(),
  ]);
  await expect(analysis).not.toBeChecked();
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("data-sharing")) requests.push(request.url());
  });
  await page.goto(`${creatorUrl}/?tab=channel`);
  await page.getByRole("button", { name: "채널 관리", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "채널 관리", exact: true });
  await expect(panel).toBeVisible();
  expect(requests).toEqual([]);
  const sharing = panel.locator(".data-sharing").first();
  await sharing.locator("summary").click();
  await expect(sharing.getByText(/현재 허용 종료/)).toBeVisible();
  await sharing.getByRole("button", { name: "제공 동의 철회" }).click();
  await expect(sharing.getByRole("status")).toContainText("철회했습니다");
  await expect(sharing.getByText("현재 유효한 제공 동의가 없습니다.")).toBeVisible();
  await sharing.getByRole("checkbox", { name: "28·90일 성과", exact: true }).check();
  await sharing.getByRole("checkbox", { name: "연령·성별 집계", exact: true }).check();
  await sharing.getByRole("checkbox", { name: "국가별 집계", exact: true }).check();
  await sharing.getByRole("checkbox", { name: "타깃 CPV 비교", exact: true }).check();
  const recipient = sharing
    .getByRole("group", { name: "제공 대상 · 최대 100곳", exact: true })
    .getByRole("checkbox")
    .first();
  await expect(recipient).toBeVisible();
  await recipient.check();
  await sharing.getByRole("checkbox", { name: /선택한 수신 대상/ }).check();
  await sharing.getByRole("button", { name: "제공 동의 저장" }).click();
  await expect(sharing.getByRole("status")).toContainText("제공 동의를 저장했습니다");
  const business = await page.context().newPage();
  await businessLogin(business);
  const me = await (await business.request.get(`${businessUrl}/api/business/auth/me/`)).json();
  expect(me.legal_state.analytics_allowed).toBe(false);
  await business.close();
});
