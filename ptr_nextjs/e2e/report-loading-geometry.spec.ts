import { artifactDirectory } from "./artifacts";
import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { creatorLogin, creatorUrl } from "./qa";

test("성과 지표의 로딩 줄 높이는 완료 화면의 차트 제목 위치를 유지한다", async ({ page }) => {
  await creatorLogin(page);
  mkdirSync(artifactDirectory, { recursive: true });
  const results = [];
  for (const width of [320, 375, 768, 1227, 1536]) {
    await page.setViewportSize({ width, height: 1000 });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/channels/*/dashboard/**", async (route) => {
      const response = await route.fetch();
      const payload = await response.json();
      const summary = {
        views: 9,
        estimatedMinutesWatched: 0.5,
        averageViewDuration: 7,
        subscribersGained: 0,
        subscribersLost: 0,
      };
      payload.reports.summary = {
        ...payload.reports.summary,
        status: "AVAILABLE",
        rows: [summary],
        comparison: {
          row: { ...summary, views: 6, estimatedMinutesWatched: 1, averageViewDuration: 10 },
        },
      };
      await gate;
      await route.fulfill({ response, json: payload });
    });
    await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
    await expect(page.locator(".dashboard-controls .segmented-option.active")).toHaveText("28일");
    await expect(page.locator(".metric-grid:visible .skeleton-number").first()).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const measure = () =>
      page.evaluate(() => {
        const visible = (selector: string) =>
          [...document.querySelectorAll<HTMLElement>(selector)].find(
            (el) => el.getClientRects().length,
          )!;
        const main = visible(".console-main").getBoundingClientRect();
        const rect = (el: HTMLElement) => {
          const box = el.getBoundingClientRect();
          const style = getComputedStyle(el);
          return {
            top: box.top - main.top,
            documentTop: box.top + scrollY,
            height: box.height,
            lineHeight: style.lineHeight,
            fontSize: style.fontSize,
          };
        };
        return {
          chart: rect(visible(".daily-chart-section .section-header h2")),
          videos: rect(visible(".top-videos-section .section-header h2")),
          grid: rect(visible(".metric-grid")),
          readout: rect(visible(".chart-readout")),
          readoutValue: rect(visible(".chart-readout .skeleton-block, .chart-readout strong")),
          metrics: [...visible(".metric-grid").querySelectorAll<HTMLElement>(".metric")].map(
            (el) => ({
              card: rect(el),
              value: rect(el.querySelector<HTMLElement>("strong")!),
              comparison: rect(el.querySelector<HTMLElement>(".metric-comparison")!),
              detail: el.querySelector<HTMLElement>(".metric-detail")
                ? rect(el.querySelector<HTMLElement>(".metric-detail")!)
                : null,
            }),
          ),
          overflow: document.documentElement.scrollWidth > innerWidth + 1,
        };
      });
    const before = await measure();
    if (width === 1536)
      await page.screenshot({ path: `${artifactDirectory}/report-loading-1536.png` });
    release();
    await expect(page.locator(".metric-grid:visible .skeleton-number")).toHaveCount(0);
    await expect(page.locator(".metric-grid:visible .metric strong").first()).toContainText("9");
    const after = await measure();
    if (width === 1536)
      await page.screenshot({ path: `${artifactDirectory}/report-final-1536.png` });
    // Isolate the report geometry from independent sync-status updates above it.
    const result = {
      width,
      before,
      after,
      chartShift: after.chart.top - after.grid.top - (before.chart.top - before.grid.top),
      videosShift: after.videos.top - after.grid.top - (before.videos.top - before.grid.top),
    };
    results.push(result);
    expect.soft(Math.abs(result.chartShift), JSON.stringify(result)).toBeLessThanOrEqual(1);
    expect.soft(Math.abs(result.videosShift), JSON.stringify(result)).toBeLessThanOrEqual(1);
    expect.soft(after.overflow).toBe(false);
    await page.unrouteAll({ behavior: "wait" });
  }
  writeFileSync(`${artifactDirectory}/report-geometry.json`, JSON.stringify(results, null, 2));
});
