import { expect, test } from "@playwright/test";

const home = process.env.QA_HOME_AUTH_URL;
test.skip(!home, "Requires isolated influencer main runtime");

for (const stage of ["entry", "signup", "error"] as const) {
  test(`creator landing fits devices and enlarged text during ${stage}`, async ({ page }) => {
    await page.route("**/api/entry/me/", async (route) => {
      if (stage === "error") return route.fulfill({ status: 503, json: {} });
      await route.fulfill({
        json: {
          csrf_token: "synthetic-csrf",
          kakao_configured: true,
          pending: stage === "signup" ? { step: "signup", role: "creator" } : null,
        },
      });
    });
    await page.goto(home!);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("PPL 수익 기회");
    if (stage === "entry")
      await expect(page.getByRole("button", { name: "카카오로 계속하기" })).toBeEnabled();
    if (stage === "signup")
      await expect(page.getByRole("heading", { name: "가입을 마무리해 주세요" })).toBeVisible();
    if (stage === "error")
      await expect(page.getByRole("button", { name: "다시 불러오기" })).toBeVisible();
    for (const width of [320, 360, 390, 428, 639, 640, 768, 959, 960, 1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      const geometry = await page.evaluate(() => {
        const root = document.documentElement;
        const hero = document.querySelector(".creator-landing-hero")!;
        const [copy, art] = [...hero.children].map((element) => element.getBoundingClientRect());
        return {
          overflow: root.scrollWidth - root.clientWidth,
          overlap:
            Math.min(copy.right, art.right) > Math.max(copy.left, art.left) + 1 &&
            Math.min(copy.bottom, art.bottom) > Math.max(copy.top, art.top) + 1,
        };
      });
      expect(geometry.overflow, `${stage} horizontal overflow at ${width}`).toBeLessThanOrEqual(1);
      expect(geometry.overlap, `${stage} overlapping hero at ${width}`).toBe(false);
    }
    await page.setViewportSize({ width: 320, height: 700 });
    await page.evaluate(() => {
      const elements = [
        ...document.querySelectorAll<HTMLElement>(
          ".creator-landing p, .creator-landing h1, .creator-landing h2, .creator-landing h3, .creator-landing a, .creator-landing dt, .creator-landing dd, .creator-landing label, .creator-landing button",
        ),
      ];
      const sizes = elements.map((element) =>
        Number.parseFloat(getComputedStyle(element).fontSize),
      );
      elements.forEach((element, index) =>
        element.style.setProperty("font-size", `${sizes[index] * 2}px`, "important"),
      );
    });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      ),
    ).toBeLessThanOrEqual(1);
    await page.screenshot({
      path: `/tmp/porturun-landing-${test.info().project.name}-${stage}-320.png`,
      fullPage: true,
    });
  });
}

test("home navigation and keyboard focus reach real authentication", async ({
  page,
  browserName,
}) => {
  await page.route("**/api/entry/me/", (route) =>
    route.fulfill({ json: { csrf_token: "synthetic-csrf", kakao_configured: true } }),
  );
  await page.goto(home!);
  await page.getByRole("link", { name: "로그인 · 시작하기" }).click();
  await expect(page).toHaveURL(/#start$/);
  // Safari on macOS uses Option-Tab to include buttons in keyboard navigation.
  await page.keyboard.press(
    browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab",
  );
  await expect(page.getByRole("button", { name: "카카오로 계속하기" })).toBeFocused();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: `/tmp/porturun-landing-${test.info().project.name}-desktop.png`,
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: `/tmp/porturun-landing-${test.info().project.name}-mobile.png`,
    fullPage: true,
  });
});

test("failed authentication can retry without enabling login before loading finishes", async ({
  page,
}) => {
  let requests = 0;
  let finishLoading: (() => void) | undefined;
  await page.route("**/api/entry/me/", async (route) => {
    if (++requests === 1) return route.fulfill({ status: 503, json: {} });
    await new Promise<void>((resolve) => {
      finishLoading = resolve;
    });
    await route.fulfill({ json: { csrf_token: "synthetic-csrf", kakao_configured: true } });
  });
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto(home!);
  await page.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(page.getByText("로그인 상태를 확인하고 있습니다…")).toBeVisible();
  await expect(page.getByRole("button", { name: "카카오로 계속하기" })).toBeDisabled();
  await expect.poll(() => Boolean(finishLoading)).toBe(true);
  finishLoading!();
  await expect(page.getByRole("button", { name: "카카오로 계속하기" })).toBeEnabled();
  await expect(page.locator(".home-auth").getByRole("alert")).toHaveCount(0);
});
