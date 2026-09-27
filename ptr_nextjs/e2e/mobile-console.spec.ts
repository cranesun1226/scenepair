import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";
import type { Campaign } from "../src/lib/matching-api";

const phones = [{ width: 320, height: 568 }, { width: 390, height: 844 }, { width: 430, height: 932 }];

test.beforeEach(async ({ page }) => {
  // 화면 순회가 공유 QA 대화를 모두 읽음 처리해 다른 검사의 초기 상태를 바꾸지 않게 한다.
  // 실제 읽음 처리는 chat-experience·mobile의 업무 검사에서 검증한다.
  await page.route(/\/(?:room|consultation)\/read\/$/, route => route.fulfill({ json: {} }));
});

test("첫 협업 조건 저장 후에는 작성 보호창 없이 캠페인 탐색으로 이동한다", async ({ page }, info) => {
  const browser = info.project.name === "console-webkit" ? "webkit" : "chrome";
  await page.setViewportSize(phones[0]);
  await creatorLogin(page, `qa-local-creator-onboarding-${browser}`);
  await expect(page.getByRole("heading", { name: "협업 조건을 등록해 주세요", exact: true })).toBeVisible();
  const save = page.getByRole("button", { name: "조건 저장하고 캠페인 둘러보기", exact: true });
  await save.tap();
  await expect(page.locator(".enrollment [role=alert]")).toContainText("1개 이상");
  await page.getByRole("checkbox", { name: "기획 PPL", exact: true }).check();
  await page.locator(".ppl-price-input input").fill("800000");
  await save.tap();
  await expect(page.locator(".creator-market .campaign-row").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.get("tab")).toBe("market");
  await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true })).toHaveCount(0);
  await expectPosition(page, 0);
});

async function settleLayout(page: Page) {
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
}

async function expectPosition(page: Page, top: number) {
  await settleLayout(page);
  expect(Math.abs(await page.evaluate(() => scrollY) - top)).toBeLessThanOrEqual(1);
}

async function navigate(page: Page, role: "business" | "creator", label: string) {
  await page.getByRole("button", { name: "메뉴 열기", exact: true }).tap();
  await page.getByRole("navigation", { name: role === "business" ? "광고주 메뉴" : "인플루언서 메뉴" }).getByRole("button", { name: label, exact: true }).tap();
  await expect(page.locator(".console-sidebar")).toBeHidden();
}

test("광고 첫 진입·직접 링크·재진입은 광고주 요약부터 시작한다", async ({ page }) => {
  await businessLogin(page);
  for (const size of phones) {
    await page.setViewportSize(size);
    await page.goto(businessUrl);
    await expect(page.locator(".chat-overview")).toBeVisible();
    await navigate(page, "business", "광고");
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
    await expect(page.locator(".business-summary")).toBeInViewport();
    await expect(page.getByRole("tab", { name: "내 의뢰", exact: true })).toBeInViewport();
    await page.evaluate(() => scrollTo(0, 700));
    await navigate(page, "business", "탐색");
    await expect(page.locator(".creator-row").first()).toBeVisible();
    await navigate(page, "business", "광고");
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
    await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
    await expect(page.locator(".business-requests .market-item").first()).toBeVisible();
    await expectPosition(page, 0);
  }
});

test("모바일 광고주 사이트는 이름과 승인 상태 오른쪽에 배치된다", async ({ page }) => {
  await businessLogin(page);
  for (const size of phones) {
    await page.setViewportSize(size);
    await page.goto(`${businessUrl}/?tab=company`);
    const summary = page.locator(".business-summary");
    const identity = summary.locator(".identity-summary");
    const site = summary.getByRole("link", { name: "광고주 사이트 열기 (새 창)", exact: true });
    await expect(site).toBeVisible();
    for (const longName of [false, true]) {
      if (longName) await summary.locator("h2").evaluate(heading => { heading.textContent = "모바일에서 긴 광고주 이름도 함께 확인하는 브랜드"; });
      const nameBox = (await identity.boundingBox())!;
      const siteBox = (await site.boundingBox())!;
      expect(siteBox.x).toBeGreaterThanOrEqual(nameBox.x + nameBox.width + 11);
      expect(Math.abs(siteBox.y + siteBox.height / 2 - nameBox.y - nameBox.height / 2)).toBeLessThanOrEqual(1);
      expect(siteBox.height).toBeGreaterThanOrEqual(44);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    }
  }
});

