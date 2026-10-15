import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";

test("advertiser compares one row per channel and follows the YouTube link", async ({ page }) => {
  await businessLogin(page);
  await page
    .getByRole("navigation", { name: "광고주 메뉴" })
    .getByRole("button", { name: "탐색" })
    .click();
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명 검색").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  const rows = page
    .getByRole("group", { name: "협업 가능 인플루언서 목록" })
    .locator(".discovery-row");
  await expect(rows).toHaveCount(1);
  const row = rows.first();
  await expect(row).toContainText("대표 확정가");
  await expect(row).toContainText("CPV");
  await expect(row.getByRole("link", { name: /QA 라이프 채널/ })).toHaveAttribute(
    "href",
    /youtube\.com\/channel\//,
  );
  await expect(row.getByRole("link", { name: /QA 라이프 채널/ })).toHaveAttribute(
    "target",
    "_blank",
  );
  await expect(row.getByRole("button", { name: "대화 이어가기" })).toBeVisible();
  await expect(page.locator(".market-detail")).toHaveCount(0);
  const channelId = (await row.getAttribute("data-market-key"))!.split(":")[0];
  await page.goto(`${businessUrl}/?tab=creators&creator=${channelId}:PLANNED`);
  await expect(page.locator(".discovery-row").first()).toContainText("QA 라이프 채널");
});

test("empty chat starts with a conversation prompt and keeps terms in the side panel", async ({
  page,
}) => {
  await businessLogin(page);
  await page.route(/\/api\/business\/chat-sessions\/[^/]+\/room\/(?:\?.*)?$/, async (route) => {
    try {
      const response = await route.fetch();
      const payload = await response.json();
      payload.room.messages = [];
      payload.room.last_id = 0;
      payload.room.has_more = false;
      await route.fulfill({ response, json: payload });
    } catch (error) {
      // 탭 전환 중 취소된 이전 방 요청은 응답 객체가 폐기될 수 있다.
      if (!(error instanceof Error) || !error.message.includes("Response has been disposed"))
        throw error;
      await route.continue().catch(() => {});
    }
  });
  await openChat(page, "QA 인플루언서 역제안 · 광고주 검토");

  await expect(
    page.getByRole("heading", { name: "여기서 대화를 시작하세요", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".chat-offer-summary")).toHaveCount(0);
  const mobile = (page.viewportSize()?.width || 1440) < 921;
  if (mobile) await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await panel.getByRole("tab", { name: "조건", exact: true }).click();
  await expect(panel.getByText("유튜브 영상 1건", { exact: true })).toBeVisible();
  await page.unrouteAll({ behavior: "wait" });
});

test("chat next action doesn't repeat its button label", async ({ page }) => {
  await creatorLogin(page);
  await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");

  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const nextAction = page.locator(".chat-detail-panel[open] .workspace-next-action:visible");
  await expect(nextAction.getByText("다음 할 일", { exact: true })).toBeVisible();
  await expect(nextAction.locator("strong")).toHaveCount(0);
  await expect(nextAction.getByRole("button", { name: "제안 응답" })).toBeVisible();
});

test("creator channel legacy links and period context survive detail navigation", async ({
  page,
}) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=videos&period=90`);
  await expect(page.getByRole("heading", { name: "공개 영상 목록" })).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "분석 기간" })).toHaveCount(0);
  await page.getByRole("button", { name: "← 성과로 돌아가기" }).click();
  await expect(page.getByRole("radio", { name: "90일" })).toHaveAttribute("aria-checked", "true");

  await page.goto(`${creatorUrl}/?tab=channel&channelTab=manage`);
  await expect(page.getByRole("dialog", { name: "채널 관리" })).toBeVisible();
  await page
    .getByRole("dialog", { name: "채널 관리" })
    .getByRole("button", { name: "닫기" })
    .click();
  await expect(page.getByRole("tab", { name: "성과" })).toHaveAttribute("aria-selected", "true");

  await page.getByRole("tab", { name: "협업 설정" }).click();
  await page
    .getByRole("navigation", { name: "인플루언서 메뉴" })
    .getByRole("button", { name: "탐색" })
    .click();
  await page
    .getByRole("navigation", { name: "인플루언서 메뉴" })
    .getByRole("button", { name: "채널" })
    .click();
  await expect(page.getByRole("tab", { name: "성과" })).toHaveAttribute("aria-selected", "true");
});

test("advertiser website changes wait for review before the directory link changes", async ({
  page,
}) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
  await page.getByRole("button", { name: "정보 수정", exact: true }).click();
  await page
    .getByRole("textbox", { name: "광고주 사이트", exact: true })
    .fill("https://example.test/updated");
  await page.getByRole("button", { name: "변경 저장", exact: true }).click();
  const profile = page.locator(".company-info-summary");
  await expect(
    profile
      .locator("div")
      .filter({ has: page.getByText("공개 사이트", { exact: true }) })
      .locator("dd"),
  ).toHaveText("https://example.test/qa");
  await expect(
    profile
      .locator("div")
      .filter({ has: page.getByText("검토 중인 사이트", { exact: true }) })
      .locator("dd"),
  ).toHaveText("https://example.test/updated");
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company`);
  const company = page
    .getByRole("group", { name: "광고주 목록" })
    .locator(".discovery-row")
    .filter({ hasText: "QA 승인 광고주" });
  await company.getByRole("button", { name: "상세 보기", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "광고주 상세" }).getByRole("link", { name: /공식 사이트/ }),
  ).toHaveAttribute("href", "https://example.test/qa");
});

