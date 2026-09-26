import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, openChat } from "./qa";

async function expectAlignedWithContent(page: Page, selector: string) {
  const positions = await page.evaluate(target => {
    const element = document.querySelector(target)?.getBoundingClientRect();
    return element?.left;
  }, selector);
  expect(positions).toBeDefined();
  // 본문 자체에는 반응형 좌우 padding이 있으므로 첫 요소끼리 정렬을 비교한다.
  const expected = await page.locator(".console-content").evaluate(element => element.getBoundingClientRect().left + parseFloat(getComputedStyle(element).paddingLeft));
  expect(Math.abs(positions! - expected)).toBeLessThanOrEqual(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
}

test("advertiser tabs and chat share the same responsive frame", async ({ page }) => {
  await businessLogin(page);
  for (const width of [1440, 1200, 921, 920, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });

    await page.goto(`${businessUrl}/?tab=workspace`);
    await expect(page.getByRole("heading", { name: "협업 현황" })).toBeVisible();
    await expectAlignedWithContent(page, ".chat-overview > .section-header");

    await page.goto(`${businessUrl}/?tab=creators`);
    await expect(page.getByRole("heading", { name: "인플루언서 탐색" })).toBeVisible();
    await expect(page.getByRole("button", { name: "브랜디드 PPL" })).toBeVisible();
    await expectAlignedWithContent(page, ".discovery > .section-header");
    await expectAlignedWithContent(page, ".discovery-heading-tools");

    await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
    await expect(page.getByRole("tab", { name: "광고주 정보" })).toHaveAttribute("aria-selected", "true");
    await expectAlignedWithContent(page, ".business-summary");
    await page.getByRole("tab", { name: "내 의뢰" }).click();
    await expect(page.getByRole("region", { name: "내 의뢰" })).toBeVisible();
    await expectAlignedWithContent(page, ".business-requests");
    const listWidth = await page.locator(".business-requests").evaluate(element => element.getBoundingClientRect().width);
    if (width >= 921 && listWidth >= 840) await expect(page.locator(".business-requests .market-detail")).toBeVisible();
    else await expect(page.locator(".business-requests .market-detail")).toBeHidden();
  }
});

test("advertiser chat keeps its composer at the bottom within an 800px conversation", async ({ page }) => {
  await businessLogin(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  for (const width of [1440, 921, 920, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    // visualViewport의 resize가 반영된 다음 프레임까지 기다린다.
    await expect(async () => {
      const sizes = await page.evaluate(() => {
        const main = document.querySelector(".chat-main")!.getBoundingClientRect();
        const composer = document.querySelector(".chat-main .room-composer")!.getBoundingClientRect();
        const header = document.querySelector(".chat-main-header")!.getBoundingClientRect();
        const next = document.querySelector(".workspace-next-action")!.getBoundingClientRect();
        return {
          main: { left: main.left, right: main.right },
          composer: { left: composer.left, right: composer.right, width: composer.width, bottom: composer.bottom },
          header: { left: header.left },
          next: { left: next.left },
          overflow: document.documentElement.scrollWidth - innerWidth,
        };
      });
      expect(sizes.overflow).toBeLessThanOrEqual(1);
      expect(sizes.composer.width).toBeLessThanOrEqual(800);
      expect(Math.abs(sizes.header.left - sizes.next.left)).toBeLessThanOrEqual(1);
      expect(sizes.composer.left).toBeGreaterThanOrEqual(sizes.main.left);
      expect(sizes.composer.right).toBeLessThanOrEqual(sizes.main.right);
      expect(sizes.composer.bottom).toBeGreaterThan(850);
    }).toPass({ timeout: 3000 });
  }
});

test("advertiser discovery keeps PPL types visible and labels accessible", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  const directory = page.getByRole("region", { name: "탐색" });
  await expect(directory.getByRole("heading", { name: "인플루언서 탐색" })).toBeVisible();
  await expect(directory.getByText("협업 조건과 시청자 구성을 비교해 캠페인에 맞는 채널을 찾으세요.")).toHaveCount(0);
  const search = directory.getByRole("search", { name: "검색 조건" });
  await expect(search.getByRole("textbox", { name: "검색" })).toBeVisible();
  await expect(search.getByRole("combobox", { name: /정렬/ })).toBeVisible();
  await expect(directory.getByRole("button", { name: /문의 캠페인/ })).toBeVisible();
  const ppl = directory.getByRole("button", { name: "브랜디드 PPL" });
  await expect(ppl).toBeVisible();
  await ppl.click();
  await expect(ppl).toHaveAttribute("aria-pressed", "true");
  await expect(directory.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".discovery-row")).toHaveCount(1);
  await search.locator(".filter-toggle").click();
  await expect(directory.locator("#discovery-filter-panel").getByRole("spinbutton", { name: "희망 보수 최소", exact: true })).toBeVisible();
  await expect(directory.locator("#discovery-filter-panel").getByRole("checkbox", { name: "진행 중 제외" })).toBeVisible();
});