test("의뢰를 저장한 뒤 메뉴로 광고에 재진입해도 이전 의뢰 강조가 스크롤하지 않는다", async ({ page }) => {
  await businessLogin(page);
  const { campaigns } = await (await page.request.get(`${businessUrl}/api/business/campaigns/`)).json() as { campaigns: Campaign[] };
  const draft = campaigns.find(campaign => campaign.title === "QA 광고주 초안 · 편집")!;
  expect(draft).toBeTruthy();
  // 저장 성공에 따른 UI 이동만 재현하고 공유 QA 초안은 변경하지 않는다.
  await page.route(`**/api/business/campaigns/${draft.id}/save/`, route => route.fulfill({ json: { campaign: draft } }));
  await page.goto(`${businessUrl}/?tab=company`);
  await page.locator(".market-item").filter({ hasText: draft.title }).tap();
  await page.getByRole("button", { name: "의뢰서 이어쓰기", exact: true }).tap();
  const dialog = page.getByRole("dialog", { name: "의뢰 수정", exact: true });
  await dialog.getByRole("button", { name: "초안 저장", exact: true }).tap();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(".market-detail")).toContainText(draft.title);
  await navigate(page, "business", "탐색");
  await expect(page.locator(".creator-row").first()).toBeVisible();
  await navigate(page, "business", "광고");
  await expect(page.locator(".market-item").first()).toBeVisible();
  await expectPosition(page, 0);
  await expect(page.locator(".business-summary")).toBeInViewport();
});

