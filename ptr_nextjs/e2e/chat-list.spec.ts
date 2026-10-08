import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("협업 현황 보드는 왼쪽 검색·고정·상세 이동을 제공한다", async ({ page }) => {
  // 앞선 브라우저 검사가 실제 읽음 상태를 바꿔도 필터 자체는 같은 자료로 확인한다.
  await page.route("**/api/business/workspace/**", async (route) => {
    const url = new URL(route.request().url());
    url.searchParams.delete("unread");
    const response = await route.fetch({ url: url.href });
    const data = await response.json();
    for (const group of Object.values(data.groups || {}) as { items: { unread: number }[] }[]) {
      group.items = group.items.map((item) => ({ ...item, unread: 1 }));
    }
    await route.fulfill({ response, json: data });
  });
  await businessLogin(page);
  const overview = page.locator(".chat-overview");
  const overviewSearch = overview.getByRole("searchbox", { name: "협업 현황 검색" });
  await expect(overviewSearch).toBeVisible();
  await expect(overview.getByRole("tab", { name: "전체 대화" })).toHaveCount(0);
  await expect(overview.locator(".chat-overview-column")).toHaveCount(3);
  const positions = await overview.evaluate((node) => ({
    search: node.querySelector(".chat-overview-search")!.getBoundingClientRect().left,
    board: node.querySelector(".chat-overview-board")!.getBoundingClientRect().left,
  }));
  expect(Math.abs(positions.search - positions.board)).toBeLessThanOrEqual(1);
  await expect(overview.locator(".chat-overview-column").nth(0)).toContainText("진행 전");
  await expect(overview.locator(".chat-overview-column").nth(1)).toContainText("진행 중");
  await expect(overview.locator(".chat-overview-column").nth(2)).toContainText("완료·종료");
  const active = overview.locator(".chat-overview-column").nth(1);
  await expect(overview.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
  const count = active.locator("h2 > span");
  await expect(count).toHaveText(/^\d+$/);
  const activeCount = Number(await count.textContent());
  await expect(active.locator(".chat-overview-card")).toHaveCount(Math.min(activeCount, 10));
  if (activeCount > 10) {
    await active.getByRole("button", { name: /더 보기/ }).click();
    await expect(active.locator(".chat-overview-card")).toHaveCount(Math.min(activeCount, 20));
  }
  await overview.getByRole("button", { name: "내 할 일", exact: true }).click();
  await expect(overview.locator(".chat-overview-card:visible").first()).toContainText("내 할 일");
  await overview.getByRole("button", { name: "내 할 일", exact: true }).click();
  await overview.getByRole("button", { name: "읽지 않음", exact: true }).click();
  await expect(overview.locator(".chat-overview-card:visible").first()).toContainText("읽지 않음");
  await overview.getByRole("button", { name: "읽지 않음", exact: true }).click();

  await overviewSearch.fill("QA 조건 협의 · 양측 승인");
  const card = overview
    .locator(".chat-overview-card")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" });
  await expect(card).toContainText("진행 전");
  await card.getByRole("button", { name: /고정하기/ }).click();
  const panel = page.getByRole("region", { name: "채팅 목록" });
  await expect(panel.locator(".workspace-section").first()).toContainText(
    "QA 조건 협의 · 양측 승인",
  );
  await panel
    .locator(".workspace-room-row")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" })
    .getByRole("button", { name: /고정 해제/ })
    .click();
  await expect(card.getByRole("button", { name: /고정하기/ })).toBeVisible();

  await card.locator(".chat-overview-card-main").click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await page.goBack();
  await expect(overviewSearch).toHaveValue("QA 조건 협의 · 양측 승인");
  await expect(page).not.toHaveURL(/thread=/);

  await card.locator(".chat-overview-card-main").click();
  await page.getByRole("button", { name: "협업 현황으로" }).click();
  await expect(overviewSearch).toBeVisible();
  await overview.locator(".chat-overview-card-main").first().click();
  await page
    .getByRole("navigation", { name: "광고주 메뉴" })
    .getByRole("button", { name: "채팅" })
    .click();
  await expect(overviewSearch).toBeVisible();
  await expect(page).not.toHaveURL(/thread=/);

  await page.goto(`${businessUrl}/?tab=workspace&chatView=list`);
  await expect(overviewSearch).toBeVisible();
  await expect(overview.locator(".chat-overview-board")).toBeVisible();
  await expect(page).not.toHaveURL(/chatView=/);
});

test("인플루언서 보드는 단계와 직접 링크를 유지한다", async ({ page }) => {
  await creatorLogin(page, undefined, { landing: "chat" });
  const overview = page.locator(".chat-overview");
  await expect(overview.locator("#board-section-before")).toContainText("QA 첫 대화 대기");
  await expect(overview.locator("#board-section-history")).toContainText("완료");
  await expect(
    overview.locator("#board-section-history .chat-overview-stage").filter({ hasText: /^거절$/ }),
  ).toHaveCount(1);
  const thread = await page.evaluate(async () => {
    const response = await fetch("/api/matching/offers/");
    const data = (await response.json()) as { offers: { id: string }[] };
    return `offer:${data.offers[0].id}`;
  });
  await page.goto(`${creatorUrl}/?tab=workspace&thread=${encodeURIComponent(thread)}`);
  await expect(page.locator(".chat-main-header")).toBeVisible();
  await page.getByRole("button", { name: "협업 현황으로" }).click();
  await expect(overview.locator(".chat-overview-board")).toBeVisible();
});

test("광고주 채팅은 협업 단계와 서버 고정을 함께 보여준다", async ({ page }) => {
  await businessLogin(page);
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

  await panel.getByRole("searchbox", { name: "채팅 검색" }).fill("QA 조건 협의 · 양측 승인");
  const collaboration = panel
    .locator(".workspace-room-row")
    .filter({ hasText: "QA 조건 협의 · 양측 승인" });
  await expect(collaboration).toContainText("진행 전");
  await expect(collaboration).toContainText("내 할 일");
  await collaboration.getByRole("button", { name: /고정하기/ }).click();
  await expect(panel.locator(".workspace-section").first()).toContainText("고정됨");
  await collaboration.locator(".workspace-room-item").click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await expect(page.locator(".chat-main")).toContainText("QA 협업을 시작합니다.");

  await page.goto(`${businessUrl}/?tab=workspace`);
  await expect(panel.locator(".workspace-section").first()).toContainText(
    "QA 조건 협의 · 양측 승인",
  );
  await panel
    .locator(".workspace-section")
    .first()
    .getByRole("button", { name: /고정 해제/ })
    .click();
  await expect(panel).not.toContainText("고정됨");

  await panel.getByRole("searchbox", { name: "채팅 검색" }).fill("QA 영상 공개 예정");
  const production = panel.locator(".workspace-room-row").filter({ hasText: "QA 영상 공개 예정" });
  await expect(production.locator(".workspace-dday")).toContainText(/^D-\d+$/);
});

test("인플루언서는 완료와 거절·철회·만료를 완료·종료에서 구분한다", async ({ page }) => {
  await creatorLogin(page);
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
  await expect(
    page.getByRole("region", { name: "채팅 목록" }).locator(".workspace-section").first(),
  ).toContainText("고정됨");
});
