import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl } from "./qa";

test.setTimeout(45_000);

const inquiryId = "00000000-0000-4000-8000-000000000081";
const channelId = "00000000-0000-4000-8000-000000000082";
const option = (index: number) => ({ id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`, title: `제안 캠페인 ${index}`, brand: "테스트 브랜드", status_label: "접수", audience: "" });
const campaign = option(1);

async function openTerms(page: Page, linked = false) {
  await businessLogin(page);
  const inquiry = {
    id: inquiryId, channel_id: channelId, channel_title: "제안 테스트 채널", channel_youtube_id: "UCqa",
    company_id: 1, company_name: "테스트 광고주", company_website: "", campaign_id: linked ? campaign.id : null,
    campaign_title: linked ? campaign.title : null, ppl_type: "PLANNED", ppl_type_label: "기획 PPL", reference_price: 500000,
    status: "OPEN", open: true, replied: true, expires_at: "2099-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
    thread: { kind: "inquiry", id: inquiryId }, room: { unread: 0, last_text: "", last_at: null },
  };
  await page.route(`**/api/business/inquiries/${inquiryId}/room/**`, route => route.fulfill({ json: {
    inquiry, thread: inquiry.thread,
    room: { open: true, can_send: true, messages: [], last_id: 0, last_read: 0, peer_last_read: 0, has_more: false, unread: 0 },
  } }));
  await page.goto(`${businessUrl}/?tab=workspace&thread=inquiry:${inquiryId}`);
  await page.getByRole("button", { name: "협업 조건 정리", exact: true }).click();
  return page.getByRole("dialog", { name: "협업 관리", exact: true });
}

async function mockOptions(page: Page, count = 1) {
  await page.route("**/api/business/campaigns/options/?**", route => {
    const params = new URL(route.request().url()).searchParams;
    const all = Array.from({ length: count }, (_, i) => option(i + 1));
    const filtered = all.filter(item => `${item.title} ${item.brand}`.includes(params.get("keyword") || ""));
    const offset = Number(params.get("offset"));
    return route.fulfill({ json: { campaigns: filtered.slice(offset, offset + 20), total: filtered.length, selected: all.find(item => item.id === params.get("selected")) || null } });
  });
}

async function fillProposal(page: Page) {
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await panel.getByRole("spinbutton", { name: "제안 보수 범위 최소" }).fill("800000");
  await panel.getByRole("textbox", { name: "제안 내용" }).fill("작성 중인 제안 내용");
}

async function selectCampaign(page: Page, index = 1) {
  await page.locator(".campaign-picker > button").click();
  await page.getByRole("dialog", { name: "제안 캠페인 선택" }).getByRole("button").filter({ has: page.getByText(`제안 캠페인 ${index}`, { exact: true }) }).click();
  await expect(page.getByRole("button", { name: "제안 보내기", exact: true })).toBeEnabled();
}

test("proposal requires explicit campaign selection and keeps keyboard focus across viewports", async ({ page, isMobile }) => {
  await mockOptions(page);
  const panel = await openTerms(page);
  await expect(panel.locator(".campaign-picker")).toContainText("캠페인 선택");
  await expect(panel.getByRole("button", { name: "제안 보내기" })).toBeDisabled();
  const picker = panel.locator(".campaign-picker > button");
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ forcedColors: width === 320 ? "active" : "none", reducedMotion: width === 1440 ? "no-preference" : "reduce" });
    await picker.click();
    const menu = page.getByRole("dialog", { name: "제안 캠페인 선택" });
    await expect(menu.locator(".campaign-option")).toHaveCount(1);
    await expect(menu.locator(".campaign-option")).toBeEnabled();
    await expect(menu.getByText("캠페인 없이 문의")).toHaveCount(0);
    const bounds = (await menu.boundingBox())!;
    expect(bounds.x).toBeGreaterThanOrEqual(15);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width - 15);
    await page.screenshot({ path: `/tmp/porturun-proposal-${width}.png` });
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(picker).toBeFocused();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  }
  await selectCampaign(page);
  const create = panel.getByRole("button", { name: "새 캠페인 작성" });
  if (isMobile) {
    // Mobile WebKit uses touch navigation; Tab does not visit every button.
    await create.tap();
    const form = page.getByRole("region", { name: "새 의뢰" });
    await expect(form).toBeVisible();
    await form.getByRole("button", { name: "← 뒤로", exact: true }).tap();
    await expect(picker).toContainText(campaign.title);
  } else {
    await picker.focus();
    await page.keyboard.press("Tab");
    await expect(create).toBeFocused();
  }
});

