import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, openChat } from "./qa";

async function expectAlignedWithContent(page: Page, selector: string) {
  await expect(page.locator(".console-main:visible .console-skeleton:visible")).toHaveCount(0);
  const target = selector.endsWith(":visible") ? selector : `${selector}:visible`;
  const positions = await page
    .locator(target)
    .first()
    .evaluate((element) => {
      const content = element.closest(".console-content")!;
      return {
        actual: element.getBoundingClientRect().left,
        expected:
          content.getBoundingClientRect().left + parseFloat(getComputedStyle(content).paddingLeft),
      };
    });
  // 본문 자체에는 반응형 좌우 padding이 있으므로 첫 요소끼리 정렬을 비교한다.
  expect(Math.abs(positions.actual - positions.expected)).toBeLessThanOrEqual(1);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
}

test("advertiser tabs and chat share the same responsive frame", async ({ page }) => {
  await businessLogin(page);
  for (const width of [1440, 1200, 921, 920, 768, 767, 640, 390, 320]) {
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
    await expect(page.getByRole("heading", { name: "QA 승인 광고주", exact: true })).toBeVisible();
    await expectAlignedWithContent(page, ".business-summary");

    const companyInset = await page
      .locator(".console-content:visible")
      .evaluate((element) => getComputedStyle(element).paddingLeft);
    await page.goto(`${businessUrl}/?tab=settings`);
    await expect(page.locator(".settings-groups > .section-header:visible")).toBeVisible();
    await expectAlignedWithContent(page, ".settings-groups > .section-header:visible");
    await expect(page.locator(".console-content:visible")).toHaveCSS("padding-left", companyInset);
    await expect(page.locator(".console-content:visible")).toHaveCSS(
      "padding-top",
      width >= 921 ? "40px" : width >= 768 ? "24px" : "16px",
    );
  }
});

test("advertiser chat keeps its composer at the bottom within an 800px conversation", async ({
  page,
}) => {
  await businessLogin(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  for (const width of [1440, 921, 920, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    // visualViewport의 resize가 반영된 다음 프레임까지 기다린다.
    await expect(async () => {
      const sizes = await page.evaluate(() => {
        const main = document.querySelector(".chat-main")!.getBoundingClientRect();
        const composer = document
          .querySelector(".chat-main .room-composer")!
          .getBoundingClientRect();
        const header = document.querySelector(".chat-main-header")!.getBoundingClientRect();
        const next = document.querySelector(".workspace-next-action")!.getBoundingClientRect();
        return {
          main: { left: main.left, right: main.right },
          composer: {
            left: composer.left,
            right: composer.right,
            width: composer.width,
            bottom: composer.bottom,
          },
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
  await expect(
    directory.getByText("협업 조건과 시청자 구성을 비교해 캠페인에 맞는 채널을 찾으세요."),
  ).toHaveCount(0);
  const search = directory.getByRole("search", { name: "검색 조건" });
  await expect(search.getByRole("textbox", { name: "검색" })).toBeVisible();
  await expect(search.getByRole("combobox", { name: /정렬/ })).toBeVisible();
  await expect(directory.locator(".campaign-picker")).toHaveCount(0);
  const ppl = directory.getByRole("button", { name: "브랜디드 PPL" });
  await expect(ppl).toBeVisible();
  await ppl.click();
  await expect(ppl).toHaveAttribute("aria-pressed", "true");
  await expect(
    directory.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".discovery-row"),
  ).toHaveCount(16);
  const filter = search.locator(".filter-toggle");
  if (await filter.isVisible()) await filter.click();
  await expect(
    page
      .locator("#discovery-filter-panel")
      .getByRole("spinbutton", { name: "광고비 최소", exact: true }),
  ).toBeVisible();
  await expect(
    page.locator("#discovery-filter-panel").getByRole("checkbox", { name: "진행 중 제외" }),
  ).toBeVisible();
});