test("advertiser request deep links and browser back restore the list on narrow screens", async ({ page }) => {
  await businessLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  const requests = page.getByRole("region", { name: "내 의뢰" });
  const list = requests.getByRole("group", { name: "내 의뢰 목록" });
  await expect(list).toBeVisible();
  await list.getByRole("button", { name: /QA 조건 협의 · 양측 승인/ }).click();
  await expect(requests.getByRole("heading", { name: "QA 조건 협의 · 양측 승인", level: 3 })).toBeVisible();
  const requestId = new URL(page.url()).searchParams.get("request");
  expect(requestId).toBeTruthy();

  await page.reload();
  await expect(requests.getByRole("heading", { name: "QA 조건 협의 · 양측 승인", level: 3 })).toBeVisible();
  await requests.getByRole("button", { name: "← 의뢰 목록" }).click();
  await expect(list).toBeVisible();
  expect(new URL(page.url()).searchParams.has("request")).toBe(false);

  await list.getByRole("button", { name: /QA 운영 의뢰 · 상담/ }).click();
  await expect(requests.getByRole("heading", { name: "QA 운영 의뢰 · 상담", level: 3 })).toBeVisible();
  await page.goBack();
  await expect(list).toBeVisible();
  expect(new URL(page.url()).searchParams.has("request")).toBe(false);

  await page.goto(`${businessUrl}/?tab=company&companyTab=requests&request=${requestId}`);
  await expect(requests.getByRole("heading", { name: "QA 조건 협의 · 양측 승인", level: 3 })).toBeVisible();
});

test("advertiser request empty state keeps the new request action", async ({ page }) => {
  await businessLogin(page);
  await page.route("**/api/business/campaigns/", async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { campaigns: [] } });
  });
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  const requests = page.getByRole("region", { name: "내 의뢰" });
  await expect(requests.getByRole("heading", { name: "내 의뢰" })).toBeVisible();
  await expect(requests.getByRole("heading", { name: "아직 작성한 의뢰가 없습니다" })).toBeVisible();
  await expect(requests.getByRole("button", { name: "+ 새 의뢰" })).toBeVisible();
  await expect(requests.getByRole("group", { name: "내 의뢰 목록" })).toHaveCount(0);
});

test("desktop request selection follows browser history", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  const requests = page.getByRole("region", { name: "내 의뢰" });
  const list = requests.getByRole("group", { name: "내 의뢰 목록" });
  await expect(list).toBeVisible();
  await list.getByRole("button", { name: /QA 조건 협의 · 양측 승인/ }).click();
  const firstRequest = new URL(page.url()).searchParams.get("request");
  await list.getByRole("button", { name: /QA 광고주 초안 · 편집/ }).click();
  await expect(requests.getByRole("heading", { name: "QA 광고주 초안 · 편집", level: 3 })).toBeVisible();
  await page.goBack();
  await expect(requests.getByRole("heading", { name: "QA 조건 협의 · 양측 승인", level: 3 })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("request")).toBe(firstRequest);
});
