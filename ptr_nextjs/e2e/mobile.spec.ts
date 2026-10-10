import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, creatorUrl } from "./qa";

test("mobile creator channel shows performance first without horizontal overflow", async ({
  page,
}) => {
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
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
  ).toBeLessThanOrEqual(1);
}

test("mobile chat list, detail, composer, and drawer navigation", async ({ page }) => {
  await businessLogin(page);
  const overview = page.locator(".chat-overview");
  await expect(overview.getByRole("searchbox", { name: "상대·협업 찾기" })).toBeVisible();
  await overview.getByRole("button", { name: "전체 협업 보기" }).click();
  await overview.getByRole("button", { name: "진행 전", exact: true }).click();
  await expect(overview.locator(".chat-home-stages")).toBeVisible();
  await expectNoHorizontalOverflow(page);
  await expect(page.getByRole("button", { name: "메뉴 열기" })).toBeVisible();
  await openMenu(page);
  const search = page.locator(".chat-panel").getByRole("searchbox", { name: "상대·협업 찾기" });
  await search.fill("QA 조건 협의 · 양측 승인");
  await page
    .locator(".workspace-room-item")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  await expect(page.locator(".chat-main-header")).toContainText("QA 조건 협의 · 양측 승인");
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("모바일 입력 확인");
  await expect(page.getByRole("textbox", { name: "메시지 입력" })).toHaveValue("모바일 입력 확인");
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  await expect(overview.getByRole("searchbox", { name: "상대·협업 찾기" })).toBeVisible();
  await openMenu(page);
  await page
    .getByRole("navigation", { name: "광고주 메뉴" })
    .getByRole("button", { name: "탐색" })
    .click();
  await expect(page.locator(".console-sidebar")).toBeHidden();
  const guard = page.getByRole("dialog", { name: "저장하지 않은 변경사항" });
  await expect(guard).toContainText("작성 중인 메시지가 있어요");
  await guard.getByRole("button", { name: "내용 버리고 이동" }).click();
  await expect(page.getByRole("search", { name: "검색 조건" })).toBeVisible();
});

test("mobile chat composer sends a maximum-length multiline message", async ({ page }) => {
  await businessLogin(page);
  await openMenu(page);
  const search = page.locator(".chat-panel").getByRole("searchbox", { name: "상대·협업 찾기" });
  await search.fill("QA 조건 협의 · 양측 승인");
  await page
    .locator(".workspace-room-item")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .click();

  const dock = page.locator(".chat-composer-dock");
  await expect(dock.locator(".chat-composer-footer")).toHaveCount(0);
  const messageInput = page.getByRole("textbox", { name: "메시지 입력" });
  const longMessage = Array.from(
    { length: 100 },
    (_, index) => `문단 ${index + 1}: 모바일에서도 줄바꿈과 긴 협업 대화를 안정적으로 입력합니다.`,
  )
    .join("\n")
    .slice(0, 3000);
  await messageInput.fill(longMessage);
  await expect(messageInput).toHaveValue(longMessage);
  const dimensions = await messageInput.evaluate((element) => ({
    height: element.getBoundingClientRect().height,
    scrollHeight: element.scrollHeight,
  }));
  expect(dimensions.height).toBeLessThanOrEqual(244);
  expect(dimensions.scrollHeight).toBeGreaterThan(dimensions.height);
  await expect(dock.getByText("3,000 / 3,000자")).toBeVisible();
  await expectNoHorizontalOverflow(page);

  await page.getByRole("button", { name: "메시지 보내기" }).click();
  const sentMessage = page.locator(".room-bubble.mine p").last();
  await expect.poll(() => sentMessage.evaluate((element) => element.textContent)).toBe(longMessage);
  await expectNoHorizontalOverflow(page);
});

test("mobile creator discovery stays on the advertiser list", async ({ page }) => {
  await creatorLogin(page);
  await openMenu(page);
  await page
    .getByRole("navigation", { name: "인플루언서 메뉴" })
    .getByRole("button", { name: "탐색" })
    .click();
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(row).toBeVisible();
  await expect(row.getByRole("link", { name: "공식 사이트" })).toBeVisible();
  await expect(row.getByRole("link", { name: "최근 PPL 영상" })).toHaveCount(0);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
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
  await expect(page.getByRole("searchbox", { name: "상대·협업 찾기" })).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
