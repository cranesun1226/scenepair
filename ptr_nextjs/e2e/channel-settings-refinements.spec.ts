import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "wait" });
});

test("성과는 실제 집계와 비교 날짜를 보여주고 부분 집계를 구분한다", async ({ page }) => {
  await creatorLogin(page);
  await page.route("**/api/channels/*/dashboard/?period=28&section=overview", async (route) => {
    const data = await (await route.fetch()).json();
    data.reports.summary = {
      ...data.reports.summary,
      status: "AVAILABLE",
      requested_start: "2026-09-01",
      requested_end: "2026-09-28",
      actual_start: "2026-09-01",
      actual_end: "2026-09-25",
      comparison: { start: "2026-08-04", end: "2026-08-28", row: { views: 100 } },
      rows: [{ views: 50 }],
    };
    await route.fulfill({ json: data });
  });
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  const period = page.getByRole("note", { name: "성과 집계와 비교 기간" });
  await expect(period).toContainText("집계 2026-09-01 ~ 2026-09-25");
  await expect(period).toContainText("비교 2026-08-04 ~ 2026-08-28");
  await expect(period).toContainText("선택 기간 2026-09-01 ~ 2026-09-28");
  await expect(period).toContainText("데이터가 제공된 날짜만 집계");
  await expect(page.getByText("전기 대비 −50회 (50%)", { exact: true })).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))
    .toBe(true);
});

test("연결이 끊긴 협업 설정은 재연결 경로를 제공하고 저장할 수 없는 입력을 막는다", async ({
  page,
}) => {
  await creatorLogin(page);
  await page.route("**/api/channels/", async (route) => {
    const data = await (await route.fetch()).json();
    data.channels = data.channels.map((channel: Record<string, unknown>) => ({
      ...channel,
      status: "REAUTH_REQUIRED",
    }));
    await route.fulfill({ json: data });
  });
  await page.route("**/api/matching/channels/*/profile/", async (route) => {
    const data = await (await route.fetch()).json();
    data.profile.analytics_enabled = true;
    data.profile.analytics_consented = false;
    await route.fulfill({ json: data });
  });
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=profile`);
  await expect(
    page.getByText(/YouTube 연결 확인이 필요해 협업 조건을 변경할 수 없습니다/),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "채널 다시 연결", exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "브랜디드 PPL", exact: true })).toBeDisabled();
  await expect(
    page.getByRole("checkbox", { name: /협업 참여 중 인증된 광고주에게/ }),
  ).toBeDisabled();
  await expect(page.getByRole("button", { name: "변경사항 저장", exact: true })).toBeDisabled();
  await expect(page.getByText("저장되지 않은 변경사항", { exact: true })).toHaveCount(0);
});

test("비밀번호 변경은 조건을 먼저 안내하고 보기 전환과 짧은 값의 제출 차단을 제공한다", async ({
  page,
}) => {
  await businessLogin(page);
  let submissions = 0;
  await page.route("**/api/business/auth/password-change/", async (route) => {
    submissions += 1;
    await route.fulfill({ json: { ok: true } });
  });
  await page.goto(`${businessUrl}/?tab=settings`);
  const current = page.getByLabel("현재 비밀번호", { exact: true });
  const password = page.getByLabel("새 비밀번호", { exact: true });
  const submit = page.getByRole("button", { name: "비밀번호 변경", exact: true });
  await expect(page.getByText(/8자 이상으로, 흔한 조합이나 숫자로만 된/)).toBeVisible();
  await current.fill("synthetic-current-password");
  await password.fill("short");
  await page.getByRole("button", { name: "새 비밀번호 보기", exact: true }).click();
  await expect(password).toHaveAttribute("type", "text");
  await expect(current).toHaveAttribute("type", "password");
  await submit.click();
  await expect(password).toBeFocused();
  expect(submissions).toBe(0);
  await password.fill("synthetic-new-password");
  await page.getByRole("button", { name: "새 비밀번호 숨기기", exact: true }).click();
  await expect(password).toHaveAttribute("type", "password");
  await submit.click();
  await expect(page.getByText("비밀번호를 변경했습니다.", { exact: true })).toBeVisible();
  expect(submissions).toBe(1);
  await expect(current).toHaveValue("");
  await expect(password).toHaveValue("");
  // 요청은 합성 응답으로 처리하며 실제 QA 계정의 비밀번호도 변경하지 않는다.
});
