import { artifactDirectory } from "./artifacts";
import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

const phase = process.env.QA_EVIDENCE_PHASE || "after";
const output = artifactDirectory;

for (const role of ["creator", "business"] as const) {
  test(`${role} chat tasks show counts only after response and preserve them during refresh`, async ({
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
        await route.fulfill({
          response,
          json: {
            ...payload,
            counts,
            groups,
            attention_counts: {
              mine: counts.before,
              unread: counts.active,
              waiting: counts.history,
            },
          },
        });
      });
      await page.goto(url);
      const chat = page.locator(".chat-overview:visible");
      const headings = chat.getByRole("tab");
      const badges = headings.locator(":scope > span");
      await expect.poll(() => intercepted).toBeGreaterThan(0);
      await expect(badges).toHaveCount(0);
      await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "true");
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
        await expect(badges).toHaveText(["0", "0", "0"]);
        await expect(chat.getByText("지금 처리할 일이 없어요")).toBeVisible();
        await expect(chat.locator(".chat-overview-board")).toBeVisible();
        outcome = "error";
        await page.reload();
        await expect(chat.getByRole("alert")).toBeVisible();
        await expect(
          chat.getByRole("heading", { name: "아직 시작된 대화가 없어요", exact: true }),
        ).toHaveCount(0);
        await expect(chat.locator(".loading-count")).toHaveCount(0);
        await expect(chat.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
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
