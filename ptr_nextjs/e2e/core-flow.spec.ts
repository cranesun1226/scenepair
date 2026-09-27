import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat, showCompanyCampaigns } from "./qa";

test("advertiser compares PPL rows and follows the YouTube link", async ({ page }) => {
  await businessLogin(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명 검색").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  const rows = page.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".discovery-row");
  await expect(rows).toHaveCount(4);
  const row = rows.first();
  await expect(row).toContainText("브랜디드 PPL");
  await expect(row).toContainText("참고 CPV");
  await expect(row.getByRole("link", { name: /QA 라이프 채널/ })).toHaveAttribute("href", /youtube\.com\/channel\//);
  await expect(row.getByRole("link", { name: /QA 라이프 채널/ })).toHaveAttribute("target", "_blank");
  await expect(row.getByRole("button", { name: "채팅하기" })).toBeVisible();
  await expect(page.locator(".market-detail")).toHaveCount(0);
  const channelId = (await row.getAttribute("data-market-key"))!.split(":")[0];
  await page.goto(`${businessUrl}/?tab=creators&creator=${channelId}:PLANNED`);
  await expect(page.locator(".discovery-row").first()).toContainText("QA 라이프 채널");
});

test("advertiser creates a campaign and sends a direct proposal", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=requests`);
  await page.getByRole("button", { name: "+ 새 의뢰" }).click();
  const form = page.getByRole("dialog", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("QA E2E 브랜드");
  await form.getByRole("button", { name: /2\. 목표/ }).click();
  await form.locator("#campaign-objective").click();
  await form.getByRole("option", { name: "브랜드·제품 인지도" }).click();
  await form.locator("#campaign-ppl-type").click();
  await form.getByRole("option", { name: "기획 PPL" }).click();
  await form.getByRole("radiogroup", { name: "희망 일정" }).getByRole("radio", { name: "협의" }).click();
  await form.getByRole("button", { name: /3\. 예산/ }).click();
  await form.getByLabel("최소 총예산 (원)", { exact: true }).fill("700000");
  await form.getByLabel("최대 총예산 (원)", { exact: true }).fill("1500000");
  await form.getByRole("button", { name: /4\. 산출물/ }).click();
  await form.getByRole("textbox", { name: "산출물·필수 메시지" }).fill("QA 기획 PPL 영상 1건");
  await form.getByRole("button", { name: "공개 전 확인", exact: true }).click();
  await form.getByRole("button", { name: "캠페인 공개", exact: true }).click();
  await expect(page.locator(".console-main")).toContainText("캠페인을 공개했습니다");
  const campaignId = new URL(page.url()).searchParams.get("request");
  expect(campaignId).toBeTruthy();
  await page.goto(`${businessUrl}/?tab=creators&campaign=${campaignId}`);
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명 검색").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  await page.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".discovery-row").filter({ hasText: "QA 라이프 채널" }).filter({ hasText: "기획 PPL" }).getByRole("button", { name: "채팅하기" }).click();
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("E2E 직접 문의 확인");
  await page.getByRole("button", { name: "메시지 보내기" }).click();
  await page.getByRole("button", { name: "협업 조건 정리" }).click();
  const proposal = page.getByRole("dialog", { name: "협업 관리" });
  await expect(proposal.locator(".campaign-picker")).toContainText("캠페인 선택");
  await proposal.locator(".campaign-picker > button").click();
  await page.getByRole("dialog", { name: "제안 캠페인 선택" }).getByRole("button", { name: /QA E2E 브랜드/ }).click();
  await expect(proposal.locator(".campaign-picker")).toContainText("QA E2E 브랜드");
  await proposal.getByRole("spinbutton", { name: "제안 보수 범위 최소" }).fill("800000");
  await proposal.getByRole("textbox", { name: "제안 내용" }).fill("E2E 직접 제안 확인");
  await proposal.getByRole("button", { name: "제안 보내기" }).click();
  await expect(page).toHaveURL(/thread=offer/);
  await expect(page.locator(".chat-main")).toContainText("E2E 직접 문의 확인");
  const offerThread = new URL(page.url()).searchParams.get("thread");
  await page.goto(`${businessUrl}/?tab=creators&q=QA+라이프+채널&ppl=PLANNED`);
  await page.locator(".discovery-row").getByRole("button", { name: "대화 이어가기" }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("thread")).toBe(offerThread);
  await expect(page.locator(".chat-main")).toContainText("E2E 직접 문의 확인");
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&q=QA+E2E+브랜드`);
  await expect(page.locator(".discovery-row")).toContainText("QA E2E 브랜드");
  // A general inquiry remains the entry to this offer on both consoles.
  // Close this test's proposal so later tests can start another general inquiry.
  await page.goto(`${creatorUrl}/?tab=workspace&thread=${offerThread}`);
  await page.getByRole("button", { name: "제안·조건 보기" }).click();
  await page.getByRole("dialog", { name: "협업 관리" }).getByRole("button", { name: "거절", exact: true }).click();
  await expect(page.locator(".chat-main")).toContainText("거절");
});

