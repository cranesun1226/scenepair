import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("업무 홈은 공유 검색과 서버 고정, 단계별 기록과 복귀를 제공한다", async ({ page }) => {
  await businessLogin(page);
  const overview = page.locator(".chat-overview:visible");
  const search = page.getByRole("searchbox", { name: "상대·협업 찾기" });
  await expect(overview.getByRole("tab", { name: /^내 할 일/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await overview.getByRole("button", { name: "전체 협업 보기" }).click();
  await search.fill("QA 조건 협의 · 양측 승인");
  const card = overview
    .locator(".chat-overview-card")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" });
  await expect(card).toHaveCount(1);
  await card.getByRole("button", { name: /고정하기/ }).click();
  const panel = page.getByRole("region", { name: "채팅 목록" });
  const mobile = (page.viewportSize()?.width || 1440) <= 920;
  if (mobile) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await expect(panel.locator(".workspace-section").first()).toContainText(
    "QA 조건 협의 · 양측 승인",
  );
  await panel
    .locator(".workspace-room-row")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .getByRole("button", { name: /고정 해제/ })
    .click();
  if (mobile) await page.keyboard.press("Escape");
  await expect(card.getByRole("button", { name: /고정하기/ })).toBeVisible();
  await card.locator(".chat-overview-card-main").click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await page.goBack();
  await expect(search).toHaveValue("QA 조건 협의 · 양측 승인");
  await card.locator(".chat-overview-card-main").click();
  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  await expect(search).toHaveValue("QA 조건 협의 · 양측 승인");
});

test("인플루언서 전체 협업은 단계별 기록과 직접 링크를 유지한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "chat" });
  const overview = page.locator(".chat-overview:visible");
  await overview.getByRole("button", { name: "전체 협업 보기" }).click();
  await overview.getByRole("button", { name: "진행 전", exact: true }).click();
  await expect(overview).toContainText("QA 첫 대화 대기");
  await overview.getByRole("button", { name: "완료·종료", exact: true }).click();
  await expect(overview.locator(".chat-overview-stage").filter({ hasText: /^거절$/ })).toHaveCount(
    1,
  );
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
  await page.goto(`${creatorUrl}/?tab=workspace&thread=offer:${offers[0].id}`);
  await expect(page.locator(".chat-main-header")).toBeVisible();
  await page.getByRole("button", { name: "채팅 홈으로" }).click();
  await expect(overview.locator(".chat-overview-board")).toBeVisible();
});

test("광고주 채팅은 협업 단계와 서버 고정을 함께 보여준다", async ({ page }) => {
  await businessLogin(page);
  const mobile = (page.viewportSize()?.width || 1440) <= 920;
  if (mobile) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel).toContainText("진행 중");
  await expect(panel).toContainText("진행 전");
  await expect(panel).toContainText("완료·종료");
  await expect(panel).not.toContainText("내 차례");
  const titles = await panel.locator(".workspace-section-title").allTextContents();
  const index = (label: string) => titles.findIndex((title) => title.includes(label));
  expect(index("진행 중")).toBeLessThan(index("진행 전"));
  expect(index("진행 전")).toBeLessThan(index("완료·종료"));
  const before = panel.locator(".workspace-section").filter({ hasText: "진행 전" });
  await expect(before).toContainText("QA 첫 대화 대기");

  await panel.getByRole("searchbox", { name: "상대·협업 찾기" }).fill("QA 조건 협의 · 양측 승인");
  const collaboration = panel
    .locator(".workspace-room-row")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" });
  await expect(collaboration).toContainText("조건 협의");
  await expect(collaboration).toContainText("내 할 일");
  await collaboration.getByRole("button", { name: /고정하기/ }).click();
  await expect(panel.locator(".workspace-section").first()).toContainText("고정됨");
  await collaboration.locator(".workspace-room-item").click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await expect(page.locator(".chat-main")).toContainText("QA 협업을 시작합니다.");

  await page.goto(`${businessUrl}/?tab=workspace`);
  if (mobile) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await expect(panel.locator(".workspace-section").first()).toContainText(
    "QA 조건 협의 · 양측 승인",
  );
  await panel
    .locator(".workspace-section")
    .first()
    .locator(".workspace-room-row")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .getByRole("button", { name: /고정 해제/ })
    .click();
  await expect(collaboration.getByRole("button", { name: /고정하기/ })).toBeVisible();

  await panel.getByRole("searchbox", { name: "상대·협업 찾기" }).fill("QA 영상 공개 예정");
  const production = panel.locator(".workspace-room-row").filter({ hasText: "QA 영상 공개 예정" });
  await expect(production.locator(".workspace-dday")).toContainText(/기한.*D-\d+/);
});

test("인플루언서는 완료와 거절·철회·만료를 완료·종료에서 구분한다", async ({ page }) => {
  await creatorLogin(page);
  if ((page.viewportSize()?.width || 1440) <= 920)
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel).toContainText("진행 중");
  await expect(panel).toContainText("진행 전");
  const before = panel.locator(".workspace-section").filter({ hasText: "진행 전" });
  await expect(before).toContainText("QA 첫 대화 대기");
  const history = panel.locator(".workspace-history");
  await history.getByRole("button", { name: /완료·종료/ }).click();
  await expect(history).toContainText("완료");
  for (const result of ["거절", "제안 종료", "응답 기한 만료"]) {
    await expect(
      history
        .locator(".workspace-room-stage")
        .filter({ hasText: new RegExp(`^${result}$`) })
        .first(),
    ).toBeVisible();
  }
});

test("기존 브라우저 고정은 접근 가능한 제안만 서버로 이전한다", async ({ page }) => {
  await businessLogin(page);
  const offerId = await page.evaluate(async () => {
    const response = await fetch("/api/business/offers/");
    const data = (await response.json()) as { offers: { id: string }[] };
    return data.offers[0].id;
  });
  const thread = `offer:${offerId}`;
  const inaccessible = "offer:11111111-1111-1111-1111-111111111111";
  await page.evaluate(
    (ids) => localStorage.setItem("porturun:pinned-threads", JSON.stringify(ids)),
    [thread, inaccessible],
  );
  await page.reload();
  await expect
    .poll(() =>
      page.evaluate(async () => {
        const response = await fetch("/api/business/chat-pins/");
        const data = (await response.json()) as { pins: string[] };
        return data.pins;
      }),
    )
    .toEqual([thread]);
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("porturun:pinned-threads")))
    .toBeNull();
  if ((page.viewportSize()?.width || 1440) <= 920)
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "채팅 목록" }).locator(".workspace-section").first(),
  ).toContainText("고정됨");
  await page
    .getByRole("region", { name: "채팅 목록" })
    .locator(".workspace-section")
    .first()
    .getByRole("button", { name: /고정 해제/ })
    .click();
  await expect(page.getByRole("region", { name: "채팅 목록" })).not.toContainText("고정됨");
});
