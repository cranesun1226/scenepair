import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
function gate() {
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { wait, release };
}
async function geometry(page: Page, selectors: string[]) {
  return page.evaluate(
    (selectors) =>
      selectors.map((selector) => {
        const el = [...document.querySelectorAll(selector)].find(
          (e) => e.getBoundingClientRect().width > 0,
        );
        if (!el) return { selector, missing: true };
        const { x, y, width, height } = el.getBoundingClientRect();
        return { selector, x, y, width, height };
      }),
    selectors,
  );
}
function aligned(
  before: Awaited<ReturnType<typeof geometry>>,
  after: Awaited<ReturnType<typeof geometry>>,
  controlsOnly = false,
) {
  for (let index = 0; index < before.length; index++) {
    expect(after[index].missing, before[index].selector).not.toBe(true);
    for (const key of ["x", "y", "width", "height"] as const) {
      if (
        controlsOnly &&
        key === "height" &&
        /report-section|metric-grid|creator-matching|audience-report-grid|ppl-price-grid/.test(
          before[index].selector,
        )
      )
        continue;
      expect(
        Math.abs((before[index][key] ?? 0) - (after[index][key] ?? 0)),
        `${before[index].selector} ${key}`,
      ).toBeLessThanOrEqual(2);
    }
  }
}
for (const section of ["overview", "audience", "profile", "videos"] as const) {
  test(`채널 ${section}: 초기 코드·데이터 로딩 전후에 메뉴와 구역을 유지한다`, async ({
    page,
  }, info) => {
    await creatorLogin(page);
    await page.goto("about:blank");
    const scripts = gate(),
      channels = gate(),
      data = gate();
    await page.route(/\/_next\/static\/.*\.js(?:\?.*)?$/, async (route) => {
      await scripts.wait;
      await route.continue();
    });
    await page.route("**/api/channels/", async (route) => {
      const response = await route.fetch();
      await channels.wait;
      await route.fulfill({ response }).catch(() => {});
    });
    await page.route(
      /\/api\/(?:channels\/[^/]+\/(?:dashboard|videos)\/|matching\/channels\/[^/]+\/profile\/|matching\/workspace\/)/,
      async (route) => {
        const response = await route.fetch();
        const payload = await response.json();
        if (
          section === "overview" &&
          route.request().url().includes("/dashboard/") &&
          payload.reports?.daily
        ) {
          payload.reports.daily.rows = payload.reports.daily.rows.map(
            (row: Record<string, unknown>) => {
              const next = { ...row };
              delete next.subscribersGained;
              delete next.subscribersLost;
              return next;
            },
          );
        }
        await data.wait;
        await route.fulfill({ response, json: payload }).catch(() => {});
      },
    );
    try {
      await page.goto(`${creatorUrl}/console/channels?channelTab=${section}&period=90`, {
        waitUntil: "commit",
      });
      const root = page.locator(".creator-channel-view:visible");
      await expect(root.locator(".channel-navigation")).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      const common = [
        ".creator-channel-view > .console-page-header",
        ".creator-channel-view .channel-summary",
        ".creator-channel-view .channel-navigation",
        ...(info.project.name === "desktop"
          ? [
              ".console-sidebar .chat-search",
              ".console-sidebar .workspace-section-title",
              ".console-account-trigger",
            ]
          : []),
      ];
      const cold = await geometry(page, common);
      await expect(
        root.locator('.channel-navigation [role="tab"][aria-selected="true"]'),
      ).toHaveText(
        section === "audience" ? "시청자" : section === "profile" ? "협업 설정" : "성과",
      );
      if (section === "overview" || section === "audience")
        await expect(
          root.locator('.dashboard-toolbar [role="radio"]').filter({ hasText: "90일" }),
        ).toHaveAttribute("aria-checked", "true");
      scripts.release();
      channels.release();
      if (section === "profile")
        await expect(root.locator(".creator-matching .check").first()).toBeVisible();
      else if (section !== "videos")
        await expect(root.getByRole("radio", { name: "90일", exact: true })).toBeEnabled();
      await expect(page.locator(".console-sidebar .chat-search input")).toBeEnabled();
      aligned(cold, await geometry(page, common));
      const specific =
        section === "overview"
          ? [
              ".creator-channel-view .dashboard-toolbar",
              ".creator-channel-view .comparison-period",
              ".creator-channel-view .metric-grid",
              ".creator-channel-view .daily-chart-section",
              ".creator-channel-view .top-videos-section",
              ...(info.project.name === "desktop"
                ? [
                    ".creator-channel-view .response-section",
                    ".creator-channel-view .performance-breakdown-grid",
                  ]
                : []),
            ]
          : section === "audience"
            ? [
                ".creator-channel-view .dashboard-toolbar",
                ".creator-channel-view .audience-summary",
                ".creator-channel-view .comparison-period",
                ".creator-channel-view .audience-report-grid",
                ".creator-channel-view .report-disclosure",
              ]
            : section === "profile"
              ? [".creator-channel-view .creator-matching", ".creator-channel-view .ppl-price-grid"]
              : [
                  ".creator-channel-view .public-videos .section-header",
                  ".creator-channel-view .video-list-scope",
                  ".creator-channel-view .video-list-controls",
                  ".creator-channel-view .video-result-count",
                ];
      let sidebarPending: Awaited<ReturnType<typeof geometry>> | undefined;
      if (info.project.name === "mobile-390") {
        await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
        sidebarPending = await geometry(page, [
          ".console-sidebar .chat-search",
          ".console-sidebar .workspace-section-title",
        ]);
        await page.keyboard.press("Escape");
      }
      const pending = await geometry(page, specific);
      await page.screenshot({ path: test.info().outputPath("pending.png") });
      data.release();
      if (section === "profile")
        await expect(
          root.getByRole("textbox", { name: "브랜디드 PPL 확정가", exact: true }),
        ).toHaveValue("600,000");
      else if (section === "videos")
        await expect(root.locator(".video-result-count")).toContainText("3개 표시");
      else if (section === "overview")
        await expect(root.locator(".metric").first()).toContainText("52,000");
      else await expect(root.locator(".audience-summary")).toContainText("대한민국");
      await expect(page.locator(".chat-panel .chat-sidebar-skeleton")).toHaveCount(0);
      aligned(cold, await geometry(page, common));
      aligned(pending, await geometry(page, specific), true);
      if (sidebarPending) {
        await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
        aligned(
          sidebarPending,
          await geometry(page, [
            ".console-sidebar .chat-search",
            ".console-sidebar .workspace-section-title",
          ]),
        );
        await page.keyboard.press("Escape");
      }
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(1);
      if (section === "overview") {
        const chart = root.locator(".daily-chart-section");
        const beforeMetric = (await chart.boundingBox())!;
        await root.getByRole("radio", { name: "순증 구독자", exact: true }).click();
        await expect(chart.locator(".chart-empty-state")).toBeVisible();
        const emptyMetric = (await chart.boundingBox())!;
        expect(Math.abs(beforeMetric.height - emptyMetric.height)).toBeLessThanOrEqual(2);
        await root.getByRole("radio", { name: "조회수", exact: true }).click();
        await expect(chart.getByRole("slider", { name: "일별 조회수 날짜 선택" })).toBeVisible();
      }
      await page.screenshot({ path: test.info().outputPath("loaded.png") });
      if (info.project.name === "mobile-390" && section === "overview") {
        await root.getByRole("button", { name: "시청과 반응", exact: true }).click();
        await expect(root.locator(".response-section .secondary-metrics")).toBeVisible();
        await expect(
          root.getByRole("button", { name: "시청과 반응", exact: true }),
        ).toHaveAttribute("aria-expanded", "true");
        await root.getByRole("button", { name: "콘텐츠 유형·유입 경로", exact: true }).click();
        await expect(
          root.getByRole("heading", { name: "콘텐츠 유형별 성과", exact: true }),
        ).toBeVisible();
      }
    } finally {
      scripts.release();
      channels.release();
      data.release();
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  });
}

test("채널 분석 읽기 실패는 분석 기간을 유지하고 재시도할 수 있다", async ({ page }) => {
  await creatorLogin(page);
  let failed = false;
  await page.route("**/api/channels/*/dashboard/**", async (route) => {
    if (new URL(route.request().url()).searchParams.get("section") === "summary")
      return route.continue();
    if (!failed) {
      failed = true;
      return route.fulfill({ status: 503, json: { error: "TEMPORARILY_UNAVAILABLE" } });
    }
    return route.continue();
  });
  try {
    await page.goto(`${creatorUrl}/console/channels?channelTab=overview&period=90`);
    const retry = page
      .getByRole("alert")
      .getByRole("button", { name: "다시 불러오기", exact: true });
    await expect(retry).toBeVisible();
    await expect(page.getByRole("radio", { name: "90일", exact: true })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await retry.click();
    await expect(page.locator(".creator-channel-view .metric").first()).toContainText("52,000");
    await expect(page.getByRole("radio", { name: "90일", exact: true })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  } finally {
    await page.unrouteAll({ behavior: "wait" });
  }
});