test("campaign options handle empty results, search, paging and network retry", async ({ page }) => {
  await mockOptions(page, 21);
  const panel = await openTerms(page);
  await panel.locator(".campaign-picker > button").click();
  const menu = page.getByRole("dialog", { name: "제안 캠페인 선택" });
  await expect(menu.locator(".campaign-option")).toHaveCount(20);
  await menu.getByRole("button", { name: "다음", exact: true }).click();
  await expect(menu.locator(".campaign-option")).toHaveCount(1);
  await expect(menu).toContainText("제안 캠페인 21");
  await menu.getByRole("searchbox").fill("제안 캠페인 3");
  await expect(menu.locator(".campaign-option")).toHaveCount(1);
  await expect(menu).toContainText("제안 캠페인 3");
  await menu.getByRole("searchbox").fill("없는 캠페인");
  await expect(menu.getByText("검색 결과가 없습니다.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.unroute("**/api/business/campaigns/options/?**");
  await page.route("**/api/business/campaigns/options/?**", route => route.abort());
  await panel.locator(".campaign-picker > button").click();
  await expect(panel.getByRole("button", { name: "다시 불러오기", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.unroute("**/api/business/campaigns/options/?**");
  await mockOptions(page, 0);
  await panel.getByRole("button", { name: "다시 불러오기", exact: true }).click();
  await panel.locator(".campaign-picker > button").click();
  await page.getByRole("dialog", { name: "제안 캠페인 선택" }).getByRole("searchbox").fill("");
  await expect(page.getByText("제안할 캠페인이 없습니다.")).toBeVisible();
  await expect(panel.getByRole("button", { name: "새 캠페인 작성" })).toBeVisible();
});

test("proposal preserves input on campaign cancellation, navigation and failed conversion", async ({ page }) => {
  await mockOptions(page);
  const panel = await openTerms(page);
  await selectCampaign(page);
  await fillProposal(page);
  await panel.getByRole("button", { name: "새 캠페인 작성" }).click();
  await page.getByRole("region", { name: "새 의뢰" }).getByRole("button", { name: "← 뒤로", exact: true }).click();
  await expect(panel.getByRole("textbox", { name: "제안 내용" })).toHaveValue("작성 중인 제안 내용");
  await panel.getByRole("button", { name: "협업 관리 닫기" }).click();
  const unsaved = page.getByRole("dialog", { name: "저장하지 않은 변경사항" });
  await expect(unsaved).toBeVisible();
  await unsaved.getByRole("button", { name: "계속 작성" }).click();
  await expect(panel.getByRole("textbox", { name: "제안 내용" })).toHaveValue("작성 중인 제안 내용");
  await page.route(`**/api/business/inquiries/${inquiryId}/convert/`, route => route.fulfill({ status: 400, json: { error: "VALIDATION_ERROR", detail: "이미 지원·협의 중인 인플루언서입니다." } }));
  await panel.getByRole("button", { name: "제안 보내기" }).click();
  await expect(panel.getByRole("alert")).toContainText("이미 지원");
  await expect(panel.getByRole("textbox", { name: "제안 내용" })).toHaveValue("작성 중인 제안 내용");
  await expect(panel.getByRole("spinbutton", { name: "제안 보수 범위 최소" })).toHaveValue("800000");
});

test("campaign becoming unavailable blocks proposal and permits reselection", async ({ page }) => {
  await mockOptions(page, 2);
  const panel = await openTerms(page);
  await selectCampaign(page);
  await fillProposal(page);
  await page.unroute("**/api/business/campaigns/options/?**");
  await page.route("**/api/business/campaigns/options/?**", route => new URL(route.request().url()).searchParams.get("selected") === campaign.id
    ? route.fulfill({ status: 404, json: { error: "NOT_FOUND" } })
    : route.fulfill({ json: { campaigns: [option(2)], selected: new URL(route.request().url()).searchParams.get("selected") === option(2).id ? option(2) : null, total: 1 } }));
  await page.route(`**/api/business/inquiries/${inquiryId}/convert/`, route => route.fulfill({ status: 400, json: { error: "VALIDATION_ERROR", detail: "진행 중인 캠페인에만 제안할 수 있습니다." } }));
  await panel.getByRole("button", { name: "제안 보내기" }).click();
  await expect(panel.getByText(/선택한 캠페인에 더 이상 제안/)).toBeVisible();
  await expect(panel.getByRole("button", { name: "제안 보내기" })).toBeDisabled();
  await expect(panel.getByRole("textbox", { name: "제안 내용" })).toHaveValue("작성 중인 제안 내용");
  await selectCampaign(page, 2);
  await expect(panel.getByText(/선택한 캠페인에 더 이상 제안/)).toHaveCount(0);
});

test("draft creation preserves selection while publication selects the new campaign", async ({ page }) => {
  await mockOptions(page, 2);
  const panel = await openTerms(page);
  await selectCampaign(page);
  await fillProposal(page);
  const submissions: boolean[] = [];
  await page.route("**/api/business/campaigns/save/", route => {
    const payload = route.request().postDataJSON();
    submissions.push(payload.submit);
    return route.fulfill({ json: { campaign: { ...option(2), status: payload.submit ? "RECEIVED" : "DRAFT", mode: "DIRECT", origin: "BUSINESS" } } });
  });
  await panel.getByRole("button", { name: "새 캠페인 작성" }).click();
  let form = page.getByRole("region", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("초안 브랜드");
  await form.getByRole("button", { name: "초안 저장", exact: true }).click();
  await expect(form).toHaveCount(0);
  await expect(panel.locator(".campaign-picker > button")).toContainText(campaign.title);
  await expect(panel.getByText(/초안을 저장했습니다/)).toBeVisible();
  await panel.getByRole("button", { name: "새 캠페인 작성" }).click();
  form = page.getByRole("region", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("공개 브랜드");
  await form.getByRole("button", { name: /2\. 목표/ }).click();
  await form.locator("#campaign-objective").click();
  await page.getByRole("option", { name: "브랜드·제품 인지도" }).click();
  await form.locator("#campaign-ppl-type").click();
  await page.getByRole("option", { name: "기획 PPL" }).click();
  await form.getByRole("radiogroup", { name: "희망 일정" }).getByRole("radio", { name: "협의" }).click();
  await form.getByRole("button", { name: /3\. 예산/ }).click();
  await form.getByLabel("최소 총예산 (원)", { exact: true }).fill("700000");
  await form.getByLabel("최대 총예산 (원)", { exact: true }).fill("1500000");
  await form.getByRole("button", { name: /4\. 산출물/ }).click();
  await form.getByRole("textbox", { name: "산출물·필수 메시지" }).fill("기획 PPL 영상 1건");
  await form.getByRole("button", { name: "공개 전 확인", exact: true }).click();
  expect(submissions).toEqual([false]);
  await form.getByRole("button", { name: "캠페인 공개", exact: true }).click();
  await expect(form).toHaveCount(0);
  await expect(panel.locator(".campaign-picker > button")).toContainText(option(2).title);
  await expect(panel.getByRole("textbox", { name: "제안 내용" })).toHaveValue("작성 중인 제안 내용");
  expect(submissions).toEqual([false, true]);
});

test("campaign-bound inquiries keep their campaign fixed", async ({ page }) => {
  await mockOptions(page);
  const panel = await openTerms(page, true);
  await expect(panel.locator(".campaign-picker > button")).toContainText(campaign.title);
  await expect(panel.locator(".campaign-picker > button")).toBeDisabled();
  await expect(panel.getByRole("button", { name: "새 캠페인 작성" })).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "제안 보내기" })).toBeEnabled();
});