for (const role of ["business", "creator"] as const) {
  test(`${role} 정렬 선택과 키보드 옵션 이동은 페이지를 스크롤하지 않는다`, async ({ page }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    for (const size of phones) {
      await page.setViewportSize(size);
      await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
      await expect(page.locator(role === "business" ? ".creator-row" : ".campaign-row").first()).toBeVisible();
      const sort = page.getByRole("combobox", { name: /정렬/ });
      await sort.tap();
      await expect(page.getByRole("listbox")).toBeInViewport();
      await expectPosition(page, 0);
      await sort.press("End");
      await expectPosition(page, 0);
      await expect(page.locator(".select-option.active")).toBeInViewport();
      await sort.press("Home");
      await expectPosition(page, 0);
      await page.getByRole("option").first().tap();
      await expect(page.getByRole("listbox")).toHaveCount(0);
      await expectPosition(page, 0);
    }
  });

  test(`${role} 모든 주요 화면의 모바일 입력과 터치 영역이 읽고 누르기 쉽다`, async ({ page }) => {
    test.setTimeout(180000);
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const paths = role === "business" ? [
      ["tab=workspace", ".chat-overview"], ["tab=creators", ".creator-row"],
      ["tab=company&companyTab=requests", ".market-item"], ["tab=company&companyTab=info", ".company-info-summary"], ["tab=settings", ".settings-groups"],
    ] : [
      ["tab=workspace", ".chat-overview"], ["tab=market", ".campaign-row"], ["tab=market&view=company", ".company-row"],
      ["tab=channel&channelTab=overview", ".metric-grid"], ["tab=channel&channelTab=audience", ".audience-summary"],
      ["tab=channel&channelTab=profile", ".ppl-price-input"], ["tab=channel&channelTab=videos", ".public-videos"], ["tab=settings", ".settings-groups"],
    ];
    for (const size of [...phones, { width: 768, height: 1024 }]) {
      await page.setViewportSize(size);
      for (const [query, ready] of paths) {
        await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?${query}`);
        await expect(page.locator(ready).first()).toBeVisible();
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
        const issues = await page.locator(".console-main").evaluate(main => [...main.querySelectorAll<HTMLElement>("button, summary, input, textarea, select")].flatMap(element => {
          const rect = element.getBoundingClientRect();
          if (!rect.width || !rect.height || getComputedStyle(element).visibility === "hidden") return [];
          const label = element.getAttribute("aria-label") || element.textContent?.trim() || element.getAttribute("placeholder");
          if (element.matches("button, summary") && (rect.width < 43.5 || rect.height < 43.5)) return [`${label}: ${rect.width}×${rect.height}`];
          if (element.matches('input:not([type="checkbox"]):not([type="radio"]):not([type="file"]), textarea, select') && parseFloat(getComputedStyle(element).fontSize) < 16) return [`${label}: font ${getComputedStyle(element).fontSize}`];
          return [];
        }));
        expect(issues, `${role} ${query} ${size.width}`).toEqual([]);
      }
    }
    await page.goto(`${role === "business" ? businessUrl : creatorUrl}/?tab=${role === "business" ? "creators" : "market"}`);
    await page.getByRole("button", { name: /^필터/ }).tap();
    const minimum = page.locator(".fee-range input").first();
    await expect(minimum).toHaveCSS("font-size", "16px");
    await expect(page.locator(".fee-range .inline-action")).toHaveCSS("min-width", "44px");
  });
}

test("작은 폰에서 협업 가격을 수정해도 입력과 저장 버튼이 겹치지 않는다", async ({ page }) => {
  await page.setViewportSize(phones[0]);
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=profile`);
  const input = page.locator(".ppl-price-input input").first();
  await expect(input).toBeVisible();
  const original = await input.inputValue();
  await input.fill("9999999999");
  await expect(page.getByRole("button", { name: "되돌리기", exact: true })).toBeVisible();
  await settleLayout(page);
  expect(await input.evaluate(field => { const rect = field.getBoundingClientRect(); return document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2) === field; })).toBe(true);
  const reset = await page.getByRole("button", { name: "되돌리기", exact: true }).boundingBox();
  const save = await page.getByRole("button", { name: "변경사항 저장", exact: true }).boundingBox();
  expect(Math.abs(reset!.y - save!.y)).toBeLessThanOrEqual(1);
  await page.getByRole("button", { name: "되돌리기", exact: true }).tap();
  await expect(input).toHaveValue(original);
});

test("의뢰 상세·목록 복귀와 작성창의 선택·확인창은 작업 위치를 유지한다", async ({ page }) => {
  await businessLogin(page);
  for (const size of phones) {
    await page.setViewportSize(size);
    await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
    const row = page.locator(".market-item").filter({ hasText: "QA 인플루언서 지원 · 광고주 검토" });
    await row.scrollIntoViewIfNeeded();
    const top = await page.evaluate(() => scrollY);
    await row.tap();
    await expect(page.locator(".market-back")).toBeInViewport();
    await page.getByRole("button", { name: "← 의뢰 목록", exact: true }).tap();
    await expect(row).toBeVisible();
    await expectPosition(page, top);
    await page.getByRole("button", { name: "+ 새 의뢰", exact: true }).tap();
    const dialog = page.getByRole("dialog", { name: "새 의뢰", exact: true });
    await dialog.getByRole("textbox", { name: "브랜드·제품", exact: true }).fill("모바일 작성 위치 검사");
    await dialog.getByRole("button", { name: /2\. 목표/ }).tap();
    await dialog.getByRole("radio", { name: "기간 지정", exact: true }).tap();
    const dates = dialog.locator('input[type="date"]');
    await expect(dates).toHaveCount(2);
    for (const date of await dates.all()) {
      expect(await date.evaluate(field => field.getBoundingClientRect().right <= innerWidth - 12)).toBe(true);
    }
    const select = dialog.locator("#campaign-objective");
    await select.scrollIntoViewIfNeeded();
    const before = await dialog.locator(".dialog-body").evaluate(body => body.scrollTop);
    const documentTop = await page.evaluate(() => scrollY);
    await select.tap();
    await expect(page.getByRole("listbox")).toBeInViewport();
    await expectPosition(page, documentTop);
    await expect.poll(() => dialog.locator(".dialog-body").evaluate(body => body.scrollTop)).toBe(before);
    await dialog.getByRole("option", { name: "브랜드·제품 인지도", exact: true }).tap();
    await dialog.getByRole("button", { name: "닫기", exact: true }).tap();
    const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
    await expect(prompt).toBeVisible();
    await prompt.getByRole("button", { name: "계속 작성", exact: true }).tap();
    await expect(dialog.getByRole("textbox", { name: "브랜드·제품", exact: true })).toHaveValue("모바일 작성 위치 검사");
    await dialog.getByRole("button", { name: "닫기", exact: true }).tap();
    await prompt.getByRole("button", { name: "변경 버리기", exact: true }).tap();
    await expect(dialog).toHaveCount(0);
    await expect(page.locator("body")).not.toHaveCSS("overflow", "hidden");
  }
});

test("의뢰 입력 오류로 이동해도 작성창 제목과 닫기는 화면에 남는다", async ({ page }) => {
  await businessLogin(page);
  for (const size of phones) {
    await page.setViewportSize(size);
    await page.goto(`${businessUrl}/?tab=company`);
    await page.getByRole("button", { name: "+ 새 의뢰", exact: true }).tap();
    const dialog = page.getByRole("dialog", { name: "새 의뢰", exact: true });
    await dialog.getByRole("button", { name: /2\. 목표/ }).tap();
    await dialog.getByRole("radio", { name: "기간 지정", exact: true }).tap();
    await dialog.getByRole("button", { name: "공개 전 확인", exact: true }).tap();
    await expect(dialog.locator('[name="brand"]')).toHaveAttribute("aria-invalid", "true");
    await expect(dialog.getByRole("heading", { name: "새 의뢰", exact: true })).toBeInViewport();
    await expect(dialog.getByRole("button", { name: "닫기", exact: true })).toBeInViewport();
    await dialog.getByRole("button", { name: "닫기", exact: true }).tap();
    await page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true }).getByRole("button", { name: "변경 버리기", exact: true }).tap();
  }
});

