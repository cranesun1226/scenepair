import { expect, test } from "@playwright/test";
import { businessUrl, creatorUrl, djangoUrl, operatorLogin } from "./qa";

test("admin route is proxied on both portals and retired paths stay hidden", async ({ request }) => {
  for (const origin of [djangoUrl, creatorUrl, businessUrl]) {
    for (const oldPath of ["/admin", "/admin/", "/admin/login/"]) {
      const response = await request.get(`${origin}${oldPath}`, { maxRedirects: 0 });
      expect(response.status()).toBe(404);
      expect(response.headers().location).toBeUndefined();
    }
    const bare = await request.get(`${origin}/vhxnfjsqnwkehlwk!`, { maxRedirects: 0 });
    expect(bare.status()).toBe(301);
    expect(bare.headers().location).toBe("/vhxnfjsqnwkehlwk!/");
    const login = await request.get(`${origin}/vhxnfjsqnwkehlwk!/login/`);
    expect(login.status()).toBe(200);
    expect(await login.text()).toContain('<meta name="robots" content="noindex, nofollow">');
    expect(login.headers()["cache-control"]).toContain("no-store");
  }
});

test("CSV preview preserves unknown advertisers and reviewed candidates without auto-publishing", async ({ page }) => {
  await operatorLogin(page, "qa-local-operator-manager");
  const csv = Buffer.from("\ufeffvideoId,영상URL,영상제목,추정광고주,게시일\nCSVTEST0001,https://youtu.be/CSVTEST0001,CSV 검수 영상,,2026-09-01\nINVALID,https://example.test/video,잘못된 행,가 / 나,bad\n");
  async function preview() {
    await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/matching/advertisingcandidate/import/`);
    await page.locator('input[type="file"]').setInputFiles({ name: "review.csv", mimeType: "text/csv", buffer: csv });
    await page.getByRole("button", { name: "미리보기" }).click();
    await expect(page.locator("#content table")).toContainText("미상");
    await expect(page.locator("#content table")).toContainText("영상 ID를 확인");
  }
  await preview();
  await page.getByRole("button", { name: "오류 없는 행 가져오기" }).click();
  await expect(page.locator(".messagelist")).toContainText("등록 1건");
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/matching/advertisingcandidate/?q=CSVTEST0001`);
  await page.locator("#result_list tbody tr a").first().click();
  await page.getByLabel("검수 상태", { exact: false }).selectOption("REVIEWED");
  await page.getByLabel("새 기업 초안 이름").fill("CSV 검수 기업");
  await page.getByLabel("새 기업 공식 사이트").fill("https://csv-review.example.test");
  await page.locator('input[name="_save"]').first().click();
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/matching/companydirectoryentry/?q=CSV%20검수%20기업`);
  await expect(page.locator("#result_list")).toContainText("초안");
  await preview();
  await expect(page.locator("#content table")).toContainText("중복 · 기존 검수 보존");
  await page.getByRole("button", { name: "오류 없는 행 가져오기" }).click();
  await expect(page.locator(".messagelist")).toContainText("중복 1건");
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/matching/advertisingcandidate/?q=CSVTEST0001`);
  await expect(page.locator("#result_list")).toContainText("검수 완료");
});

for (const [role, username] of [
  ["manager", "qa-local-operator-manager"],
  ["viewer", "qa-local-operator-viewer"],
] as const) {
  test(`${role} can search, filter and inspect operational records`, async ({ page }) => {
    await operatorLogin(page, username);
    await expect(page.locator("#content")).toContainText("처리할 업무");
    await expect(page.getByRole("link", { name: "직접 거래 차단", exact: true })).toHaveCount(0);
    await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/operations/search/?q=QA%20라이프`);
    await expect(page.locator("body")).toContainText("QA 라이프 채널");

    for (const [model, term, filter] of [
      ["businessaccount", "QA 승인 광고주", "status__exact=REVIEW_APPROVED"],
      ["companydirectoryentry", "QA 승인 광고주", "status__exact=PUBLISHED"],
      ["matchoffer", "QA 조건 협의", "status__exact=SELECTED"],
      ["submission", "QA 기획안 제출", "status__exact=SUBMITTED"],
      ["settlement", "QA 정산 완료", "status__exact=CONFIRMED"],
    ] as const) {
      const listUrl = `${djangoUrl}/vhxnfjsqnwkehlwk!/matching/${model}/`;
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
    await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/matching/collaborationprofile/?q=QA%20라이프`);
    await expect(page.locator("#result_list")).toContainText("공개");
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-discovery_paused_at")).toHaveCount(0);
    await expect(page.locator(".field-available")).toHaveCount(0);
    await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/creators/channel/?q=QA%20라이프`);
    await page.locator("#result_list tbody tr").first().locator("a:visible").first().click();
    await expect(page.locator(".field-last_requested_at")).toHaveCount(0);
  });
}