test("advertiser reviews campaigns, negotiation, production and settlement", async ({ page }) => {
  await businessLogin(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "광고" }).click();
  await page.getByRole("tab", { name: "내 의뢰" }).click();
  await expect(page.getByRole("region", { name: "내 의뢰" })).toContainText("QA 광고주 초안 · 편집");
  await page.getByRole("region", { name: "내 의뢰" }).getByRole("button", { name: /QA 공개 모집 · 지원 시작/ }).click();
  await expect(page.getByRole("region", { name: "내 의뢰" })).toContainText("직접 거래");

  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "채팅" }).click();
  for (const title of [
    "QA 인플루언서 지원 · 광고주 검토",
    "QA 조건 협의 · 양측 승인",
    "QA 기획안 제출 · 광고주 검수",
    "QA 공개 확인 · 지급 보고",
    "QA 정산 완료 · 이력",
  ]) {
    await openChat(page, title);
    await expect(page.locator(".chat-main")).toContainText("QA 라이프 채널");
  }
});

test("chat start card replaces the empty conversation prompt", async ({ page }) => {
  await businessLogin(page);
  await page.route(/\/api\/business\/offers\/[^/]+\/room\/$/, async route => {
    try {
      const response = await route.fetch();
      const payload = await response.json();
      payload.room.messages = [];
      payload.room.last_id = 0;
      payload.room.has_more = false;
      await route.fulfill({ response, json: payload });
    } catch (error) {
      // 탭 전환 중 취소된 이전 방 요청은 응답 객체가 폐기될 수 있다.
      if (!(error instanceof Error) || !error.message.includes("Response has been disposed")) throw error;
      await route.continue().catch(() => {});
    }
  });
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "채팅" }).click();
  await openChat(page, "QA 인플루언서 지원 · 광고주 검토");

  await expect(page.locator(".chat-offer-summary")).toBeVisible();
  await expect(page.getByText("여기서 대화를 시작하세요")).toHaveCount(0);
  await page.unrouteAll({ behavior: "wait" });
});

test("chat next action doesn't repeat its button label", async ({ page }) => {
  await creatorLogin(page);
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "채팅" }).click();
  await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");

  const nextAction = page.locator(".workspace-next-action");
  await expect(nextAction.getByText("다음 할 일", { exact: true })).toBeVisible();
  await expect(nextAction.locator("strong")).toHaveCount(0);
  await expect(nextAction.getByRole("button", { name: "제안 응답" })).toBeVisible();
});