test("터치로 대화 메뉴를 열 때 키보드 포커스를 강제로 옮기지 않는다", async ({ page }) => {
  await businessLogin(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  const menu = page.getByRole("button", { name: "대화 더보기", exact: true });
  const item = page.getByRole("menuitem", { name: "전체 메뉴", exact: true });
  await menu.tap();
  await expect(item).toBeVisible();
  await expect(item).not.toBeFocused();
  await item.tap();
  await expect(page.locator(".console-sidebar")).toBeVisible();
  const first = page.locator(".console-nav-item").first();
  await expect(first).not.toBeFocused();
  // 드로어 뒤의 닫기 배경은 오른쪽에 노출된 영역을 탭한다.
  await page.getByRole("button", { name: "메뉴 닫기", exact: true }).tap({ position: { x: page.viewportSize()!.width - 8, y: 8 } });
  await menu.focus();
  await menu.press("Enter");
  await expect(item).toBeFocused();
  await item.press("Enter");
  await expect(first).toBeFocused();
  await first.press("Escape");
  await expect(menu).toBeFocused();
});

test("성과 보조 보고서의 접기·펼치기는 화면 회전 후에도 유지된다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize(phones[0]);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=overview`);
  const toggle = page.getByRole("button", { name: "시청과 반응", exact: true });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.tap();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await page.setViewportSize(phones[2]);
  await expect(page.locator(".response-section .secondary-metrics")).toBeVisible();
  await toggle.tap();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".response-section .secondary-metrics")).toBeHidden();
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(page.locator(".response-section .secondary-metrics")).toBeVisible();
  await page.setViewportSize(phones[0]);
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".response-section .secondary-metrics")).toBeHidden();
});

