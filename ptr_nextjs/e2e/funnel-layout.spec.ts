import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

// 가입 후 콘솔 전 화면은 홈과 같은 어두운 소개 면과 밝은 입력 면을 쓴다.
const widths = [320, 390, 768, 1024, 1440];

test.beforeEach(async ({ page }) => {
  await page.route("**/sentry-tunnel?*", (route) => route.fulfill({ json: {} }));
});

async function checkLayout(page: Page, name: string, heading: string) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.getByRole("heading", { level: 1, name: heading, exact: true })).toBeVisible();
    await expect(page.getByRole("list", { name: "이용 시작 순서" })).toBeVisible();
    // 콘솔 진입 셸의 로고 머리말 대신 소개 면의 로고를 쓴다.
    await expect(page.locator(".console-entry-brand")).toBeHidden();
    await page.evaluate(() => document.fonts.ready);
    const geometry = await page.evaluate(() => {
      const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
      const intro = box(".enrollment-intro");
      const panel = box(".enrollment-panel");
      return {
        overflow: document.documentElement.scrollWidth - innerWidth,
        overlap:
          Math.min(intro.right, panel.right) > Math.max(intro.left, panel.left) + 1 &&
          Math.min(intro.bottom, panel.bottom) > Math.max(intro.top, panel.top) + 1,
        sideBySide: intro.right <= panel.left + 1,
        // 넘칠 때 원인 요소를 실패 메시지에 남긴다.
        wide: [...document.querySelectorAll<HTMLElement>(".enrollment *")]
          .filter((element) => element.getBoundingClientRect().right > innerWidth + 1)
          .slice(0, 3)
          .map(
            (element) =>
              `${element.tagName}.${element.className} ${Math.round(element.getBoundingClientRect().width)}px ${getComputedStyle(element).width}`,
          )
          .join(", "),
      };
    });
    await page.screenshot({
      path: `/tmp/porturun-funnel-${name}-${test.info().project.name}-${width}.png`,
      fullPage: true,
    });
    expect(geometry.overflow, `${name} overflow at ${width}: ${geometry.wide}`).toBeLessThanOrEqual(
      1,
    );
    expect(geometry.overlap, `${name} overlap at ${width}`).toBe(false);
    expect(geometry.sideBySide, `${name} columns at ${width}`).toBe(width >= 900);
  }
}

test("creator channel gate shows trust points and the YouTube action", async ({ page }) => {
  await creatorLogin(page, "qa-local-creator-empty");
  await expect(page.locator(".enrollment-steps li[aria-current=step]")).toContainText("채널 연결");
  await expect(page.locator(".enrollment-trust li")).toHaveCount(2);
  await expect(page.getByRole("button", { name: "YouTube 채널 연결" })).toBeVisible();
  await checkLayout(page, "channel", "내 YouTube 채널을 연결하세요");
});

test("creator picks channels from selectable cards", async ({ page }) => {
  await creatorLogin(page, "qa-local-creator-empty");
  await page.route("**/api/channels/connection/", (route) =>
    route.fulfill({
      json: {
        channels: [
          { youtube_id: "UCsynthetic1", title: "뷰티 루틴 채널", thumbnail: "" },
          { youtube_id: "UCsynthetic2", title: "일상 브이로그", thumbnail: "" },
        ],
      },
    }),
  );
  await page.goto(`${creatorUrl}/connect`);
  const first = page.getByRole("checkbox", { name: /뷰티 루틴 채널/ });
  await expect(first).toBeChecked();
  await page.locator(".channel-choice").filter({ hasText: "뷰티 루틴 채널" }).click();
  await expect(first).not.toBeChecked();
  await expect(page.getByRole("button", { name: "선택한 채널 연결하기" })).toBeEnabled();
  await checkLayout(page, "select", "연결할 채널을 골라 주세요");
});

test("creator price cards focus the amount and update the preview", async ({ page }) => {
  await creatorLogin(page, "qa-local-creator-onboarding-layout");
  await page.setViewportSize({ width: 1440, height: 900 });
  const plan = page.getByRole("checkbox", { name: "기획 PPL", exact: true });
  await expect(plan).toBeVisible();
  if (await plan.isChecked()) await plan.uncheck();
  await plan.check();
  const amount = page.locator(".ppl-price-row[data-enabled] .ppl-price-input input").first();
  await expect(amount).toBeFocused();
  await page.keyboard.type("800000");
  await expect(amount).toHaveValue("800,000");
  await expect(page.locator(".enrollment-preview-card")).toContainText("800,000원");
  await checkLayout(page, "price", "PPL 형식별 단가를 정해 주세요");
});

test("advertiser waitlist, edit form and approval share the layout", async ({ page }) => {
  test.skip(
    Boolean(process.env.QA_HOME_AUTH_URL),
    "광고주 QA 로그인 도우미는 이전 진입 화면에서만 동작한다",
  );
  await businessLogin(page, "qa-local-business-pending");
  await expect(page.getByRole("list", { name: "광고주 확인 진행" })).toBeVisible();
  await checkLayout(page, "waitlist", "운영진 연락을 기다려 주세요");
  await page.getByRole("button", { name: "신청 정보·전화번호 수정" }).click();
  await checkLayout(page, "business-form", "신청 정보 수정");
  await page.getByRole("button", { name: "수정 취소" }).click();
  await page.route("**/api/business/auth/me/", async (route) => {
    const response = await route.fetch();
    const session = await response.json();
    await route.fulfill({
      response,
      json: {
        ...session,
        business: { ...session.business, verified: true, needs_onboarding: true },
      },
    });
  });
  await page.getByRole("button", { name: "진행 상태 확인" }).click();
  await expect(page.locator(".enrollment-steps li.complete")).toHaveCount(3);
  await checkLayout(page, "welcome", "이제 협업을 시작해 볼까요?");
  await expect(page.getByRole("button", { name: "인플루언서 탐색하기" })).toBeVisible();
  expect(page.url().startsWith(businessUrl)).toBe(true);
});