test("creator discovers an advertiser and inspects collaboration stages", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  const campaigns = await showCompanyCampaigns(page, "QA 승인 광고주");
  await expect(campaigns).toContainText("QA 공개 모집 · 지원 시작");
  await expect(campaigns.getByRole("link").first()).toHaveAttribute("target", "_blank");
  await page.getByRole("group", { name: "탐색 보기" }).getByRole("button", { name: "광고주", exact: true }).click();
  const company = page.locator(".company-row").filter({ hasText: "QA 승인 광고주" });
  const companyId = await company.getAttribute("data-market-key");
  await page.goto(`${creatorUrl}/?tab=market&opportunity=company:${companyId}`);
  await expect(page.locator(".company-row")).toContainText("QA 승인 광고주");
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "채널" }).click();
  for (const tab of ["성과", "시청자", "협업 설정"]) {
    await page.getByRole("tab", { name: tab }).click();
    await expect(page.locator(".channel-summary")).toContainText("QA 라이프 채널");
  }
  await page.getByRole("tab", { name: "성과" }).click();
  await page.getByRole("button", { name: "공개 영상 목록" }).click();
  await expect(page.getByRole("heading", { name: "공개 영상 목록" })).toBeVisible();
  await expect(page.getByRole("button", { name: "← 성과로 돌아가기" })).toBeVisible();
  await page.getByRole("button", { name: "← 성과로 돌아가기" }).click();
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "채팅" }).click();
  for (const title of [
    "QA 광고주 직접 제안 · 인플루언서 응답",
    "QA 가이드 전달 · 인플루언서 확인",
    "QA 초안 수정 · 의견 반영",
    "QA 정산 완료 · 이력",
  ]) {
    await openChat(page, title);
    await expect(page.locator(".chat-main")).toContainText(title);
  }
});

test("creator channel legacy links and period context survive detail navigation", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel&channelTab=videos&period=90`);
  await expect(page.getByRole("heading", { name: "공개 영상 목록" })).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "분석 기간" })).toHaveCount(0);
  await page.getByRole("button", { name: "← 성과로 돌아가기" }).click();
  await expect(page.getByRole("radio", { name: "90일" })).toHaveAttribute("aria-checked", "true");

  await page.goto(`${creatorUrl}/?tab=channel&channelTab=manage`);
  await expect(page.getByRole("dialog", { name: "채널 관리" })).toBeVisible();
  await page.getByRole("dialog", { name: "채널 관리" }).getByRole("button", { name: "닫기" }).click();
  await expect(page.getByRole("tab", { name: "성과" })).toHaveAttribute("aria-selected", "true");

  await page.getByRole("tab", { name: "협업 설정" }).click();
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "탐색" }).click();
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "채널" }).click();
  await expect(page.getByRole("tab", { name: "성과" })).toHaveAttribute("aria-selected", "true");
});

test("creator starts a company inquiry and shares terms in chat", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company`);
  const company = page.locator(".company-row").filter({ hasText: "QA 승인 광고주" });
  await expect(company.getByRole("link", { name: /QA 승인 광고주/ })).toHaveAttribute("href", /example\.test/);
  await expect(company.getByRole("button", { name: /공개 캠페인/ })).toBeVisible();
  await company.getByRole("button", { name: "채팅하기" }).click();
  await page.getByRole("textbox", { name: "메시지 입력" }).fill("QA 새로운 협업 문의");
  await page.getByRole("button", { name: "메시지 보내기" }).click();
  await page.getByRole("button", { name: "협업 조건 정리" }).click();
  const pitch = page.getByRole("dialog", { name: "협업 관리" });
  await pitch.locator("#inquiry-terms-ppl").click();
  await pitch.getByRole("option", { name: "기획 PPL" }).click();
  await pitch.getByRole("spinbutton", { name: "희망 보수 확정가" }).fill("800000");
  await pitch.getByRole("textbox", { name: "콘텐츠 아이디어·조건" }).fill("QA 역제안 검증");
  await pitch.getByRole("textbox", { name: "가능 일정" }).fill("다음 달 협의");
  await pitch.getByRole("button", { name: "조건 전달하고 협업 시작" }).click();
  await expect(page).toHaveURL(/thread=offer/);
  await expect(page.locator(".chat-main")).toContainText("QA 새로운 협업 문의");
});

