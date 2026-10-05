import { expect, test } from "@playwright/test";
import { resolve } from "node:path";
import { businessUrl } from "./qa";

// Read-only signup UI checks: no real signup, owner assertion or external upload.
test("brand-logo requirement preserves separate legal checkboxes on desktop and mobile", async ({
  page,
}) => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(businessUrl);
    const field = page.getByRole("group", { name: "기업 로고 (필수)" });
    await expect(field).toBeVisible();
    const file = field.getByLabel("기업 로고 파일");
    await expect(file).toHaveAttribute("required", "");
    await expect(file).toHaveAttribute("accept", "image/png,image/jpeg,image/webp");
    const authority = field.getByRole("checkbox", { name: "기업 로고를 표시할 권한이 있습니다." });
    await expect(authority).not.toBeChecked();
    await expect(authority).toHaveAttribute("required", "");
    await expect
      .poll(() =>
        authority.locator("..").evaluate((label) => {
          const control = label.querySelector("input")!.getBoundingClientRect();
          const text = label.querySelector("span")!.getBoundingClientRect();
          return control.right <= text.left && Math.abs(control.top - text.top) < 8;
        }),
      )
      .toBe(true);
    await page.screenshot({
      path: resolve(__dirname, `../../output/official-pipeline/required-logo-signup-${width}.png`),
      fullPage: true,
    });
    await expect(page.locator(".legal-signup").getByRole("checkbox")).toHaveCount(2);
    await file.setInputFiles({
      name: "corrupt.png",
      mimeType: "image/png",
      buffer: Buffer.from("not an image"),
    });
    await expect(field.getByRole("alert")).toHaveText("이미지 파일 내용을 확인해 주세요.");
    await expect(authority).not.toBeChecked();
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBe(true);
  }
  await page.goto(`${businessUrl}/?auth=login`);
  await expect(page.getByRole("group", { name: "기업 로고 (필수)" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "광고주 로그인", exact: true })).toBeVisible();
});
