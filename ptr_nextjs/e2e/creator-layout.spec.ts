import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

type PageGeometry = {
  frameWidth: number;
  left: number;
  right: number;
  top: number;
  overflow: number;
  contextWidth: number;
};

async function geometry(page: Page, selector: string): Promise<PageGeometry> {
  let result: PageGeometry | null = null;
  await expect
    .poll(async () => {
      // Select and measure in one browser task: streaming may detach a locator
      // between its resolution and a separate element evaluation.
      result = await page.evaluate((targetSelector) => {
        const element = Array.from(
          document.querySelectorAll<HTMLElement>(`.console-content ${targetSelector}`),
        ).find((target) => target.getBoundingClientRect().width > 0);
        const container = element?.closest<HTMLElement>(".console-content");
        if (!element || !container) return null;
        const frame = container.getBoundingClientRect();
        const target = element.getBoundingClientRect();
        return {
          frameWidth: frame.width,
          left: target.left - frame.left,
          right: frame.right - target.right,
          top: target.top - frame.top,
          overflow: document.documentElement.scrollWidth - window.innerWidth,
          contextWidth:
            container
              .closest(".console")
              ?.querySelector<HTMLElement>(".console-context-rail")
              ?.getBoundingClientRect().width ?? 0,
        };
      }, selector);
      return result;
    })
    .not.toBeNull();
  return result!;
}

test("인플루언서 본문과 우측 패널이 화면 폭에 맞는 프레임을 사용한다", async ({ page }) => {
  await creatorLogin(page);
  const content = page.locator(".console-content:visible");

  for (const width of [320, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(`${creatorUrl}/console`);
    await expect(content.locator(".creator-home > .console-page-header")).toBeVisible();
    const home = await geometry(page, ".creator-home > .console-page-header");
    const homeTitle = await geometry(page, ".creator-home > .console-page-header h2");
    const homeIntro = await geometry(
      page,
      ".creator-home > .console-page-header .console-page-intro",
    );
    const homeSearch = await geometry(page, ".creator-home > .home-search");
    const homeIntroHeight = await content
      .locator(".creator-home > .console-page-header .console-page-intro")
      .evaluate((el) => el.getBoundingClientRect().height);
    const homeSearchGap = homeSearch.top - homeIntro.top - homeIntroHeight;
    const homeStyle = await content
      .locator(".creator-home > .console-page-header h2")
      .evaluate((el) => {
        const style = getComputedStyle(el);
        return [style.fontSize, style.lineHeight, style.fontWeight];
      });

    for (const [url, selector] of [
      ["/console/discover", ".creator-market > .console-page-header"],
      ["/console/chat", ".chat-overview > .console-page-header"],
      ["/console/channels", ".creator-channel-view > .console-page-header"],
    ]) {
      await page.goto(`${creatorUrl}${url}`);
      const header = content.locator(selector);
      await expect(header).toBeVisible();
      const actual = await geometry(page, selector);
      expect(Math.abs(actual.left - home.left)).toBeLessThanOrEqual(1);
      expect(Math.abs(actual.top - home.top)).toBeLessThanOrEqual(1);
      expect(actual.overflow).toBeLessThanOrEqual(1);
      const title = await geometry(page, `${selector} h2`);
      const intro = await geometry(page, `${selector} .console-page-intro`);
      expect(Math.abs(title.left - homeTitle.left), `${url} title left`).toBeLessThanOrEqual(1);
      expect(Math.abs(title.top - homeTitle.top), `${url} title top`).toBeLessThanOrEqual(1);
      expect(Math.abs(intro.top - homeIntro.top), `${url} description top`).toBeLessThanOrEqual(1);
      const controlSelector =
        url === "/console/discover"
          ? ".discovery-toolbar"
          : url === "/console/chat"
            ? ".chat-home-search"
            : ".channel-summary";
      const controls = await geometry(page, controlSelector);
      // Wrapped mobile descriptions keep their natural height; the gap below them remains shared.
      const introHeight = await header
        .locator(".console-page-intro")
        .evaluate((el) => el.getBoundingClientRect().height);
      expect(
        Math.abs(controls.top - intro.top - introHeight - homeSearchGap),
        `${url} content gap`,
      ).toBeLessThanOrEqual(1);
      if (width >= 921)
        expect(Math.abs(controls.top - homeSearch.top), `${url} content top`).toBeLessThanOrEqual(
          1,
        );
      expect(
        await header.locator("h2").evaluate((el) => {
          const style = getComputedStyle(el);
          return [style.fontSize, style.lineHeight, style.fontWeight];
        }),
      ).toEqual(homeStyle);
      await expect(header.locator(".console-page-intro")).toBeVisible();
      if (url === "/console/discover") {
        await expect(header.locator(".discovery-count")).toHaveCount(0);
        await expect(content.locator(".discovery-count")).toHaveCount(0);
      }
      if (url === "/console/chat") {
        await expect(content.getByRole("searchbox", { name: "상대·협업 찾기" })).toBeVisible();
      }
      if (url === "/console/channels") {
        await expect(content.locator(".channel-summary")).toBeVisible();
        await content.getByRole("tab", { name: "시청자", exact: true }).click();
        await expect(content.getByRole("tab", { name: "시청자", exact: true })).toHaveAttribute(
          "aria-selected",
          "true",
        );
      }
    }

    await page.goto(`${creatorUrl}/console/chat`);
    await content.getByRole("button", { name: "전체 협업 보기", exact: true }).click();
    await content
      .locator(".chat-overview-card-main:visible")
      .filter({ hasText: "QA 조건 협의 · 양측 승인" })
      .click();
    await expect(content.locator(".chat-main-header")).toBeVisible();
    await expect(content.locator(".room-composer")).toBeVisible();

    const roomLayout = await content.evaluate((element) => {
      const messages = element
        .querySelector<HTMLElement>(".room-messages")!
        .getBoundingClientRect();
      const composer = element
        .querySelector<HTMLElement>(".room-composer")!
        .getBoundingClientRect();
      const dock = element
        .querySelector<HTMLElement>(".chat-composer-dock")!
        .getBoundingClientRect();
      return {
        composerWidth: composer.width,
        centerGap: Math.abs(
          (composer.left + composer.right) / 2 - (messages.left + messages.right) / 2,
        ),
        bottomGap: window.innerHeight - dock.bottom,
      };
    });
    expect(roomLayout.composerWidth).toBeLessThanOrEqual(801);
    expect(roomLayout.centerGap).toBeLessThanOrEqual(1);
    expect(Math.abs(roomLayout.bottomGap)).toBeLessThanOrEqual(1);
  }
});

test("광고주 채팅의 기존 헤더와 본문은 가로 넘침 없이 유지된다", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=workspace`);
  await expect(page.locator('.console[data-console-role="business"]')).toBeVisible();
  await expect(page.locator(".chat-task-home > .section-header")).toContainText("채팅");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
  ).toBeLessThanOrEqual(1);
});
