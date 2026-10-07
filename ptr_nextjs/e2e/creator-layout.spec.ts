import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, creatorUrl } from "./qa";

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

  for (const width of [1440, 921, 920, 768, 767, 640, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    const expectedInset = width >= 921 ? 40 : width >= 640 ? 24 : 16;
    const expectedTop = width >= 921 ? 40 : width >= 768 ? 24 : 16;

    await page.goto(`${creatorUrl}/?tab=workspace`);
    await expect(content.locator(".chat-overview > .section-header")).toBeVisible();
    const overview = await geometry(page, ".chat-overview > .section-header");

    await page.goto(`${creatorUrl}/?tab=market`);
    await expect(content.locator(".creator-market > .section-header")).toBeVisible();
    const market = await geometry(page, ".creator-market > .section-header");

    await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
    await expect(content.locator(".creator-channel-view .channel-summary:visible")).toBeVisible();
    const channel = await geometry(page, ".creator-channel-view .channel-summary");

    await page.goto(`${creatorUrl}/?tab=settings`);
    await expect(content.locator(".settings-groups > .section-header")).toBeVisible();
    const settings = await geometry(page, ".settings-groups > .section-header");

    await page.goto(`${creatorUrl}/?tab=workspace`);
    await expect(content.locator(".chat-overview > .section-header")).toBeVisible();
    if (await content.locator(".chat-overview-mobile-stages:visible").isVisible())
      await content.getByRole("tab", { name: /^진행 전/ }).click();
    await content
      .locator(".chat-overview-card-main:visible")
      .filter({ hasText: "QA 조건 협의 · 양측 승인" })
      .click();
    await expect(content.locator(".chat-main-header")).toBeVisible();
    await expect(content.locator(".room-composer")).toBeVisible();
    const room = await geometry(page, ".chat-main-header");

    for (const [name, actual, hasContext] of [
      ["workspace", overview, true],
      ["market", market, true],
      ["channel", channel, false],
      ["settings", settings, false],
      ["room", room, true],
    ] as const) {
      const contextDesktop = hasContext && width >= 921;
      const frameWidth = contextDesktop
        ? width - 248 * 2
        : Math.min(1120, width - (width >= 921 ? 248 : 0));
      const inset = contextDesktop ? 24 : expectedInset;
      const top = contextDesktop ? 18 : name === "room" && width <= 920 ? 0 : expectedTop;
      const label = `${name} at ${width}px`;
      expect(Math.abs(actual.frameWidth - frameWidth), label).toBeLessThanOrEqual(1);
      expect(Math.abs(actual.contextWidth - (contextDesktop ? 248 : 0)), label).toBeLessThanOrEqual(
        1,
      );
      expect(Math.abs(actual.left - inset), label).toBeLessThanOrEqual(1);
      expect(Math.abs(actual.right - inset), label).toBeLessThanOrEqual(1);
      expect(Math.abs(actual.top - top), label).toBeLessThanOrEqual(1);
      expect(actual.overflow, label).toBeLessThanOrEqual(1);
    }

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

test("광고주 채팅도 공통 프레임과 협업 현황 제목을 사용한다", async ({ page }) => {
  await businessLogin(page);
  await expect(page.locator('.console[data-console-role="business"]')).toBeVisible();
  await expect(page.locator(".chat-overview > .section-header")).toContainText("협업 현황");
  const frame = await page
    .locator(".console-content")
    .evaluate((element) => element.getBoundingClientRect());
  expect(frame.width).toBeLessThanOrEqual(1120);
});
