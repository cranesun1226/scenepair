import { artifactDirectory } from "./artifacts";
import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";

for (const role of ["creator", "business"] as const) {
  test(`${role}: 모바일 탐색 시트는 스크롤·높이 변경·닫기 후 위치를 보존한다`, async ({
    page,
  }, info) => {
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    // The creator login redirect must finish before navigating to discovery in WebKit.
    await page.waitForLoadState("networkidle");
    const origin = role === "creator" ? creatorUrl : businessUrl;
    for (const width of [320, 390, 768]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(`${origin}/?tab=${role === "creator" ? "market" : "creators"}`);
      await expect(
        page.locator(role === "creator" ? ".advertiser-row" : ".creator-row").first(),
      ).toBeVisible();
      await expect(page.locator(".discovery-list")).toHaveAttribute("aria-busy", "false");
      // Isolated layout fixture: represent a long result list without creating service data.
      await page.locator(".discovery-panel-results").evaluate((node) => {
        (node as HTMLElement).style.minHeight = "2000px";
      });
      await page.evaluate(() => scrollTo(0, 80));
      await expect.poll(() => page.evaluate(() => scrollY)).toBe(80);
      const trigger = page.locator(".context-panel-trigger");
      if (width === 390) await trigger.press("Enter");
      else await trigger.tap();
      const panel = page.getByRole("dialog", { name: "탐색 조건", exact: true });
      await expect(panel).toBeVisible();
      const heading = panel.getByRole("heading", { name: "탐색 조건", exact: true });
      await expect(heading.locator("button")).toHaveCount(0);
      await expect(heading).toHaveCSS("box-shadow", "none");
      if (role === "creator") {
        const row = (await panel.locator(".advertiser-contact-filter").boundingBox())!;
        const helper = (await panel
          .locator(".discovery-filter-body > .small-muted")
          .boundingBox())!;
        const reset = (await panel
          .getByRole("button", { name: "검색 조건 초기화", exact: true })
          .boundingBox())!;
        expect(Math.abs(row.x - helper.x)).toBeLessThanOrEqual(1);
        expect(Math.abs(row.x - reset.x)).toBeLessThanOrEqual(1);
        expect(helper.y - row.y - row.height).toBeLessThanOrEqual(24);
        expect(reset.y - helper.y - helper.height).toBeLessThanOrEqual(24);
      }
      const body = panel.locator(".chat-tool-body");
      // A long sheet must scroll internally while the discovery page keeps its position.
      await body.evaluate((node) => {
        const filler = document.createElement("div");
        filler.dataset.scrollFixture = "true";
        filler.style.height = "1200px";
        filler.style.flexShrink = "0";
        node.append(filler);
        node.scrollTop = 180;
      });
      await expect.poll(() => body.evaluate((node) => node.scrollTop)).toBe(180);
      await expect.poll(() => page.evaluate(() => scrollY)).toBe(80);
      await body.evaluate((node) => {
        node.scrollTop = 0;
      });
      const checkbox = panel.getByRole("checkbox", { name: "진행 중 제외", exact: true });
      await checkbox.check();
      for (const height of [620, 360, 844]) {
        // Desktop emulation of changing visible height; not a claim about an iOS keyboard.
        await page.setViewportSize({ width, height });
        await expect
          .poll(() => panel.evaluate((node) => getComputedStyle(node).position))
          .toBe("fixed");
        await expect
          .poll(() => panel.evaluate((node) => Math.round(node.getBoundingClientRect().top)))
          .toBe(0);
        await expect
          .poll(() => panel.evaluate((node) => Math.round(node.getBoundingClientRect().bottom)))
          .toBe(height);
        await expect(checkbox).toBeChecked();
        await expect.poll(() => page.evaluate(() => scrollY)).toBe(80);
        await expect(
          panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }),
        ).toBeInViewport({ ratio: 1 });
      }
      await page.screenshot({
        path: `${artifactDirectory}/mobile-scroll-${role}-${width}-${info.project.name}.png`,
      });
      await page.keyboard.press("Escape");
      await expect(panel).not.toBeVisible();
      await expect(trigger).toBeFocused();
      await expect.poll(() => page.evaluate(() => scrollY)).toBe(80);
      await expect(page.locator("body")).not.toHaveCSS("overflow", "hidden");
      await trigger.tap();
      await expect(checkbox).toBeChecked();
      await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).tap();
      await expect.poll(() => page.evaluate(() => scrollY)).toBe(80);
      await page.reload();
      await expect(panel).not.toBeVisible();
      await trigger.tap();
      await expect(checkbox).toBeChecked();
      await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).tap();
    }
  });

  test(`${role}: 협업 관리 시트는 작은 높이에서도 대화 초안과 내부 스크롤을 보존한다`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    await openChat(page, "QA 가이드 전달 · 인플루언서 확인");
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await input.fill("미전송 모바일 초안\n높이가 바뀌어도 유지");
    const trigger = page.getByRole("button", { name: "협업 관리", exact: true });
    await trigger.tap();
    const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
    await expect(panel.getByRole("button", { name: "월 달력", exact: true })).not.toBeVisible();
    await panel
      .locator("summary")
      .filter({ hasText: /^일정$/ })
      .click();
    await expect(panel.getByRole("button", { name: "월 달력", exact: true })).toBeVisible();
    const heading = panel.getByRole("heading", { name: "협업 관리", exact: true });
    await expect(heading.locator("button")).toHaveCount(0);
    await expect(heading).toHaveCSS("box-shadow", "none");
    for (const height of [360, 620, 844]) {
      await page.setViewportSize({ width: 390, height });
      await expect
        .poll(() => panel.evaluate((node) => getComputedStyle(node).position))
        .toBe("fixed");
      await expect
        .poll(() => panel.evaluate((node) => Math.round(node.getBoundingClientRect().bottom)))
        .toBe(height);
      await expect(
        panel.getByRole("button", { name: "협업 관리 닫기", exact: true }),
      ).toBeInViewport({ ratio: 1 });
      const body = panel.locator(".chat-tool-body");
      await body.evaluate((node) => {
        node.scrollTop = 100;
      });
      await expect.poll(() => body.evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
      await expect.poll(() => page.evaluate(() => scrollY)).toBe(0);
    }
    await page.screenshot({
      path: `${artifactDirectory}/mobile-scroll-chat-${role}-${info.project.name}.png`,
    });
    await page.keyboard.press("Escape");
    await expect(panel).not.toBeVisible();
    await expect(trigger).toBeFocused();
    await expect(input).toHaveValue("미전송 모바일 초안\n높이가 바뀌어도 유지");
  });
}
