import { artifactDirectory } from "./artifacts";
import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

const phase = process.env.QA_EVIDENCE_PHASE || "after";
const output = artifactDirectory;

test("footer groups retain tap areas without repeated mobile rows", async ({ page }) => {
  mkdirSync(output, { recursive: true });
  const measurements = [];
  for (const width of [320, 375, 768, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto(
      process.env.QA_SITE_URL ||
        creatorUrl.replace(/\d+$/, String(Number(new URL(creatorUrl).port) - 1)),
    );
    const footer = page.locator(".site-footer");
    await expect(footer.getByRole("link", { name: "개인정보처리방침" })).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await footer.screenshot({ path: `${output}/${phase}-footer-${width}.png` });
    const geometry = await footer.evaluate((element) => ({
      height: element.getBoundingClientRect().height,
      width: element.getBoundingClientRect().width,
      links: [...element.querySelectorAll("a")].map((a) => ({
        href: a.getAttribute("href"),
        height: a.getBoundingClientRect().height,
      })),
      overflow: document.documentElement.scrollWidth > innerWidth + 1,
    }));
    measurements.push({ viewportWidth: width, ...geometry });
    expect(geometry.overflow).toBe(false);
    for (const link of geometry.links) expect(link.height).toBeGreaterThanOrEqual(44);
    expect(geometry.links.map((link) => link.href)).toEqual(
      expect.arrayContaining([
        "/privacy",
        "/terms",
        "/pricing",
        expect.stringMatching(/^tel:/),
        expect.stringMatching(/^mailto:/),
      ]),
    );
    if (phase === "after") {
      await expect(footer.locator(":scope > :last-child")).toContainText("©");
      if (width <= 375) expect(geometry.height).toBeLessThan(370);
    }
  }
  writeFileSync(`${output}/${phase}-footer-geometry.json`, JSON.stringify(measurements, null, 2));
});

for (const role of ["creator", "business"] as const) {
  test(`${role} chat stages use shapes while waiting and counts after response`, async ({
    page,
  }) => {
    mkdirSync(output, { recursive: true });
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    const url = `${role === "creator" ? creatorUrl : businessUrl}/?tab=workspace`;
    const pattern =
      role === "creator" ? "**/api/matching/workspace/**" : "**/api/business/workspace/**";
    for (const width of [375, 1440]) {
      await page.setViewportSize({ width, height: 1000 });
      let release!: () => void;
      let gate = new Promise<void>((resolve) => {
        release = resolve;
      });
      let outcome = "initial";
      let intercepted = 0;
      await page.route(pattern, async (route) => {
        // Hold the real overview read, not an unrelated role or sidebar request.
        if (new URL(route.request().url()).searchParams.get("view") !== "overview") {
          await route.continue();
          return;
        }
        intercepted++;
        const current = outcome;
        if (current === "error") {
          await route.fulfill({ status: 503, json: { error: "SERVICE_UNAVAILABLE" } });
          return;
        }
        const response = await route.fetch();
        const payload = await response.json();
        const counts =
          current === "zero"
            ? { active: 0, before: 0, history: 0 }
            : { active: current === "refresh" ? 9 : 7, before: 0, history: 2 };
        const groups = Object.fromEntries(
          Object.entries(payload.groups).map(([key, value]) => [
            key,
            {
              ...(value as object),
              ...(current === "zero" || key === "before" ? { items: [], next_cursor: null } : {}),
              count: counts[key as keyof typeof counts] || 0,
            },
          ]),
        );
        if (current === "initial" || current === "refresh") await gate;
        await route.fulfill({ response, json: { ...payload, counts, groups } });
      });
      await page.goto(url);
      const chat = page.locator(".chat-overview:visible");
      const headings = chat.locator(
        (await chat.locator(".chat-overview-mobile-stages").isVisible())
          ? ".chat-overview-mobile-stages button"
          : ".chat-overview-column h2",
      );
      const badges = headings.locator(":scope > span");
      await expect.poll(() => intercepted).toBeGreaterThan(0);
      await expect(headings.first().locator(".loading-count")).toBeVisible();
      await page.screenshot({ path: `${output}/${phase}-${role}-chat-count-loading-${width}.png` });
      if (phase === "after") {
        await expect(headings).not.toContainText(["—", "—", "—"]);
        expect(
          await headings
            .first()
            .locator(".skeleton-block")
            .evaluate((el) => getComputedStyle(el).animationName),
        ).toBe("none");
      }
      release();
      await expect(badges).toHaveText(["0", "7", "2"]);
      await expect(chat.locator(".loading-count")).toHaveCount(0);
      await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
      if (phase === "after") {
        outcome = "refresh";
        gate = new Promise<void>((resolve) => {
          release = resolve;
        });
        const beforeRefresh = intercepted;
        await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
        await expect.poll(() => intercepted).toBeGreaterThan(beforeRefresh);
        await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "true");
        await expect(badges).toHaveText(["0", "7", "2"]);
        await expect(chat.locator(".loading-count")).toHaveCount(0);
        release();
        await expect(badges).toHaveText(["0", "9", "2"]);
        await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
        outcome = "error";
        await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
        await expect(chat.getByRole("alert")).toBeVisible();
        await expect(badges).toHaveText(["0", "9", "2"]);
        await expect(chat.locator(".loading-count")).toHaveCount(0);
        await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
        outcome = "loaded";
        await chat.getByRole("button", { name: "다시 불러오기", exact: true }).click();
        await expect(badges).toHaveText(["0", "7", "2"]);
        await expect(chat.getByRole("alert")).toHaveCount(0);
        outcome = "zero";
        await page.reload();
        await expect(
          chat.getByRole("button", {
            name: role === "creator" ? "광고주 탐색하기" : "인플루언서 탐색하기",
            exact: true,
          }),
        ).toBeVisible();
        await expect(chat.locator(".chat-overview-column")).toHaveCount(3);
        await expect(chat.locator(".chat-overview-no-results")).toHaveText(
          Array(3).fill("이 단계의 대화가 없습니다."),
        );
        await expect(chat.locator(".loading-count")).toHaveCount(0);
        await expect(chat.locator(".chat-overview-board")).toBeVisible();
        outcome = "error";
        await page.reload();
        await expect(chat.getByRole("alert")).toBeVisible();
        await expect(
          chat.getByRole("heading", { name: "아직 시작된 대화가 없어요", exact: true }),
        ).toHaveCount(0);
        await expect(chat.locator(".loading-count")).toHaveCount(0);
        await expect(chat.locator(".chat-overview-board")).toHaveCount(0);
        outcome = "loaded";
        await chat.getByRole("button", { name: "다시 불러오기", exact: true }).click();
        await expect(badges).toHaveText(["0", "7", "2"]);
      }
      await page.unrouteAll({ behavior: "wait" });
    }
  });
  test(`${role} count distinguishes waiting, zero, failure and retry`, async ({ page }) => {
    mkdirSync(output, { recursive: true });
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    const url = `${role === "creator" ? creatorUrl : businessUrl}/?tab=${role === "creator" ? "market" : "creators"}`;
    const pattern =
      role === "creator" ? "**/api/matching/advertisers/**" : "**/api/business/creator-channels/**";
    const group = page.getByRole("group", {
      name: role === "creator" ? "광고주 목록" : "협업 가능 인플루언서 목록",
      exact: true,
    });
    for (const width of [375, 1440]) {
      await page.setViewportSize({ width, height: 1000 });
      let release!: () => void;
      const gate = new Promise<void>((resolve) => {
        release = resolve;
      });
      await page.route(pattern, async (route) => {
        const response = await route.fetch();
        const payload = await response.json();
        await gate;
        await route.fulfill({ response, json: payload });
      });
      await page.goto(url);
      await expect(
        group.locator(role === "creator" ? ".advertiser-skeleton" : ".creator-skeleton").first(),
      ).toBeVisible();
      await page.screenshot({ path: `${output}/${phase}-${role}-count-loading-${width}.png` });
      if (phase === "after") {
        await expect(page.locator(".discovery-count:visible")).not.toContainText("—");
        await expect(page.locator(".discovery-count:visible .loading-count")).toBeVisible();
        await expect(
          page.getByRole("navigation", { name: "탐색 페이지" }).locator(".loading-count"),
        ).toBeVisible();
      }
      release();
      await expect(group).toHaveAttribute("aria-busy", "false");
      await expect(page.locator(".discovery-count:visible")).toContainText(/\d/);
      await page.screenshot({ path: `${output}/${phase}-${role}-count-final-${width}.png` });
      await page.unrouteAll({ behavior: "wait" });
    }
    if (phase === "before") return;
    let outcome = "zero";
    await page.route(pattern, async (route) => {
      if (outcome === "error") {
        await route.fulfill({ status: 503, json: { error: "SERVICE_UNAVAILABLE" } });
        return;
      }
      const response = await route.fetch();
      const payload = await response.json();
      await route.fulfill({
        response,
        json: { ...payload, total: 0, [role === "creator" ? "advertisers" : "creators"]: [] },
      });
    });
    await page.goto(url);
    await expect(page.locator(".discovery-count:visible")).toContainText("0");
    await expect(page.locator(".discovery-count:visible .loading-count")).toHaveCount(0);
    outcome = "error";
    await page.reload();
    await expect(
      page.getByRole("alert").filter({ has: page.getByRole("button", { name: "다시 불러오기" }) }),
    ).toBeVisible();
    await expect(group).toHaveAttribute("aria-busy", "false");
    await expect(page.locator(".discovery-count:visible")).toContainText("집계 불가");
    await expect(page.locator(".discovery-count:visible .loading-count")).toHaveCount(0);
    outcome = "zero";
    await page.getByRole("button", { name: "다시 불러오기", exact: true }).click();
    await expect(page.locator(".discovery-count:visible")).toContainText("0");
    await page.unrouteAll({ behavior: "wait" });
  });
}
