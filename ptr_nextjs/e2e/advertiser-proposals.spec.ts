import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";
import type { Advertiser, Offer } from "../src/lib/matching-api";

async function preparePitch(page: Page) {
  await creatorLogin(page);
  const session = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json() as { offers: Offer[] };
  for (const offer of offers.filter(o => o.advertiser.name === "QA 조사 브랜드" && !o.closed_at)) {
    const response = await page.request.post(`${creatorUrl}/api/matching/offers/${offer.id}/action/`, { headers: { "X-CSRFToken": session.csrf_token }, data: { action: "withdraw" } });
    expect(response.ok()).toBeTruthy();
  }
  await page.goto(`${creatorUrl}/?tab=market`);
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "역제안", exact: true }).click();
  return page.getByRole("dialog", { name: /역제안/ });
}

async function fillPitch(page: Page) {
  await page.getByLabel("콘텐츠 아이디어", { exact: true }).fill("제품 사용 장면을 소개하는 콘텐츠");
  await page.getByLabel("가능 일정", { exact: true }).fill("다음 달 촬영 가능");
  await page.getByRole("checkbox", { name: /제안 내용과 공개 채널/ }).check();
  await expect(page.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue("제품 사용 장면을 소개하는 콘텐츠");
  await expect(page.getByLabel("가능 일정", { exact: true })).toHaveValue("다음 달 촬영 가능");
}

test("advertiser discovery retires campaign and budget filters and preserves expanded history", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&opportunity=campaign:old&budget_min=999&sort=budget_desc&ppl=SIMPLE`);
  await expect(page.getByRole("heading", { name: "광고주 탐색" })).toBeVisible();
  await expect(page.locator(".campaign-row,.fee-range,.campaign-picker")).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "가입 광고주" })).toHaveCount(0);
  await expect.poll(() => new URL(page.url()).searchParams.has("budget_min")).toBe(false);
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await row.getByRole("button", { name: "기업 보기" }).click();
  await expect(row).toContainText("QA 제품 사용기");
  await expect(row.getByRole("link", { name: /공식 사이트/ })).toHaveAttribute("target", "_blank");
  await page.goBack();
  await expect(row.getByRole("button", { name: "기업 보기" })).toHaveAttribute("aria-expanded", "false");
});

test("reverse pitch receives without claiming delivery and leaves channel prices unchanged", async ({ page }) => {
  const dialog = await preparePitch(page);
  const { advertisers } = await (await page.request.get(`${creatorUrl}/api/matching/advertisers/`)).json() as { advertisers: Advertiser[] };
  const advertiser = advertisers.find(item => item.name === "QA 조사 브랜드")!;
  await expect(dialog.getByLabel("희망 보수", { exact: true })).not.toHaveValue("");
  await dialog.getByLabel("희망 보수", { exact: true }).fill("1234567");
  await fillPitch(page);
  await dialog.getByRole("button", { name: "역제안 보내기" }).click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await expect(page.locator(".chat-main-header")).toContainText("제안 접수");
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json() as { offers: Offer[] };
  const offer = offers.find(item => item.advertiser.id === advertiser.id && !item.closed_at)!;
  expect(offer.creator_fee).toBe(1234567);
  expect(offer.delivered_at).toBeNull();
  expect(offer.expires_at).toBeNull();
  expect(offer.member_ready).toBe(false);
  await page.goto(`${creatorUrl}/?tab=market`);
  await expect(page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" }).getByRole("button", { name: "대화 이어가기" })).toBeVisible();
});

test("pitch protects edits and manually retries a lost response with the same request", async ({ page }) => {
  const dialog = await preparePitch(page);
  await fillPitch(page);
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  const guard = page.getByRole("dialog", { name: "저장하지 않은 변경사항" });
  await expect(guard).toBeVisible();
  await guard.getByRole("button", { name: "계속 작성" }).click();
  await expect(page.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue("제품 사용 장면을 소개하는 콘텐츠");
  const sent: unknown[] = [];
  await page.route("**/api/matching/advertisers/*/pitch/", async route => {
    sent.push(route.request().postDataJSON());
    const response = await route.fetch();
    if (sent.length === 1) await route.abort();
    else await route.fulfill({ response });
  });
  await dialog.getByRole("button", { name: "역제안 보내기" }).click();
  await expect(dialog.getByRole("button", { name: "전송 결과 다시 확인" })).toBeVisible();
  expect(sent).toHaveLength(1);
  await dialog.getByRole("button", { name: "전송 결과 다시 확인" }).click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  expect(sent).toHaveLength(2);
  expect(sent[1]).toEqual(sent[0]);
});

test("advertiser console has one profile and sends proposals without a campaign selector", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  await expect(page.getByRole("tab", { name: "내 의뢰" })).toHaveCount(0);
  await expect(page.locator(".company-info-summary")).toContainText("QA 승인 광고주");
  await page.goto(`${businessUrl}/?tab=creators`);
  const row = page.locator(".creator-row").first();
  await row.getByRole("button", { name: /대화 이어가기|제안하기/ }).click();
  if (await page.getByRole("button", { name: "제안 보내기", exact: true }).isVisible()) {
    await expect(page.locator(".campaign-picker")).toHaveCount(0);
    await expect(page.getByLabel("제안 메시지", { exact: true })).toBeVisible();
  } else if (new URL(page.url()).searchParams.get("thread")?.startsWith("draft:")) {
    await expect(page.getByLabel("제안 메시지", { exact: true })).toBeVisible();
    await expect(page.locator(".campaign-picker")).toHaveCount(0);
  } else await expect(page).toHaveURL(/thread=offer%3A/);
});

test("advertiser rows remain readable with keyboard, reduced motion and high contrast", async ({ page, isMobile }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  await page.emulateMedia({ reducedMotion: "reduce", forcedColors: "active" });
  const row = page.locator(".advertiser-row").first();
  const detail = row.getByRole("button", { name: /기업 보기|기업 접기/ });
  await detail.focus();
  await expect(detail).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(detail).toHaveAttribute("aria-expanded", "true");
  if (isMobile) await detail.tap();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  const border = await row.evaluate(element => parseFloat(getComputedStyle(element).borderBottomWidth));
  expect(border).toBeLessThanOrEqual(1);
});
