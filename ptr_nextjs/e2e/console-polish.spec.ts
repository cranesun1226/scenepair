import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";

test("의뢰는 한 화면에서 작성하고 닫기·뒤로가기에 미저장 입력을 보호한다", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "+ 새 의뢰", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "새 의뢰", exact: true });
  await dialog.getByRole("textbox", { name: "브랜드·제품", exact: true }).fill("저장하지 않은 의뢰");
  await page.keyboard.press("Escape");
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(dialog.getByRole("textbox", { name: "브랜드·제품", exact: true })).toHaveValue("저장하지 않은 의뢰");
  await dialog.getByRole("button", { name: /3\. 예산/ }).click();
  await dialog.getByLabel("최소 총예산 (원)", { exact: true }).fill("-1");
  await dialog.getByLabel("최대 총예산 (원)", { exact: true }).fill("1500000");
  await dialog.getByRole("button", { name: "초안 저장", exact: true }).click();
  await expect(dialog.locator('[name="budget_min"]')).toHaveAttribute("aria-invalid", "true");
  await expect(dialog.getByRole("button", { name: "공개 전 확인", exact: true })).toBeInViewport();
  await page.keyboard.press("Escape");
  await prompt.getByRole("button", { name: "변경 버리기" }).click();
  await expect(dialog).toHaveCount(0);
});

test("협업 가격은 탭 전환·브라우저 뒤로가기를 보호하고 되돌릴 수 있다", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel`);
  await page.getByRole("tab", { name: "협업 설정", exact: true }).click();
  const price = page.locator(".ppl-price-input input").first();
  await expect(price).toBeVisible();
  const original = await price.inputValue();
  await price.fill("1234567");
  await page.getByRole("tab", { name: "성과", exact: true }).click();
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(price).toHaveValue("1,234,567");
  await page.evaluate(() => history.back());
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(page.getByRole("tab", { name: "협업 설정", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.evaluate(() => history.back());
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "변경 버리기" }).click();
  await expect(page.getByRole("tab", { name: "성과", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "협업 설정", exact: true }).click();
  await expect(price).toHaveValue(original);
  await price.fill("1234567");
  await page.getByRole("button", { name: "되돌리기", exact: true }).click();
  await expect(price).toHaveValue(original);
});

test("조건 수정은 같은 상세 패널에 열리고 미저장 내용을 보호한다", async ({ page }) => {
  await creatorLogin(page);
  await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");
  await page.locator(".workspace-next-action").getByRole("button").click();
  await page.getByRole("button", { name: "참여 조건 입력", exact: true }).click();
  const editor = page.getByRole("region", { name: "참여 조건", exact: true });
  await expect(editor).toBeVisible();
  await expect(editor.getByRole("button", { name: "← 뒤로", exact: true })).toBeFocused();
  const original = await editor.getByLabel("콘텐츠 아이디어·조건").inputValue();
  await editor.getByLabel("콘텐츠 아이디어·조건").fill("변경 내용을 보존합니다");
  await editor.getByRole("button", { name: "← 뒤로", exact: true }).click();
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(editor.getByLabel("콘텐츠 아이디어·조건")).toHaveValue("변경 내용을 보존합니다");
  await editor.getByRole("button", { name: "← 뒤로", exact: true }).click();
  await prompt.getByRole("button", { name: "변경 버리기" }).click();
  await expect(editor).toHaveCount(0);
  await expect(page.getByRole("button", { name: "참여 조건 입력", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "참여 조건 입력", exact: true }).click();
  await expect(editor.getByLabel("콘텐츠 아이디어·조건")).toHaveValue(original);
});

test("양쪽 콘솔의 모든 주요 화면은 작은 폰부터 PC까지 넘치지 않는다", async ({ page }) => {
  test.setTimeout(180000);
  for (const role of ["business", "creator"] as const) {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const paths = role === "business" ? ["tab=workspace", "tab=creators", "tab=company&companyTab=info", "tab=company&companyTab=requests", "tab=settings"] : ["tab=workspace", "tab=market", "tab=market&view=company", "tab=channel&channelTab=overview", "tab=channel&channelTab=audience", "tab=channel&channelTab=profile", "tab=channel&channelTab=videos", "tab=settings"];
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      for (const path of paths) {
        await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?${path}`);
        await expect(page.locator(".console-main")).toBeVisible();
        await expect(page.locator(".console-main .loading-block")).toHaveCount(0);
        const content = path.includes("workspace") ? ".chat-overview-card" : path.includes("settings") ? ".settings-groups" : path.includes("companyTab=info") ? ".company-info-summary" : path.includes("companyTab=requests") ? ".market-item" : path.includes("channelTab=overview") ? ".metric-grid" : path.includes("channelTab=audience") ? ".audience-summary" : path.includes("channelTab=profile") ? ".ppl-price-input" : path.includes("channelTab=videos") ? ".public-videos" : path.includes("creators") ? ".creator-row" : path.includes("view=company") ? ".company-row" : ".campaign-row";
        await expect(page.locator(content).first()).toBeVisible();
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth), { message: `${role} ${path} ${width}` }).toBeLessThanOrEqual(1);
      }
    }
  }
});

test("모바일 영상 목록에 주요 수치가 보이고 설정은 작은 빈 상태를 쓴다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=videos`);
  await expect(page.locator(".video-mobile-list")).toBeVisible();
  await expect(page.locator(".video-mobile-list li").first()).toContainText("조회");
  await expect(page.locator(".video-mobile-list li").first()).toContainText("좋아요");
  await expect(page.locator(".video-desktop-table")).toBeHidden();
  await page.route("**/api/matching/blocks/", route => route.fulfill({ json: { blocks: [] } }));
  await page.goto(`${creatorUrl}/?tab=settings`);
  const toggle = page.getByRole("switch", { name: "이메일 알림" });
  await expect(toggle).toBeVisible();
  expect((await toggle.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await expect(page.locator(".empty-state--compact")).toBeVisible();
  expect((await page.locator(".empty-state--compact").boundingBox())!.height).toBeLessThan(60);
});