test("pending advertiser and empty creator see their gates", async ({ browser }) => {
  const business = await browser.newPage();
  await businessLogin(business, "qa-local-business-pending");
  await expect(
    business.getByRole("heading", { name: "운영진 연락을 기다려 주세요" }),
  ).toBeVisible();
  await expect(business.getByRole("navigation", { name: "광고주 메뉴" })).toHaveCount(0);
  await business.close();

  const creator = await browser.newPage();
  await creatorLogin(creator, "qa-local-creator-empty");
  await expect(creator.locator("main")).toContainText("채널");
  await expect(creator.getByRole("navigation", { name: "인플루언서 메뉴" })).toHaveCount(0);
  await creator.close();
});

test("advertiser and creator exchange a negotiation message", async ({ browser }) => {
  const advertiser = await browser.newPage();
  await businessLogin(advertiser);
  await openChat(advertiser, "QA 조건 협의 · 양측 승인");
  await advertiser.getByRole("textbox", { name: "메시지 입력" }).fill("E2E 협의 확인");
  await advertiser.getByRole("textbox", { name: "메시지 입력" }).press("Enter");
  await expect(advertiser.getByRole("textbox", { name: "메시지 입력" })).toHaveValue("");
  await expect(advertiser.getByRole("textbox", { name: "메시지 입력" })).toBeFocused();
  await expect(advertiser.locator(".chat-main")).toContainText("E2E 협의 확인");

  const creator = await browser.newPage();
  await creatorLogin(creator);
  await openChat(creator, "QA 조건 협의 · 양측 승인");
  await expect(creator.locator(".chat-main")).toContainText("E2E 협의 확인");
  await creator.getByRole("textbox", { name: "메시지 입력" }).fill("E2E 조건 확인 완료");
  await creator.getByRole("textbox", { name: "메시지 입력" }).press("Enter");
  await expect(creator.getByRole("textbox", { name: "메시지 입력" })).toHaveValue("");
  await expect(creator.getByRole("textbox", { name: "메시지 입력" })).toBeFocused();
  await expect(creator.locator(".chat-main")).toContainText("E2E 조건 확인 완료");
  await expect(advertiser.locator(".chat-main")).toContainText("E2E 조건 확인 완료");
  await advertiser.close();
  await creator.close();
});