test("advertiser website changes wait for review before the directory link changes", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=info`);
  await page.getByRole("button", { name: "정보 수정", exact: true }).click();
  await page.getByRole("textbox", { name: "광고주 사이트", exact: true }).fill("https://example.test/updated");
  await page.getByRole("button", { name: "변경 저장", exact: true }).click();
  await expect(page.locator(".console-main")).toContainText("새 사이트 주소는 운영진 확인 후 탐색 목록에 반영됩니다");
  await expect(page.locator(".console-main")).toContainText("현재 공개 주소: https://example.test/qa");
  await expect(page.locator(".console-main")).toContainText("변경 검토 중: https://example.test/updated");
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market&view=company`);
  const company = page.getByRole("group", { name: "광고주 목록" }).locator(".discovery-row")
    .filter({ hasText: "QA 승인 광고주" });
  await expect(company.getByRole("link", { name: /QA 승인 광고주/ })).toHaveAttribute("href", "https://example.test/qa");
});

test("pending advertiser and empty creator see their gates", async ({ browser }) => {
  const business = await browser.newPage();
  await businessLogin(business, "qa-local-business-pending");
  await expect(business.getByRole("heading", { name: "신청이 잘 접수됐어요" })).toBeVisible();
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

test("chat composer handles a maximum-length multiline message without footer controls", async ({ page }) => {
  await businessLogin(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "채팅" }).click();
  await openChat(page, "QA 조건 협의 · 양측 승인");

  const dock = page.locator(".chat-composer-dock");
  await expect(dock.locator(".chat-composer-footer")).toHaveCount(0);
  await expect(dock.getByText("자주 쓰는 문구")).toHaveCount(0);
  await expect(dock.getByText("제작물·진행 기록", { exact: true })).toHaveCount(0);

  const messageInput = page.getByRole("textbox", { name: "메시지 입력" });
  const longMessage = Array.from({ length: 100 }, (_, index) => `문단 ${index + 1}: 일정과 조건을 상세히 기록하고 줄바꿈과 긴 입력을 확인합니다.`).join("\n").slice(0, 3000);
  await messageInput.fill(longMessage);
  await expect(messageInput).toHaveValue(longMessage);
  await expect(messageInput).toHaveAttribute("maxlength", "3000");

  const layout = await page.evaluate(() => {
    const textarea = document.querySelector<HTMLTextAreaElement>('.chat-composer-dock textarea[aria-label="메시지 입력"]')!;
    const dock = document.querySelector(".chat-composer-dock")!;
    const dockRect = dock.getBoundingClientRect();
    const composer = document.querySelector(".chat-room .room-composer")!;
    const textareaRect = textarea.getBoundingClientRect();
    const sendRect = document.querySelector<HTMLButtonElement>('.chat-composer-dock button[aria-label="메시지 보내기"]')!.getBoundingClientRect();
    return {
      textareaHeight: textareaRect.height,
      textareaScrollHeight: textarea.scrollHeight,
      textareaOutline: getComputedStyle(textarea).outlineStyle,
      composerBorderColor: getComputedStyle(composer).borderTopColor,
      dockBorderTopWidth: getComputedStyle(dock).borderTopWidth,
      inputAndSendSeparated: textareaRect.right < sendRect.left,
      sendVisible: sendRect.width > 0 && sendRect.left >= dockRect.left && sendRect.right <= dockRect.right,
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
  await expect.poll(() => sentMessage.evaluate(element => element.textContent)).toBe(longMessage);
});

test("creator applies to a public campaign and advertiser sees the application", async ({ browser }) => {
  const creator = await browser.newPage();
  await creatorLogin(creator);
  await creator.goto(`${creatorUrl}/?tab=market`);
  const campaigns = await showCompanyCampaigns(creator, "QA 승인 광고주");
  await campaigns.locator(".campaign-row").filter({ hasText: "QA 공개 모집 · 지원 시작" })
    .getByRole("button", { name: "채팅하기" }).click();
  await creator.getByRole("textbox", { name: "메시지 입력" }).fill("E2E 캠페인 문의");
  await creator.getByRole("button", { name: "메시지 보내기" }).click();
  await creator.getByRole("button", { name: "협업 조건 정리" }).click();
  const application = creator.getByRole("dialog", { name: "협업 관리" });
  await application.getByRole("spinbutton", { name: "희망 보수 확정가" }).fill("800000");
  await application.getByRole("textbox", { name: "콘텐츠 아이디어·조건" }).fill("E2E 제품 사용기");
  await application.getByRole("textbox", { name: "가능 일정" }).fill("다음 달 협의");
  await application.getByRole("button", { name: "조건 전달하고 협업 시작" }).click();
  await expect(creator).toHaveURL(/thread=offer/);
  await expect(creator.locator(".chat-main")).toContainText("E2E 캠페인 문의");

  const advertiser = await browser.newPage();
  await businessLogin(advertiser);
  await advertiser.goto(`${businessUrl}/?tab=requests`);
  await advertiser.locator(".creator-market").getByRole("button", { name: /QA 공개 모집 · 지원 시작/ }).click();
  await expect(advertiser.locator(".request-applicants")).toContainText("QA 라이프 채널");
  await creator.close();
  await advertiser.close();
});

test("production review and publication checks open the correct work panels", async ({ page }) => {
  await businessLogin(page);
  await openChat(page, "QA 기획안 제출 · 광고주 검수");
  await expect(page.locator(".workspace-next-action")).toContainText("기획안 검수");
  await page.locator(".workspace-next-action button").click();
  await expect(page.getByRole("dialog", { name: "협업 관리" })).toContainText("QA 기획안");
  await page.getByRole("button", { name: "협업 관리 닫기" }).click();

  await openChat(page, "QA 공개 확인 · 지급 보고");
  await expect(page.locator(".workspace-next-action")).toContainText("공개 확인");
  await page.locator(".workspace-next-action button").click();
  await expect(page.getByRole("dialog", { name: "협업 관리" })).toContainText("유료 프로모션 표시");
});

test("publication confirmation reaches settlement receipt", async ({ browser }) => {
  const advertiser = await browser.newPage();
  await businessLogin(advertiser);
  await openChat(advertiser, "QA 공개 확인 · 지급 보고");
  await advertiser.locator(".workspace-next-action button").click();
  const publication = advertiser.getByRole("dialog", { name: "협업 관리" });
  for (const label of ["유료 프로모션 표시", "더보기란 광고 표기", "링크 정상 동작"]) {
    await publication.getByRole("checkbox", { name: label }).check();
  }
  await publication.getByRole("button", { name: "확인 완료" }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("외부 지급 완료 보고");
  await publication.getByRole("button", { name: "외부 지급 완료 보고", exact: true }).click();
  const payment = advertiser.getByRole("dialog", { name: "협업 관리" });
  await payment.getByRole("textbox", { name: "지급액 (원, 선택)" }).fill("800000");
  await payment.getByRole("button", { name: "지급 완료 보고", exact: true }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("수령 확인");

  const creator = await browser.newPage();
  await creatorLogin(creator);
  await openChat(creator, "QA 공개 확인 · 지급 보고");
  await expect(creator.locator(".workspace-next-action")).toContainText("수령 확인");
  await creator.locator(".workspace-next-action button").click();
  await creator.getByRole("dialog", { name: "협업 관리" }).getByRole("button", { name: "수령 확인", exact: true }).click();
  await expect(creator.locator(".chat-main")).toContainText("이번 협업이 완료되었습니다");
  await advertiser.close();
  await creator.close();
});
