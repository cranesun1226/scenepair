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

test("모바일 영상 목록에 주요 수치가 보이고 설정의 계정 동작은 나란히 배치한다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=videos`);
  await expect(page.locator(".video-mobile-list")).toBeVisible();
  await expect(page.locator(".video-mobile-list li").first()).toContainText("조회");
  await expect(page.locator(".video-mobile-list li").first()).toContainText("좋아요");
  await expect(page.locator(".video-desktop-table")).toBeHidden();
  await page.goto(`${creatorUrl}/?tab=settings`);
  const toggle = page.getByRole("switch", { name: "이메일 알림" });
  await expect(toggle).toBeVisible();
  expect((await toggle.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await expect(page.getByText("차단 관리", { exact: true })).toHaveCount(0);
  const logout = await page.getByRole("button", { name: "로그아웃", exact: true }).boundingBox();
  const withdraw = await page.getByRole("button", { name: "회원 탈퇴", exact: true }).boundingBox();
  expect(Math.abs(logout!.y - withdraw!.y)).toBeLessThanOrEqual(1);
});

/** 상태 전환에서도 구조선과 컨트롤 크기가 바뀌지 않아야 한다. */
async function controlGeometry(control: import("@playwright/test").Locator) {
  return control.evaluate(element => {
    const style = getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return {
      width: rect.width, height: rect.height,
      borders: [style.borderTopWidth, style.borderRightWidth, style.borderBottomWidth, style.borderLeftWidth],
      colors: [style.borderTopColor, style.borderRightColor, style.borderBottomColor, style.borderLeftColor],
    };
  });
}

test("양쪽 콘솔 카드는 클릭·터치·키보드에서 테두리가 겹치지 않는다", async ({ page, hasTouch, browserName }) => {
  test.setTimeout(120000);
  for (const role of ["business", "creator"] as const) {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    // 고정 상태 변경은 이 테스트 안에서만 유지한다.
    await page.route("**/api/**/chat-pins/**", route => route.fulfill({ json: { pins: [] } }));
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=workspace`);
      const card = page.locator(".chat-overview-card:visible").first();
      const main = card.locator(".chat-overview-card-main");
      const pin = card.locator(".chat-pin");
      await expect(card).toBeVisible();
      const geometry = await controlGeometry(card);
      expect(geometry.borders).toEqual(["1px", "1px", "1px", "1px"]);
      if (hasTouch) await pin.tap(); else await pin.click();
      await expect(card).toHaveCSS("outline-style", "none");
      await expect(card).toHaveCSS("box-shadow", "none");
      await expect(pin).toHaveCSS("outline-style", "none");
      expect(await controlGeometry(card)).toEqual(geometry);
      // 키보드 모드에서 본문과 내부 고정 버튼의 표시를 각각 확인한다.
      // WebKit의 기본 Tab 대상은 OS 설정에 따라 버튼을 제외하므로 직접 포커스한다.
      await page.keyboard.press("Tab");
      await pin.focus();
      if (browserName === "webkit") await main.focus(); else await page.keyboard.press("Shift+Tab");
      await expect(main).toBeFocused();
      await expect(card).not.toHaveCSS("box-shadow", "none");
      await expect(main).toHaveCSS("box-shadow", "none");
      await expect(main).toHaveCSS("outline-style", "none");
      expect(await controlGeometry(card)).toEqual(geometry);
      if (browserName === "webkit") await pin.focus(); else await page.keyboard.press("Tab");
      await expect(pin).toBeFocused();
      await expect(pin).not.toHaveCSS("box-shadow", "none");
      await expect(card).toHaveCSS("box-shadow", "none");
      const search = page.getByRole("searchbox", { name: "협업 현황 검색" });
      const searchGroup = page.locator(".chat-overview-search");
      const searchGeometry = await controlGeometry(searchGroup);
      await search.focus();
      await expect(searchGroup).not.toHaveCSS("box-shadow", "none");
      await expect(search).toHaveCSS("box-shadow", "none");
      await expect(search).toHaveCSS("outline-style", "none");
      expect(await controlGeometry(searchGroup)).toEqual(searchGeometry);
    }
  }
});

test("탭·선택·입력·차트·대화 입력은 부드러운 포커스를 하나만 표시한다", async ({ page, browserName }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
  const tab = page.locator('.tabs button[aria-selected="true"]:visible').first();
  await expect(tab).toBeVisible();
  const tabGeometry = await controlGeometry(tab);
  await page.keyboard.press("Tab");
  await tab.focus();
  await expect(tab).not.toHaveCSS("box-shadow", "none");
  await expect(tab).toHaveCSS("outline-style", "none");
  expect(await controlGeometry(tab)).toEqual(tabGeometry);
  if (browserName !== "webkit") {
    await page.emulateMedia({ forcedColors: "active" });
    await expect(tab).toHaveCSS("outline-width", "1px");
    await expect(tab).toHaveCSS("outline-style", "solid");
    await expect(tab).toHaveCSS("text-decoration-line", "underline");
    expect((await controlGeometry(tab)).width).toEqual(tabGeometry.width);
    await page.emulateMedia({ forcedColors: "none" });
  }
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  await page.getByRole("button", { name: "+ 새 의뢰", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "새 의뢰", exact: true });
  const brand = dialog.getByRole("textbox", { name: "브랜드·제품", exact: true });
  const inputGeometry = await controlGeometry(brand);
  await brand.fill("포커스 확인");
  await expect(brand).not.toHaveCSS("box-shadow", "none");
  await expect(brand).toHaveCSS("outline-style", "none");
  expect(await controlGeometry(brand)).toEqual(inputGeometry);
  await dialog.getByRole("button", { name: /2\./ }).click();
  const select = dialog.locator(".select-trigger:visible").first();
  const selectGeometry = await controlGeometry(select);
  await page.keyboard.press("Tab");
  await select.focus();
  await expect(select).not.toHaveCSS("box-shadow", "none");
  await expect(select).toHaveCSS("outline-style", "none");
  expect(await controlGeometry(select)).toEqual(selectGeometry);
  await page.keyboard.press("ArrowDown");
  await expect(dialog.getByRole("listbox")).toBeVisible();
  await page.keyboard.press("Escape");
  const chip = dialog.locator(".chip:visible").first();
  const chipGeometry = await controlGeometry(chip);
  await chip.click();
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  expect(await controlGeometry(chip)).toEqual(chipGeometry);
  await page.keyboard.press("Tab");
  await chip.focus();
  await expect(chip).toHaveCSS("background-color", "rgb(240, 240, 240)");
  await page.keyboard.press("Space");
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  await expect(chip).toHaveCSS("background-color", "rgb(237, 242, 229)");
  expect(await controlGeometry(chip)).toEqual(chipGeometry);
  const selectedRadio = dialog.locator('.segmented-option[aria-checked="true"]:visible').first();
  await selectedRadio.focus();
  await expect(selectedRadio).toHaveCSS("background-color", "rgb(23, 23, 23)");
  await expect(selectedRadio).not.toHaveCSS("box-shadow", "none");
  await dialog.getByRole("button", { name: /3\. 예산/ }).click();
  const minBudget = dialog.locator('[name="budget_min"]');
  await minBudget.fill("-1");
  await dialog.getByLabel("최대 총예산 (원)", { exact: true }).fill("1500000");
  await dialog.getByRole("button", { name: "초안 저장", exact: true }).click();
  await expect(minBudget).toHaveAttribute("aria-invalid", "true");
  await minBudget.focus();
  await expect(minBudget).toHaveCSS("background-color", "rgb(249, 235, 233)");
  await expect(minBudget).toHaveCSS("border-top-width", "1px");
  await dialog.getByLabel("최대 총예산 (원)", { exact: true }).focus();
  await expect(minBudget).toHaveCSS("background-color", "rgb(249, 235, 233)");
  await page.keyboard.press("Escape");
  await page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }).getByRole("button", { name: "변경 버리기", exact: true }).click();

  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  const chart = page.locator(".trend-chart--interactive").first();
  await expect(chart).toBeVisible();
  const chartGeometry = await controlGeometry(chart);
  await page.keyboard.press("Tab");
  await chart.focus();
  await expect(chart).not.toHaveCSS("box-shadow", "none");
  await expect(chart).toHaveCSS("outline-style", "none");
  expect(await controlGeometry(chart)).toEqual(chartGeometry);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
  const composer = page.locator(".chat-composer-dock .room-composer");
  const composerGeometry = await controlGeometry(composer);
  await input.focus();
  await expect(composer).not.toHaveCSS("box-shadow", "none");
  await expect(input).toHaveCSS("box-shadow", "none");
  await expect(input).toHaveCSS("outline-style", "none");
  expect(await controlGeometry(composer)).toEqual(composerGeometry);
});
