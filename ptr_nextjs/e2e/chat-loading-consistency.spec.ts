import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";

function gate() {
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { wait, release };
}

const selectors = [
  ".console-page-header",
  ".chat-home-search",
  ".chat-home-tabs",
  ".chat-home-tabs button:first-child",
  ".chat-home-tabs button:nth-child(2)",
  ".chat-home-tabs button:nth-child(3)",
  ".chat-home-count",
  ".chat-home-all-actions",
  ".chat-overview-board",
];
async function geometry(page: Page) {
  return page.locator(".chat-task-home:visible").evaluate(
    (root, selectors) =>
      selectors.map((selector) => {
        const el = root.querySelector(selector)!;
        const { x, y, width, height } = el.getBoundingClientRect();
        return { selector, x, y, width, height };
      }),
    selectors,
  );
}
function stable(
  before: Awaited<ReturnType<typeof geometry>>,
  after: Awaited<ReturnType<typeof geometry>>,
) {
  for (let index = 0; index < before.length; index++) {
    for (const key of ["x", "y", "width", "height"] as const) {
      // Result length can change. The position of the results and all controls stays fixed.
      if (before[index].selector === ".chat-overview-board" && key === "height") continue;
      expect(
        Math.abs(before[index][key] - after[index][key]),
        `${before[index].selector} ${key}`,
      ).toBeLessThanOrEqual(2);
    }
  }
}

for (const sample of ["full", "empty"] as const) {
  test(`채팅 ${sample}: 코드·데이터 로딩과 갱신 전후에 문구와 상단 배치를 유지한다`, async ({
    page,
  }) => {
    await creatorLogin(page);
    const payload = await (
      await page.request.get(
        `${creatorUrl}/api/matching/workspace/?view=overview&queue=1&attention=mine&attention_counts=1`,
      )
    ).json();
    payload.groups.queue.items = sample === "empty" ? [] : payload.groups.queue.items.slice(0, 3);
    payload.groups.queue.count = payload.groups.queue.items.length;
    payload.attention_counts = { mine: sample === "empty" ? 0 : 5, unread: 13, waiting: 6 };
    payload.archive_supported = true;
    await page.clock.install();
    await page.goto("about:blank");
    const scripts = gate();
    let data = gate();
    await page.route(/\/_next\/static\/.*\.js(?:\?.*)?$/, async (route) => {
      await scripts.wait;
      await route.continue();
    });
    await page.route("**/api/matching/workspace/?**", async (route) => {
      if (new URL(route.request().url()).searchParams.get("view") !== "overview")
        return route.continue();
      await data.wait;
      await route.fulfill({ json: payload });
    });
    try {
      await page.goto(`${creatorUrl}/console/chat`, { waitUntil: "commit" });
      const home = page.locator(".chat-task-home:visible");
      await expect(home.locator(".chat-home-tabs")).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      for (const label of ["내 할 일", "새 소식", "응답 대기"])
        await expect(home.getByRole("tab", { name: label, exact: true })).toBeVisible();
      await expect(home.getByRole("tab", { name: "내 할 일", exact: true })).toHaveAttribute(
        "aria-selected",
        "true",
      );
      await expect(home.getByRole("button", { name: "보관함", exact: true })).toBeVisible();
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(3);
      const cold = await geometry(page);
      const pendingCard = (await home.locator(".chat-task-placeholder").first().boundingBox())!;
      scripts.release();
      await expect(home.getByRole("searchbox", { name: "상대·협업 찾기" })).toBeEnabled();
      await expect(home.locator(".chat-home-tabs .loading-count")).toHaveCount(3);
      stable(cold, await geometry(page));
      await page.screenshot({ path: test.info().outputPath("pending.png") });
      data.release();
      await expect(home.locator(".chat-task-placeholder")).toHaveCount(0);
      await expect(home.getByRole("tab", { name: /^새 소식 13/ })).toBeVisible();
      await expect(home.getByRole("button", { name: "보관함", exact: true })).toBeEnabled();
      stable(cold, await geometry(page));
      if (sample === "empty") await expect(home.getByText("지금 처리할 일이 없어요")).toBeVisible();
      else {
        await expect(home.locator(".chat-overview-card")).toHaveCount(3);
        const loadedCard = (await home.locator(".chat-overview-card").first().boundingBox())!;
        for (const key of ["x", "y", "width", "height"] as const)
          expect(
            Math.abs(pendingCard[key] - loadedCard[key]),
            `first card ${key}`,
          ).toBeLessThanOrEqual(2);
        const loaded = await geometry(page);
        data = gate();
        await page.clock.fastForward(31000);
        await expect(home.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "true");
        await expect(home.locator(".chat-overview-card")).toHaveCount(3);
        await expect(home.getByRole("tab", { name: /^내 할 일 5/ })).toBeVisible();
        await expect(home.locator(".chat-task-placeholder")).toHaveCount(0);
        stable(loaded, await geometry(page));
        payload.attention_counts.mine = 125;
        data.release();
        await expect(home.getByRole("tab", { name: /^내 할 일 125/ })).toBeVisible();
        stable(loaded, await geometry(page));
      }
      await page.screenshot({ path: test.info().outputPath("loaded.png") });
    } finally {
      scripts.release();
      data.release();
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  });
}
