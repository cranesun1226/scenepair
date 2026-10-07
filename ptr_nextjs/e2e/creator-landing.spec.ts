import { expect, test, type Page } from "@playwright/test";

const home = process.env.QA_HOME_AUTH_URL;
const advertiserHome = process.env.QA_ADVERTISER_HOME_AUTH_URL;
test.skip(!home, "Requires isolated influencer main runtime");

const ready = { csrf_token: "synthetic-csrf", kakao_configured: true };
async function stubEntry(page: Page, body: object = ready) {
  await page.route("**/api/entry/me/", (route) => route.fulfill({ json: body }));
}
const kakaoStart = (page: Page) =>
  page.locator("#start").getByRole("button", { name: "카카오 로그인" });
// Safari on macOS uses Option-Tab to include buttons in keyboard navigation.
const tabKey = (browserName: string) =>
  browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";

for (const stage of ["entry", "signup", "error"] as const) {
  test(`creator landing fits devices and enlarged text during ${stage}`, async ({ page }) => {
    await page.route("**/api/entry/me/", async (route) => {
      if (stage === "error") return route.fulfill({ status: 503, json: {} });
      await route.fulfill({
        json: {
          ...ready,
          pending: stage === "signup" ? { step: "signup", role: "creator" } : null,
        },
      });
    });
    await page.goto(home!);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("포투런에 맡기세요");
    if (stage === "entry") await expect(kakaoStart(page)).toBeEnabled();
    if (stage === "signup")
      await expect(page.getByRole("heading", { name: "가입을 마무리해 주세요" })).toBeVisible();
    if (stage === "error")
      await expect(page.getByRole("button", { name: "다시 불러오기" })).toBeVisible();
    for (const width of [320, 360, 390, 428, 639, 640, 768, 959, 960, 1024, 1280, 1440, 1920]) {
      await page.setViewportSize({ width, height: 900 });
      const geometry = await page.evaluate(() => {
        const root = document.documentElement;
        const hero = document.querySelector(".landing-hero")!;
        const [copy, story] = [...hero.children].map((element) => element.getBoundingClientRect());
        return {
          overflow: root.scrollWidth - root.clientWidth,
          overlap:
            Math.min(copy.right, story.right) > Math.max(copy.left, story.left) + 1 &&
            Math.min(copy.bottom, story.bottom) > Math.max(copy.top, story.top) + 1,
        };
      });
      expect(geometry.overflow, `${stage} horizontal overflow at ${width}`).toBeLessThanOrEqual(1);
      expect(geometry.overlap, `${stage} overlapping hero at ${width}`).toBe(false);
    }
    await page.setViewportSize({ width: 320, height: 700 });
    await page.evaluate(() => {
      const elements = [
        ...document.querySelectorAll<HTMLElement>(
          ".landing-header a, .landing p, .landing h1, .landing h2, .landing h3, .landing a, .landing li, .landing label, .landing button",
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

test("every start action begins Kakao login and signup directly", async ({ page }) => {
  let starts = 0;
  await stubEntry(page);
  await page.route("**/api/entry/kakao/start/", (route) => {
    starts++;
    return route.fulfill({ contentType: "text/html", body: "<p>synthetic</p>" });
  });
  for (const name of [
    "로그인",
    "무료로 시작",
    "이 단가로 시작하기",
    "이제 브랜드에 제안하고, 받은 제안에 답하면 돼요",
    "무료로 시작하기",
  ]) {
    const before = starts;
    await page.goto(home!);
    await expect(kakaoStart(page)).toBeEnabled();
    await page.getByRole("link", { name, exact: true }).click();
    await expect.poll(() => starts, `${name} starts Kakao login`).toBe(before + 1);
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(home!);
  await page.screenshot({
    path: `/tmp/porturun-landing-${test.info().project.name}-desktop.png`,
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: `/tmp/porturun-landing-${test.info().project.name}-mobile.png`,
    fullPage: true,
  });
});

test("returning with the back button re-enables Kakao login", async ({ page }) => {
  await stubEntry(page);
  await page.goto(home!);
  await expect(kakaoStart(page)).toBeEnabled();
  // 카카오로 이동하기 직전 상태: 앱의 제출 처리는 실행하되 실제 이동만 막는다.
  await page.evaluate(() => window.addEventListener("submit", (event) => event.preventDefault()));
  await kakaoStart(page).click();
  await expect(kakaoStart(page)).toBeDisabled();
  // 뒤로 가기 캐시에서 복원된 페이지와 같은 pageshow(persisted) 이벤트.
  await page.evaluate(() =>
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })),
  );
  await expect(kakaoStart(page)).toBeEnabled();
  let starts = 0;
  await page.route("**/api/entry/kakao/start/", (route) => {
    starts++;
    return route.fulfill({ contentType: "text/html", body: "<p>synthetic</p>" });
  });
  await page.goto(home!);
  await page.getByRole("link", { name: "무료로 시작하기", exact: true }).click();
  await expect.poll(() => starts).toBe(1);
  await page.goBack();
  await expect(kakaoStart(page)).toBeEnabled();
  await page.getByRole("link", { name: "무료로 시작", exact: true }).click();
  await expect.poll(() => starts).toBe(2);
});

test("start actions fall back to the sign-in panel while Kakao is unavailable", async ({
  page,
}) => {
  let starts = 0;
  await stubEntry(page, { csrf_token: "synthetic-csrf", kakao_configured: false });
  await page.route("**/api/entry/kakao/start/", (route) => {
    starts++;
    return route.fulfill({ contentType: "text/html", body: "<p>synthetic</p>" });
  });
  await page.goto(home!);
  await expect(page.getByText("카카오 로그인을 준비 중입니다.")).toBeVisible();
  await page.getByRole("link", { name: "무료로 시작하기", exact: true }).click();
  await expect(page.locator("#start")).toBeFocused();
  expect(starts).toBe(0);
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
    await route.fulfill({ json: ready });
  });
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto(home!);
  await page.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(page.getByText("로그인 상태를 확인하고 있습니다…")).toBeVisible();
  await expect(kakaoStart(page)).toBeDisabled();
  await expect.poll(() => Boolean(finishLoading)).toBe(true);
  finishLoading!();
  await expect(kakaoStart(page)).toBeEnabled();
  await expect(page.locator(".home-auth").getByRole("alert")).toHaveCount(0);
});

test("initial keyboard order starts at skip link and preserves top navigation", async ({
  page,
  browserName,
}) => {
  await stubEntry(page);
  await page.goto(home!);
  await expect(kakaoStart(page)).toBeEnabled();
  expect(await page.evaluate(() => document.activeElement?.id)).not.toBe("home-auth-title");
  for (const [role, name] of [
    ["link", "본문으로 건너뛰기"],
    ["link", "포투런 홈"],
    ["link", "로그인"],
    ["link", "무료로 시작"],
    ["button", "카카오 로그인"],
  ] as const) {
    await page.keyboard.press(tabKey(browserName));
    await expect(page.getByRole(role, { name, exact: true }).first()).toBeFocused();
  }
  await page.setViewportSize({ width: 390, height: 844 });
  for (const link of await page.locator(".landing-header-nav a").all())
    expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await expect(page.locator("#how-it-works ol > li")).toHaveCount(3);
  await expect(page.locator(".landing-story")).toBeVisible();
  expect(
    await kakaoStart(page).evaluate((button) => button.getBoundingClientRect().width),
  ).toBeLessThanOrEqual(400);
  await expect(page.locator(".home-auth").getByRole("link", { name: "이용약관" })).toHaveCount(0);
});

test("hero story repeats on a timer, pauses from the keyboard and stays still for reduced motion", async ({
  page,
  browserName,
}) => {
  await stubEntry(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(home!);
  const running = () =>
    page.evaluate(
      () =>
        document.getAnimations().filter((animation) => animation.playState === "running").length,
    );
  // 한 번 재생은 5초 안에 끝나고, 잠시 완성된 장면을 보인 뒤 처음부터 다시 재생한다.
  await page.waitForFunction(
    () => document.getAnimations().every((animation) => animation.playState !== "running"),
    null,
    { timeout: 5_000 },
  );
  await expect.poll(running, { timeout: 8_000 }).toBeGreaterThan(0);
  await kakaoStart(page).focus();
  await page.keyboard.press(tabKey(browserName));
  await expect(page.getByRole("button", { name: "예시 움직임 멈추기" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(".landing-story")).toHaveAttribute("data-paused", "");
  await expect(page.getByRole("button", { name: "예시 움직임 다시 켜기" })).toBeFocused();
  await expect.poll(running).toBe(0);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  await expect(kakaoStart(page)).toBeEnabled();
  expect(await running()).toBe(0);
  await expect(page.locator(".landing-story-pause")).toBeHidden();
  await expect(page.locator("[data-reveal='pending']")).toHaveCount(0);
});

for (const width of [390, 1440]) {
  test(`price demo updates the preview from type and amount controls at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 844 });
    await stubEntry(page);
    await page.goto(home!);
    await page.locator("label").filter({ hasText: "쇼츠 PPL" }).click();
    await expect(page.getByRole("radio", { name: /쇼츠 PPL/ })).toBeChecked();
    const slider = page.getByRole("slider", { name: "희망 단가" });
    await slider.focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(slider).toHaveAttribute("aria-valuetext", "70만원");
    await expect(page.locator(".landing-demo-kind")).toContainText("쇼츠 PPL");
    await expect(page.locator(".landing-demo-amount")).toContainText("700,000");
    await expect(page.getByText("제안 카드 미리보기", { exact: true })).toHaveCount(0);
    await page.keyboard.press("End");
    await expect(slider).toHaveAttribute("aria-valuetext", "1억원");
    await expect(page.locator(".landing-demo-amount")).toContainText("100,000,000");
    await page.keyboard.press("Home");
    await expect(slider).toHaveAttribute("aria-valuetext", "10만원");
    await page.keyboard.press("ArrowRight");
    await expect(slider).toHaveAttribute("aria-valuetext", "20만원");
  });
}

test("budget demo marks example channels within the budget", async ({ page }) => {
  test.skip(!advertiserHome, "Requires isolated advertiser home runtime");
  await stubEntry(page);
  await page.goto(advertiserHome!);
  const count = page.locator(".landing-demo-count");
  await expect(count).toContainText("2곳");
  const slider = page.getByRole("slider", { name: "PPL 예산" });
  await slider.focus();
  await page.keyboard.press("Home");
  await expect(count).toContainText("0곳");
  await page.keyboard.press("End");
  await expect(count).toContainText("4곳");
  await page.getByRole("link", { name: "이 예산으로 시작하기" }).click();
  await expect(page.getByLabel("이메일 주소", { exact: true })).toBeFocused();
});

test("mobile start bar follows only while the start panel is out of view", async ({ page }) => {
  let starts = 0;
  await page.setViewportSize({ width: 390, height: 844 });
  await stubEntry(page);
  await page.route("**/api/entry/kakao/start/", (route) => {
    starts++;
    return route.fulfill({ contentType: "text/html", body: "<p>synthetic</p>" });
  });
  await page.goto(home!);
  await expect(kakaoStart(page)).toBeEnabled();
  const bar = page.locator("[data-landing-sticky]");
  await expect(bar).toHaveAttribute("data-visible", "false");
  await page.locator(".landing-demo").scrollIntoViewIfNeeded();
  await expect(bar).toHaveAttribute("data-visible", "true");
  await page.locator("footer").scrollIntoViewIfNeeded();
  await expect(bar).toHaveAttribute("data-visible", "false");
  await page.locator(".landing-demo").scrollIntoViewIfNeeded();
  await expect(bar).toHaveAttribute("data-visible", "true");
  await bar.getByRole("button", { name: "카카오 로그인" }).click();
  await expect.poll(() => starts).toBe(1);
});

test("mobile start bar stays hidden while signup is pending", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await stubEntry(page, { ...ready, pending: { step: "signup", role: "creator" } });
  await page.goto(home!);
  await expect(page.getByRole("heading", { name: "가입을 마무리해 주세요" })).toBeVisible();
  await page.locator(".landing-demo").scrollIntoViewIfNeeded();
  await page.waitForTimeout(500);
  await expect(page.locator("[data-landing-sticky]")).toHaveAttribute("data-visible", "false");
});

for (const role of ["creator", "business"] as const) {
  test(`${role} home has aligned content and footer, readable steps and login errors`, async ({
    page,
  }) => {
    const target = role === "creator" ? home! : advertiserHome!;
    test.skip(!target, "Requires isolated role home runtime");
    await stubEntry(page);
    await page.goto(`${target}?notice=ENTRY_ROLE_MISMATCH`);
    await expect(page.locator(".home-auth").getByRole("alert")).toContainText(
      role === "creator" ? "광고주" : "인플루언서",
    );
    await expect(
      page.locator(".home-auth").getByRole("link", { name: /서비스로 이동/ }),
    ).toBeVisible();
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const dimensions = await page.evaluate(() => ({
        content: document.querySelector(".landing-hero")!.getBoundingClientRect().left,
        footer: document.querySelector("footer")!.getBoundingClientRect().left,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      }));
      expect(dimensions.content).toBe(dimensions.footer);
      expect(dimensions.overflow).toBeLessThanOrEqual(1);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({
      path: `/tmp/porturun-home-fix-${role}-${test.info().project.name}.png`,
      fullPage: true,
    });
  });
}
