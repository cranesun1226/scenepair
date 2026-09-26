import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, creatorUrl, showCompanyCampaigns } from "./qa";

test("mobile creator channel shows performance first without horizontal overflow", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  await expect(page.getByRole("tab", { name: "성과" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".metric-grid .metric")).toHaveCount(4);
  await expectNoHorizontalOverflow(page);
  await page.getByRole("tab", { name: "시청자" }).click();
  await expect(page.getByRole("heading", { name: "시청자 연령·성별" })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});

async function openMenu(page: Page) {
  await page.getByRole("button", { name: "메뉴 열기" }).click();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await expect(page.locator(".console-account-trigger")).toBeInViewport();
}

async function expectNoHorizontalOverflow(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
}

test("mobile chat list, detail, composer, and drawer navigation", async ({ page }) => {
  await businessLogin(page);
  const overview = page.locator(".chat-overview");
  await expect(overview.getByRole("searchbox", { name: "협업 현황 검색" })).toBeVisible();
  await overview.getByRole("tab", { name: /대화 시작 전/ }).click();
  await expect(overview.locator(".chat-overview-column.mobile-selected")).toContainText("대화 시작 전");
  await expectNoHorizontalOverflow(page);
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeVisible();
  await openMenu(page);
  const search = page.getByRole("searchbox", { name: "채팅 검색" });
  await search.fill("QA 조건 협의 · 양측 승인");
  await page.locator(".workspace-room-item").filter({ hasText: "QA 조건 협의 · 양측 승인" }).click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.locator(".chat-main-header")).toContainText("QA 조건 협의 · 양측 승인");
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("모바일 입력 확인");
  await expect(page.getByRole("textbox", { name: "메시지 입력" })).toHaveValue("모바일 입력 확인");
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "협업 현황으로" }).click();
  await expect(overview.getByRole("searchbox", { name: "협업 현황 검색" })).toBeVisible();
  await openMenu(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.getByRole("search", { name: "검색 조건" })).toBeVisible();
});

test("mobile chat list opens the operator consultation without horizontal overflow", async ({ page }) => {
  await businessLogin(page);
  await openMenu(page);
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel).toContainText("협업 진행 중");
  await expect(panel).toContainText("대화 시작 전");
  await panel.getByRole("searchbox", { name: "채팅 검색" }).fill("QA 운영 의뢰 · 상담");
  const row = panel.locator(".workspace-room-row").filter({ hasText: "QA 운영 의뢰 · 상담" });
  await expect(row).toContainText("내 할 일");
  await expect(row.getByRole("button", { name: /고정하기/ })).toBeVisible();
  const widths = await row.evaluate(element => ({ row: element.getBoundingClientRect().width, panel: element.closest(".chat-panel")!.getBoundingClientRect().width }));
  expect(widths.row).toBeLessThanOrEqual(widths.panel + 1);
  await row.locator(".workspace-room-item").click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.locator(".chat-main")).toContainText("목표 시청자를 확인해 주세요.");
  await expectNoHorizontalOverflow(page);
});

test("mobile chat composer sends a maximum-length multiline message", async ({ page }) => {
  await businessLogin(page);
  await openMenu(page);
  const search = page.getByRole("searchbox", { name: "채팅 검색" });
  await search.fill("QA 조건 협의 · 양측 승인");
  await page.locator(".workspace-room-item").filter({ hasText: "QA 조건 협의 · 양측 승인" }).click();

  const dock = page.locator(".chat-composer-dock");
  await expect(dock.locator(".chat-composer-footer")).toHaveCount(0);
  const messageInput = page.getByRole("textbox", { name: "메시지 입력" });
  const longMessage = Array.from({ length: 100 }, (_, index) => `문단 ${index + 1}: 모바일에서도 줄바꿈과 긴 협업 대화를 안정적으로 입력합니다.`).join("\n").slice(0, 3000);
  await messageInput.fill(longMessage);
  await expect(messageInput).toHaveValue(longMessage);
  const dimensions = await messageInput.evaluate(element => ({ height: element.getBoundingClientRect().height, scrollHeight: element.scrollHeight }));
  expect(dimensions.height).toBeLessThanOrEqual(244);
  expect(dimensions.scrollHeight).toBeGreaterThan(dimensions.height);
  await expect(dock.getByText("3,000 / 3,000자")).toBeVisible();
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "메시지 보내기" }).click();
  const sentMessage = page.locator(".room-bubble.mine p").last();
  await expect.poll(() => sentMessage.evaluate(element => element.textContent)).toBe(longMessage);
  await expectNoHorizontalOverflow(page);
});

test("mobile creator discovery stays on the advertiser list", async ({ page }) => {
  await creatorLogin(page);
  await openMenu(page);
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const market = page.locator(".creator-market");
  const company = await showCompanyCampaigns(page, "QA 승인 광고주");
  const row = company.locator(".campaign-row").filter({ hasText: "QA 공개 모집 · 지원 시작" });
  await expect(row).toBeVisible();
  await expect(row).toContainText("기획 PPL");
  await expect(market.getByRole("search", { name: "검색 조건" })).toBeVisible();
  await expect(market.locator(".market-detail")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);
});

test("mobile advertiser campaign form and channel list", async ({ page }) => {
  await businessLogin(page);
  await openMenu(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "광고" }).click();
  await page.getByRole("tab", { name: "내 의뢰" }).click();
  await page.getByRole("button", { name: "+ 새 의뢰" }).click();
  const form = page.getByRole("dialog", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("모바일 작성 확인");
  await form.getByRole("button", { name: /2\. 목표/ }).click();
  await expect(form.getByRole("button", { name: /2\. 목표/ })).toHaveAttribute("aria-expanded", "true");
  await form.locator("#campaign-objective").click();
  await form.getByRole("option", { name: "브랜드·제품 인지도" }).click();
  await expectNoHorizontalOverflow(page);
  await form.getByRole("button", { name: "닫기" }).first().click();
  await page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }).getByRole("button", { name: "변경 버리기" }).click();

  await openMenu(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명 검색").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  const market = page.locator(".creator-market");
  const row = market.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".discovery-row").first();
  await expect(row.getByRole("link", { name: /QA 라이프 채널/ })).toBeVisible();
  await expect(search).toBeVisible();
  await expect(market.locator(".market-detail")).toHaveCount(0);
  await expectNoHorizontalOverflow(page);
});

test("console switches from drawer to fixed sidebar at 921px", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "mobile-390");
  await businessLogin(page);
  await page.setViewportSize({ width: 920, height: 900 });
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeVisible();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expectNoHorizontalOverflow(page);

  await page.setViewportSize({ width: 921, height: 900 });
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeHidden();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "채팅 검색" })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