test("chat composer handles a maximum-length multiline message without footer controls", async ({
  page,
}) => {
  await businessLogin(page);
  await page
    .getByRole("navigation", { name: "광고주 메뉴" })
    .getByRole("button", { name: "채팅" })
    .click();
  await openChat(page, "QA 조건 협의 · 양측 승인");

  const dock = page.locator(".chat-composer-dock");
  await expect(dock.locator(".chat-composer-footer")).toHaveCount(0);
  await expect(dock.getByText("자주 쓰는 문구")).toHaveCount(0);
  await expect(dock.getByText("제작물·진행 기록", { exact: true })).toHaveCount(0);

  const messageInput = page.getByRole("textbox", { name: "메시지 입력" });
  const longMessage = Array.from(
    { length: 100 },
    (_, index) => `문단 ${index + 1}: 일정과 조건을 상세히 기록하고 줄바꿈과 긴 입력을 확인합니다.`,
  )
    .join("\n")
    .slice(0, 3000);
  await messageInput.fill(longMessage);
  await expect(messageInput).toHaveValue(longMessage);
  await expect(messageInput).toHaveAttribute("maxlength", "3000");

  const layout = await page.evaluate(() => {
    const textarea = document.querySelector<HTMLTextAreaElement>(
      '.chat-composer-dock textarea[aria-label="메시지 입력"]',
    )!;
    const dock = document.querySelector(".chat-composer-dock")!;
    const dockRect = dock.getBoundingClientRect();
    const composer = document.querySelector(".chat-room .room-composer")!;
    const textareaRect = textarea.getBoundingClientRect();
    const sendRect = document
      .querySelector<HTMLButtonElement>('.chat-composer-dock button[aria-label="메시지 보내기"]')!
      .getBoundingClientRect();
    return {
      textareaHeight: textareaRect.height,
      textareaScrollHeight: textarea.scrollHeight,
      textareaOutline: getComputedStyle(textarea).outlineStyle,
      composerBorderColor: getComputedStyle(composer).borderTopColor,
      dockBorderTopWidth: getComputedStyle(dock).borderTopWidth,
      inputAndSendSeparated: textareaRect.right < sendRect.left,
      sendVisible:
        sendRect.width > 0 && sendRect.left >= dockRect.left && sendRect.right <= dockRect.right,
    };
  });
  expect(layout.textareaHeight).toBeLessThanOrEqual(244);
  expect(layout.textareaScrollHeight).toBeGreaterThan(layout.textareaHeight);
  expect(layout.textareaOutline).toBe("none");
  expect(layout.composerBorderColor).not.toBe("rgb(23, 23, 23)");
  expect(layout.dockBorderTopWidth).toBe("0px");
  expect(layout.inputAndSendSeparated).toBe(true);
  expect(layout.sendVisible).toBe(true);
  await expect(dock.getByText("3,000 / 3,000자")).toBeVisible();

  await page.getByRole("button", { name: "메시지 보내기" }).click();
  const sentMessage = page.locator(".room-bubble.mine p").last();
  await expect.poll(() => sentMessage.evaluate((element) => element.textContent)).toBe(longMessage);
});

test("production review and publication checks open the correct work panels", async ({ page }) => {
  await businessLogin(page);
  await openChat(page, "QA 기획안 제출 · 광고주 검수");
  await expect(page.locator(".workspace-next-action")).toContainText("기획안 검수");
  await page.locator(".workspace-next-action button").click();
  await expect(page.getByRole("dialog", { name: "협업 관리" })).toContainText("QA 기획안");
  const close = page.getByRole("button", { name: "협업 관리 닫기" });
  if (await close.isVisible()) await close.click();

  await openChat(page, "QA 공개 확인 · 지급 보고");
  await expect(page.locator(".workspace-next-action")).toContainText("공개 확인");
  await page.locator(".workspace-next-action button").click();
  await expect(page.getByRole("dialog", { name: "협업 관리" })).toContainText("유료 프로모션 표시");
});

test("publication confirmation reaches settlement receipt", async ({ browser }) => {
  const { viewport, isMobile, hasTouch } = test.info().project.use;
  const advertiser = await browser.newPage({ viewport, isMobile, hasTouch });
  await businessLogin(advertiser);
  await openChat(advertiser, "QA 공개 확인 · 지급 보고");
  await advertiser.locator(".workspace-next-action button").click();
  const publication = advertiser.getByRole("dialog", { name: "협업 관리" });
  for (const label of ["유료 프로모션 표시", "더보기란 광고 표기", "링크 정상 동작"]) {
    await publication.getByRole("checkbox", { name: label }).check();
  }
  await publication.getByRole("button", { name: "확인 완료" }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("외부 지급 완료 보고");
  await advertiser.locator(".workspace-next-action button").click();
  const payment = advertiser.getByRole("dialog", { name: "협업 관리" });
  await payment.getByRole("textbox", { name: "지급액 (원, 선택)" }).fill("800000");
  await payment.getByRole("button", { name: "지급 완료 보고", exact: true }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("수령 확인");

  const creator = await browser.newPage({ viewport, isMobile, hasTouch });
  await creatorLogin(creator);
  await openChat(creator, "QA 공개 확인 · 지급 보고");
  await expect(creator.locator(".workspace-next-action")).toContainText("수령 확인");
  await creator.locator(".workspace-next-action button").click();
  await creator
    .getByRole("dialog", { name: "협업 관리" })
    .getByRole("button", { name: "수령 확인", exact: true })
    .click();
  await expect(creator.locator(".chat-main")).toContainText("이번 협업이 완료되었습니다");
  await advertiser.close();
  await creator.close();
});
