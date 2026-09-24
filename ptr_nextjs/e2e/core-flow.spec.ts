import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin, openChat } from "./qa";

test("advertiser discovers a channel and opens its proposal form", async ({ page }) => {
  await businessLogin(page);
  await page.getByRole("navigation", { name: "광고주 메뉴" }).getByRole("button", { name: "탐색" }).click();
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  await expect(page.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".market-item")).toHaveCount(4);
  await page.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".market-item").first().click();
  await expect(page.locator(".market-detail h3")).toHaveText("QA 라이프 채널");
  await expect(page.locator(".market-detail")).toContainText("확정가");
  await expect(page.locator(".market-detail")).toContainText("제안 상태:");
});

test("advertiser creates a campaign and sends a direct proposal", async ({ page }) => {
  await businessLogin(page);
  await page.goto("http://localhost:3200/?tab=requests");
  await page.getByRole("button", { name: "+ 새 의뢰" }).click();
  const form = page.getByRole("dialog", { name: "새 의뢰" });
  await form.getByRole("textbox", { name: "브랜드·제품" }).fill("QA E2E 브랜드");
  await form.getByRole("button", { name: "다음" }).click();
  await form.locator("#campaign-objective").click();
  await form.getByRole("option", { name: "브랜드·제품 인지도" }).click();
  await form.locator("#campaign-ppl-type").click();
  await form.getByRole("option", { name: "기획 PPL" }).click();
  await form.getByRole("radiogroup", { name: "희망 일정" }).getByRole("radio", { name: "협의" }).click();
  await form.getByRole("button", { name: "다음" }).click();
  await form.getByRole("spinbutton", { name: "최소 총예산" }).fill("700000");
  await form.getByRole("spinbutton", { name: "최대 총예산" }).fill("1500000");
  await form.getByRole("button", { name: "다음" }).click();
  await form.getByRole("textbox", { name: "산출물·필수 메시지" }).fill("QA 기획 PPL 영상 1건");
  await form.getByRole("button", { name: "매칭 요청 접수" }).click();
  await expect(page.locator(".console-main")).toContainText("캠페인을 공개했습니다");
  const campaignId = new URL(page.url()).searchParams.get("request");
  expect(campaignId).toBeTruthy();
  await page.goto(`http://localhost:3200/?tab=creators&campaign=${campaignId}`);
  const search = page.getByRole("search", { name: "검색 조건" });
  await search.getByPlaceholder("채널명").fill("QA 라이프 채널");
  await search.getByRole("button", { name: "검색" }).click();
  await page.getByRole("group", { name: "협업 가능 인플루언서 목록" }).locator(".market-item").first().click();
  await expect(page.getByRole("heading", { name: "이 인플루언서에게 제안하기" })).toBeVisible();
  await expect(page.locator("#discovery-propose-campaign")).toContainText("QA E2E 브랜드");
  await page.getByRole("checkbox", { name: "직접 입력" }).check();
  await page.getByRole("spinbutton", { name: "제안 보수 범위 최소" }).fill("800000");
  await page.getByRole("textbox", { name: "제안 메시지" }).fill("E2E 직접 제안 확인");
  await page.getByRole("button", { name: "제안하기", exact: true }).click();
  await expect(page.locator(".creator-market")).toContainText("인플루언서에게 직접 제안을 보냈습니다");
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

test("creator discovers an open campaign and inspects collaboration stages", async ({ page }) => {
  await creatorLogin(page);
  await page.goto("http://localhost:3100/?tab=market");
  await expect(page.locator(".creator-market")).toContainText("QA 공개 모집 · 지원 시작");
  await page.getByRole("navigation", { name: "인플루언서 메뉴" }).getByRole("button", { name: "채널" }).click();
  for (const tab of ["성과", "시청자", "영상"]) {
    await page.getByRole("tab", { name: tab }).click();
    await expect(page.locator(".channel-summary")).toContainText("QA 라이프 채널");
  }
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
  await advertiser.getByRole("button", { name: "메시지 보내기" }).click();
  await expect(advertiser.locator(".chat-main")).toContainText("E2E 협의 확인");

  const creator = await browser.newPage();
  await creatorLogin(creator);
  await openChat(creator, "QA 조건 협의 · 양측 승인");
  await expect(creator.locator(".chat-main")).toContainText("E2E 협의 확인");
  await creator.getByRole("textbox", { name: "메시지 입력" }).fill("E2E 조건 확인 완료");
  await creator.getByRole("button", { name: "메시지 보내기" }).click();
  await expect(creator.locator(".chat-main")).toContainText("E2E 조건 확인 완료");
  await expect(advertiser.locator(".chat-main")).toContainText("E2E 조건 확인 완료");
  await advertiser.close();
  await creator.close();
});

test("creator applies to a public campaign and advertiser sees the application", async ({ browser }) => {
  const creator = await browser.newPage();
  await creatorLogin(creator);
  await creator.goto("http://localhost:3100/?tab=market");
  await creator.getByRole("group", { name: "협업 기회 목록" }).locator(".market-item")
    .filter({ hasText: "QA 공개 모집 · 지원 시작" }).click();
  await expect(creator.getByRole("heading", { name: "이 캠페인에 지원하기" })).toBeVisible();
  await creator.getByRole("spinbutton", { name: "희망 보수 확정가" }).fill("800000");
  await creator.getByRole("textbox", { name: "콘텐츠 아이디어·조건" }).fill("E2E 제품 사용기");
  await creator.getByRole("textbox", { name: "가능 일정" }).fill("다음 달 협의");
  await creator.getByRole("button", { name: "지원하기", exact: true }).click();
  await expect(creator.locator(".creator-market")).toContainText("캠페인에 지원했습니다");

  const advertiser = await browser.newPage();
  await businessLogin(advertiser);
  await advertiser.goto("http://localhost:3200/?tab=requests");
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
  await expect(page.getByRole("dialog", { name: "제작물 검수" })).toContainText("QA 기획안");
  await page.getByRole("button", { name: "제작물 검수 닫기" }).click();

  await openChat(page, "QA 공개 확인 · 지급 보고");
  await expect(page.locator(".workspace-next-action")).toContainText("공개 확인");
  await page.locator(".workspace-next-action button").click();
  await expect(page.getByRole("dialog", { name: "공개 확인" })).toContainText("유료 프로모션 표시");
});

test("publication confirmation reaches settlement receipt", async ({ browser }) => {
  const advertiser = await browser.newPage();
  await businessLogin(advertiser);
  await openChat(advertiser, "QA 공개 확인 · 지급 보고");
  await advertiser.locator(".workspace-next-action button").click();
  const publication = advertiser.getByRole("dialog", { name: "공개 확인" });
  for (const label of ["유료 프로모션 표시", "더보기란 광고 표기", "링크 정상 동작"]) {
    await publication.getByRole("checkbox", { name: label }).check();
  }
  await publication.getByRole("button", { name: "확인 완료" }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("외부 지급 완료 보고");
  await advertiser.locator(".workspace-next-action button").click();
  const payment = advertiser.getByRole("dialog", { name: "외부 지급 완료 보고" });
  await payment.getByRole("textbox", { name: "지급액 (원, 선택)" }).fill("800000");
  await payment.getByRole("button", { name: "지급 완료 보고", exact: true }).click();
  await expect(advertiser.locator(".workspace-next-action")).toContainText("수령 확인");

  const creator = await browser.newPage();
  await creatorLogin(creator);
  await openChat(creator, "QA 공개 확인 · 지급 보고");
  await expect(creator.locator(".workspace-next-action")).toContainText("수령 확인");
  await creator.locator(".workspace-next-action button").click();
  await creator.getByRole("dialog", { name: "수령 확인" }).getByRole("button", { name: "수령 확인", exact: true }).click();
  await expect(creator.locator(".chat-main")).toContainText("이번 협업이 완료되었습니다");
  await advertiser.close();
  await creator.close();
});