for (const role of ["business", "creator"] as const) {
  test(`${role} 모든 QA 대화 단계의 관리와 업무 화면은 작은 폰에서 조작할 수 있다`, async ({ page }) => {
    test.setTimeout(240000);
    page.setDefaultTimeout(15000);
    await page.setViewportSize(phones[0]);
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const origin = role === "business" ? businessUrl : creatorUrl;
    async function menu() {
      await expect(page.locator(".chat-overview-card").first()).toBeVisible();
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).tap();
      for (const fold of await page.locator('.workspace-fold-toggle[aria-expanded="false"]').all()) await fold.tap();
    }
    await menu();
    const rooms = await page.locator(".workspace-room-item").evaluateAll(items => items.map(item => item.getAttribute("aria-label")!));
    expect(rooms.length).toBeGreaterThanOrEqual(10);
    for (const name of rooms) {
      await test.step(name, async () => {
        await page.goto(origin);
        await menu();
        await page.locator(".console-sidebar").getByRole("button", { name, exact: true }).tap();
        await expect(page.locator(".chat-main-header")).toBeVisible();
        const next = page.locator(".workspace-next-action button");
        if (await next.count()) {
          await expect(next).toBeEnabled();
          await next.tap();
          await expect(page.getByRole("dialog")).toBeVisible();
          const composer = page.locator(".dialog-overlay[open]");
          if (await composer.count()) await composer.getByRole("button", { name: "닫기", exact: true }).tap();
          const close = page.getByRole("button", { name: "협업 관리 닫기", exact: true });
          if (await close.count()) await close.tap();
        }
        const manage = page.getByRole("button", { name: "협업 관리", exact: true });
        if (await manage.count()) {
          await manage.tap();
          const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
          for (const summary of await panel.locator(".management-context > details > summary").all()) {
            if (await summary.locator("..").getAttribute("open") !== "") await summary.tap();
          }
          expect(await panel.evaluate(dialog => [...dialog.querySelectorAll<HTMLElement>('input:not([type="checkbox"]):not([type="radio"]):not([type="file"]),textarea,select')].filter(field => field.getBoundingClientRect().width && getComputedStyle(field).visibility !== "hidden" && !field.closest("[inert]")).map(field => ({ font: parseFloat(getComputedStyle(field).fontSize), right: field.getBoundingClientRect().right })).every(field => field.font >= 16 && field.right <= innerWidth + 1)), name).toBe(true);
          await page.getByRole("button", { name: "협업 관리 닫기", exact: true }).tap();
        }
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
        await expect(page.locator("body")).not.toHaveCSS("overflow", "hidden");
      });
    }
  });
}

for (const role of ["business", "creator"] as const) {
  test(`${role} 탐색의 로딩·실패·빈 결과에서도 재시도와 필터를 사용할 수 있다`, async ({ page }) => {
    await page.setViewportSize(phones[0]);
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const origin = role === "business" ? businessUrl : creatorUrl;
    const endpoint = role === "business" ? "/api/business/creators/" : "/api/matching/discover/";
    let fail = true;
    let release: () => void = () => {};
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route(url => url.pathname === endpoint, async route => {
      await gate;
      await route.fulfill(fail ? { status: 503, json: { error: "TEMPORARY_ERROR" } } : {
        json: role === "business" ? { creators: [], total: 0, analytics_enabled: false } : { items: [], total: 0 },
      });
    });
    await page.goto(`${origin}/?tab=${role === "business" ? "creators" : "market"}`);
    await expect(page.locator(".discovery-list")).toHaveAttribute("aria-busy", "true");
    release();
    const retry = page.getByRole("button", { name: "다시 불러오기", exact: true });
    await expect(retry).toBeVisible();
    fail = false;
    await retry.tap();
    await expect(page.locator(".discovery-list")).toHaveAttribute("aria-busy", "false");
    await expect(retry).toHaveCount(0);
    await expect(page.locator(".discovery .empty-state")).toBeVisible();
    await page.getByRole("button", { name: /^필터/ }).tap();
    await expect(page.locator(".fee-range input").first()).toBeInViewport();
    await expectPosition(page, 0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
  });

  test(`${role} 대화 입력은 화면이 짧아지거나 회전해도 전송 버튼과 함께 보인다`, async ({ page }) => {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await openChat(page, "QA 조건 협의 · 양측 승인");
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await input.fill("화면 크기 변경 중 작성한 메시지\n내용을 유지합니다.");
    for (const size of [{ width: 320, height: 360 }, { width: 844, height: 390 }, phones[0]]) {
      await page.setViewportSize(size);
      await expect(input).toBeInViewport({ ratio: 1 });
      await expect(page.getByRole("button", { name: "메시지 보내기", exact: true })).toBeInViewport({ ratio: 1 });
      await expect(input).toHaveValue("화면 크기 변경 중 작성한 메시지\n내용을 유지합니다.");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    }
  });
}
