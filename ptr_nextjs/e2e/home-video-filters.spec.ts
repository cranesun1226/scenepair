import { expect, test } from "@playwright/test";
import { creatorLogin } from "./qa";

test("영상 정렬·게시 기간은 실제 조회 결과와 뒤로 가기·새로고침에 유지된다", async ({ page }) => {
  await creatorLogin(page);
  const home = page.getByRole("region", { name: "홈", exact: true });
  await expect(home.locator(".home-card:not(.home-card--placeholder)").first()).toBeVisible();
  await home.getByRole("button", { name: "조회수순", exact: true }).click();
  await expect(home.getByRole("button", { name: "조회수순", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const response = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      url.pathname === "/api/matching/videos/" &&
      url.searchParams.get("days") === "30" &&
      !url.searchParams.has("counts_only")
    );
  });
  await home.getByRole("combobox", { name: "게시 기간", exact: true }).selectOption("30");
  const result = await (await response).json();
  expect(result.ordering).toBe("views");
  expect(result.days).toBe("30");
  expect(result.videos.length).toBeGreaterThan(0);
  await expect(home.locator(".home-card:not(.home-card--placeholder)").first()).toHaveAttribute(
    "data-video-id",
    result.videos[0].video_id,
  );
  await expect(home.locator(".home-feed-status")).toContainText(
    `${result.total.toLocaleString("ko-KR")}편`,
  );
  await home.getByRole("combobox", { name: "게시 기간", exact: true }).selectOption("7");
  await expect(page).toHaveURL(/home_days=7/);
  await page.goBack();
  await expect(home.getByRole("combobox", { name: "게시 기간", exact: true })).toHaveValue("30");
  await page.reload();
  await expect(home.getByRole("combobox", { name: "게시 기간", exact: true })).toHaveValue("30");
  await expect(home.getByRole("button", { name: "조회수순", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await home.getByRole("textbox", { name: "광고주, 제품, 채널로 찾아보기" }).fill("QA");
  await home.getByRole("button", { name: "검색", exact: true }).click();
  await expect(page).toHaveURL(/home_q=QA/);
  expect(new URL(page.url()).searchParams.get("home_days")).toBe("30");
  expect(new URL(page.url()).searchParams.get("home_ordering")).toBe("views");
  await expect(home.locator(".home-card:not(.home-card--placeholder)").first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)).toBe(
    false,
  );
});
