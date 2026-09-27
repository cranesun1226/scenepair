import { expect, test } from "@playwright/test";
import { creatorLogin, creatorUrl, djangoUrl, operatorLogin } from "./qa";

for (const [role, username] of [
  ["manager", "qa-local-operator-manager"],
  ["viewer", "qa-local-operator-viewer"],
] as const) {
  test(`${role} can search, filter and inspect operational records`, async ({ page }) => {
    await operatorLogin(page, username);
    await expect(page.locator("#content")).toContainText("처리할 업무");
    await expect(page.getByRole("link", { name: "직접 거래 차단", exact: true })).toHaveCount(0);
    await page.goto("http://localhost:8100/admin/operations/search/?q=QA%20라이프");
    await expect(page.locator("body")).toContainText("QA 라이프 채널");

    for (const [model, term, filter] of [
      ["businessaccount", "QA 승인 광고주", "status__exact=REVIEW_APPROVED"],
      ["campaign", "QA 기획안 제출", "status__exact=AGREED"],
      ["matchoffer", "QA 조건 협의", "status__exact=SELECTED"],
      ["submission", "QA 기획안 제출", "status__exact=SUBMITTED"],
      ["settlement", "QA 정산 완료", "status__exact=CONFIRMED"],
    ] as const) {
      const listUrl = `http://localhost:8100/admin/matching/${model}/`;
      await page.goto(`${listUrl}?q=${encodeURIComponent(term)}`);
      await expect(page.locator("#result_list")).toContainText(term);
      await page.goto(`${listUrl}?${filter}`);
      await expect(page.locator("#result_list tbody tr").first()).toBeVisible();
      await page.goto(`${listUrl}?q=${encodeURIComponent(term)}`);
      await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
      await expect(page.locator("#content")).toContainText(term);
      if (model === "businessaccount") await expect(page.locator(".field-directory_registered_at .readonly")).not.toHaveText("-");
      if (role === "viewer") {
        await expect(page.locator('input[name="_save"]')).toHaveCount(0);
        await expect(page.locator('input[name="_delete"]')).toHaveCount(0);
      } else {
        await expect(page.locator('input[name="_save"]').first()).toBeVisible();
        await expect(page.locator('input[name="_delete"]')).toHaveCount(0);
      }
    }
    await page.goto("http://localhost:8100/admin/matching/collaborationprofile/?q=QA%20라이프");
    await expect(page.locator("#result_list")).toContainText("공개");
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-discovery_paused_at")).toHaveCount(0);
    await expect(page.locator(".field-available")).toHaveCount(0);
    await page.goto("http://localhost:8100/admin/creators/channel/?q=QA%20라이프");
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-last_requested_at")).toHaveCount(0);
  });
}

test("operator registers a draft, previews, publishes and links an advertiser", async ({ page, browser }) => {
  // localhost의 Admin과 인플루언서는 같은 쿠키 이름을 사용하므로 별도 세션으로 검증한다.
  const creator = await browser.newPage();
  await creatorLogin(creator);
  await operatorLogin(page, "qa-local-operator-manager");
  await page.goto(`${djangoUrl}/admin/matching/companydirectoryentry/add/`);
  await page.getByLabel("기업명:", { exact: true }).fill("QA Admin 등록 기업");
  await page.getByLabel("공식 사이트:", { exact: true }).fill("https://example.test/admin-brand");
  await page.getByLabel("공개 소개:", { exact: true }).fill("공개 광고 이력을 조사한 기업");
  await page.locator("#id_evidence-0-source").selectOption("YOUTUBE");
  await page.locator("#id_evidence-0-url").fill("https://www.youtube.com/watch?v=qa-admin-evidence");
  await page.locator('input[name="_continue"]').first().click();
  await expect(page).toHaveURL(/companydirectoryentry\/[0-9a-f-]+\/change\//);
  const changeUrl = page.url();
  const id = new URL(changeUrl).pathname.split("/").at(-3)!;
  await expect(page.locator(".field-status_display")).toContainText("초안");
  for (const width of [1440, 768, 390, 320, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    if ([1440, 390].includes(width)) await page.screenshot({ path: `/tmp/porturun-directory-admin-${width}.png` });
  }
  await page.getByRole("link", { name: "공개 미리보기", exact: true }).click();
  await expect(page.locator("#content")).toContainText("QA Admin 등록 기업");
  await expect(page.locator("#content")).toContainText("YouTube 영상");
  await page.getByRole("link", { name: "기업 관리로 돌아가기" }).click();
  await page.getByRole("link", { name: "기업 공개", exact: true }).click();
  await expect(page.getByRole("heading", { name: "기업 공개" })).toBeVisible();
  await page.getByRole("button", { name: "공개", exact: true }).click();
  await expect(page.locator(".field-status_display")).toContainText("공개");
  const publicData = await creator.request.get(`${creatorUrl}/api/matching/company-directory/?registration=external`).then(response => response.json());
  expect(publicData.items.some((item: { company: { id: string } }) => item.company.id === id)).toBe(true);
  await page.getByRole("link", { name: "가입 계정 연결", exact: true }).click();
  const business = page.getByLabel("연결할 가입 광고주:");
  const option = await business.locator("option").filter({ hasText: "QA 승인 광고주" }).getAttribute("value");
  await business.selectOption(option!);
  await page.getByLabel("작업 사유:").fill("테스트 기업과 가입 계정 비교 확인");
  await page.setViewportSize({ width: 390, height: 1000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole("button", { name: "가입 계정 연결", exact: true }).click();
  await expect(page.locator(".field-status_display")).toContainText("가입 계정 연결");
  const linkedData = await creator.request.get(`${creatorUrl}/api/matching/company-directory/?registration=external`).then(response => response.json());
  expect(linkedData.items.some((item: { company: { id: string } }) => item.company.id === id)).toBe(false);
  await page.getByRole("link", { name: "연결 해제", exact: true }).click();
  await page.getByLabel("작업 사유:").fill("테스트 연결 정정");
  await page.getByRole("button", { name: "가입 계정 연결 해제", exact: true }).click();
  await expect(page.locator(".field-status_display")).toContainText("비공개");
  await page.getByRole("link", { name: "운영 이력 보기" }).click();
  await expect(page.locator("#result_list")).toContainText("미가입 기업 계정 연결 해제");
  const viewer = await browser.newPage();
  await operatorLogin(viewer, "qa-local-operator-viewer");
  await viewer.goto(changeUrl);
  await expect(viewer.locator('input[name="_save"]')).toHaveCount(0);
  await expect(viewer.getByRole("link", { name: "기업 공개", exact: true })).toHaveCount(0);
  await viewer.getByRole("link", { name: "공개 미리보기", exact: true }).click();
  await expect(viewer.locator("#content")).toContainText("QA Admin 등록 기업");
  await viewer.close();
  await creator.close();
});
