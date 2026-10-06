import { artifactDirectory } from "./artifacts";
import { expect, test } from "@playwright/test";
import {
  businessLogin,
  businessUrl,
  creatorLogin,
  creatorUrl,
  djangoUrl,
  operatorLogin,
} from "./qa";

const artifacts = `${artifactDirectory}/room-refactor`;

test("핀 이관 실패는 로컬 기록을 남기고 다음 진입에서 재시도한다", async ({ page }) => {
  await businessLogin(page);
  const id = await page.evaluate(
    async () => (await (await fetch("/api/business/offers/")).json()).offers[0].id,
  );
  const thread = `offer:${id}`;
  await page.evaluate(
    (thread) => localStorage.setItem("porturun:pinned-threads", JSON.stringify([thread])),
    thread,
  );
  await page.route("**/api/business/chat-pins/", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 503, json: { error: "INTERNAL_ERROR" } })
      : route.continue(),
  );
  const failed = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/business/chat-pins/") &&
      response.request().method() === "POST" &&
      response.status() === 503,
  );
  await page.reload();
  await (await failed).finished();
  await expect(page.getByRole("region", { name: "채팅 목록", exact: true })).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("porturun:pinned-threads")))
    .toBe(JSON.stringify([thread]));
  await page.unroute("**/api/business/chat-pins/");
  const retried = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/business/chat-pins/") &&
      response.request().method() === "POST" &&
      response.ok(),
  );
  await page.reload();
  await (await retried).finished();
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("porturun:pinned-threads")))
    .toBeNull();
  await expect
    .poll(() =>
      page.evaluate(async () => (await (await fetch("/api/business/chat-pins/")).json()).pins),
    )
    .toContain(thread);
  await page.screenshot({ path: `${artifacts}/pin-migration-retry.png` });
});

test("잘못된 로그인은 구체적인 오류와 입력값을 유지한다", async ({ page }) => {
  await page.goto(`${businessUrl}/?auth=login`);
  await expect(page.getByRole("heading", { name: "광고주 로그인", exact: true })).toBeVisible();
  await page.getByLabel("이메일", { exact: true }).fill("qa-invalid@example.test");
  await page.getByLabel("비밀번호", { exact: true }).fill("synthetic-invalid-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.locator("main")).toContainText("이메일 또는 비밀번호를 확인해 주세요.");
  await expect(page.getByLabel("이메일", { exact: true })).toHaveValue("qa-invalid@example.test");
  await page.screenshot({ path: `${artifacts}/login-validation.png` });
});

test("관리자는 종료된 보강의 부분 완료·실패 사유와 사용량을 읽는다", async ({ page }) => {
  await operatorLogin(page, "qa-local-operator-manager");
  for (const [status, label, reason] of [
    ["PARTIAL", "부분 완료", "budget_exhausted"],
    ["FAILED", "실패", "forbidden"],
  ]) {
    await page.goto(
      `${djangoUrl}/vhxnfjsqnwkehlwk!/advertiser_research/collectionjob/?kind=enrich&status__exact=${status}`,
    );
    await expect(page.locator("#result_list")).toContainText(label);
    await page.locator("#result_list tbody tr").first().locator("a").first().click();
    await expect(page.locator(".field-reason")).toContainText(reason);
    await expect(page.locator(".field-stats")).toContainText("api_calls");
    await expect(page.locator('input[name="_save"]')).toHaveCount(0);
    await page.screenshot({ path: `${artifacts}/admin-enrich-${status.toLowerCase()}.png` });
  }
});

test("채널이 없는 계정은 협업 콘솔 대신 채널 연결 관문을 본다", async ({ page }) => {
  await creatorLogin(page, "qa-local-creator-empty");
  await expect(page.locator("main")).toContainText("채널");
  await expect(page.getByRole("navigation", { name: "인플루언서 메뉴" })).toHaveCount(0);
  await page.screenshot({ path: `${artifacts}/channel-eligibility.png` });
});

test("미연결 기업 역제안은 전달 보장 없이 명시적인 동의를 받는다", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await row.getByRole("button", { name: "제안하기", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: /역제안/ });
  await expect(dialog).toContainText("접수는 기업 전달을 뜻하지 않으며");
  await expect(dialog.getByLabel("희망 보수", { exact: true })).not.toHaveValue("");
  await expect
    .poll(() =>
      dialog
        .getByRole("button", { name: "제안하기", exact: true })
        .evaluate((button: HTMLButtonElement) => button.disabled),
    )
    .toBe(false);
  await expect(dialog.getByRole("checkbox", { name: /제안 내용과 공개 채널/ })).not.toBeChecked();
  await expect(dialog.getByRole("button", { name: "제안하기" })).toBeVisible();
  await page.screenshot({ path: `${artifacts}/proposal-notice-consent.png` });
});
