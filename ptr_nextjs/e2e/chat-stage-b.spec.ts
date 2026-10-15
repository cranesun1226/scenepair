import { expect, test, type Page } from "@playwright/test";
import { businessLogin, creatorLogin, businessUrl, creatorUrl } from "./qa";
import type { Offer } from "../src/lib/matching-api";

async function roomFor(page: Page, side: "creator" | "business", label: string) {
  const root = side === "creator" ? creatorUrl : businessUrl;
  const prefix = side === "creator" ? "matching" : "business";
  const { offers } = (await (await page.request.get(`${root}/api/${prefix}/offers/`)).json()) as {
    offers: Offer[];
  };
  const offer = offers.find((item) => item.channel_title === label && item.status === "CONFIRMED");
  if (!offer) throw new Error("Synthetic room fixture missing");
  await page.goto(`${root}/?tab=workspace&thread=offer:${offer.id}`);
  await expect(page.getByRole("button", { name: "대화 검색", exact: true })).toBeVisible();
  return { root, prefix, offer };
}
async function csrf(page: Page, side: "creator" | "business") {
  const root = side === "creator" ? creatorUrl : businessUrl;
  const data = await (
    await page.request.get(`${root}/api/${side === "creator" ? "auth" : "business/auth"}/me/`)
  ).json();
  return data.csrf_token as string;
}
for (const side of ["creator", "business"] as const) {
  test(`B ${side} 정상 완료 후 대화·자료·인용·개인 보관과 복원`, async ({ page }) => {
    if (side === "creator") await creatorLogin(page);
    else await businessLogin(page);
    const { root, prefix, offer } = await roomFor(page, side, "QA 정산 완료 · 이력");
    await expect(page.getByText(/협업 완료 · 후속 대화 가능/)).toBeVisible();
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await expect(input).toBeEnabled();
    const marker = `후속 확인 ${side} ${test.info().project.name} ${test.info().repeatEachIndex}`;
    await input.fill(marker);
    await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
    await expect(input).toHaveValue("");
    await expect(page.locator(".room-bubble p", { hasText: marker })).toBeVisible();
    await expect(page.getByText("협업 완료 후 대화", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "대화 검색", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "대화 검색", exact: true });
    const mobile = (page.viewportSize()?.width || 1440) < 921;
    await expect(dialog).toHaveAttribute("aria-modal", String(mobile));
    await expect(page.locator(".chat-detail-panel[open]")).toHaveCount(1);
    if (!mobile) {
      await expect(input).toBeInViewport();
      await input.fill("검색 중에도 작성할 수 있는 메시지");
      await expect(dialog.getByLabel("대화 검색", { exact: true })).toBeVisible();
    }
    const draft = `검색 중 유지할 초안 ${side}`;
    await dialog.getByLabel("대화 검색", { exact: true }).fill(marker);
    await dialog.getByRole("button", { name: "대화 검색 닫기", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("저장하지 않은 변경사항이 있어요", { exact: true })).toHaveCount(0);
    await input.fill(draft);
    await page.getByRole("button", { name: "대화 검색", exact: true }).click();
    await dialog.getByLabel("대화 검색", { exact: true }).fill(marker);
    await dialog.getByRole("button", { name: "대화 검색 닫기", exact: true }).focus();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("저장하지 않은 변경사항이 있어요", { exact: true })).toHaveCount(0);
    await expect(input).toHaveValue(draft);
    await input.fill("");
    await page.getByRole("button", { name: "대화 검색", exact: true }).click();
    await dialog.getByLabel("대화 검색", { exact: true }).fill(marker);
    await dialog.getByRole("button", { name: "검색", exact: true }).click();
    await expect(dialog.getByText(marker, { exact: true })).toBeVisible();
    await dialog.getByRole("button", { name: "대화에서 보기", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    const bubble = page
      .locator(".room-bubble")
      .filter({ has: page.locator("p", { hasText: marker }) });
    await bubble.getByRole("button", { name: "답장", exact: true }).click();
    await expect(page.locator(".chat-reply-preview")).toContainText(marker);
    const correction = `인용 정정 확인 ${side} ${test.info().project.name} ${test.info().repeatEachIndex}`;
    await input.fill(correction);
    await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
    await expect(page.locator(".chat-reply-preview")).toHaveCount(0);
    const quote = page
      .locator(".room-bubble")
      .filter({ has: page.locator("p", { hasText: correction }) })
      .getByRole("button", { name: /에게 답장/ });
    await expect(quote).toBeVisible();
    await quote.click();
    await page.getByRole("button", { name: "자료", exact: true }).click();
    const materials = page.getByRole("dialog", { name: "자료", exact: true });
    const filesTab = materials.getByRole("tab", { name: "첨부 파일", exact: true });
    const linksTab = materials.getByRole("tab", { name: "링크", exact: true });
    await expect(filesTab).toHaveAttribute("aria-selected", "true");
    await filesTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(linksTab).toBeFocused();
    await expect(linksTab).toHaveAttribute("aria-selected", "true");
    await expect(materials.getByRole("tabpanel", { name: "링크", exact: true })).toBeVisible();
    await expect(materials.locator(".resource-link")).not.toHaveCount(0);
    await materials.getByRole("button", { name: "자료 닫기", exact: true }).focus();
    await page.keyboard.press("Escape");
    await expect(materials).toHaveCount(0);
    await page.getByRole("button", { name: "목록에서 보관", exact: true }).click();
    await expect(page.getByRole("button", { name: "목록에 복원", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "되돌리기", exact: true }).click();
    await expect(page.getByRole("button", { name: "목록에서 보관", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "목록에서 보관", exact: true }).click();
    await page.getByRole("button", { name: "채팅 홈으로", exact: true }).click();
    const home = page.locator(".chat-overview:visible");
    await expect(
      home.locator(".chat-overview-card").filter({ hasText: "QA 정산 완료 · 이력" }),
    ).toHaveCount(0);
    await home.getByRole("tab", { name: /^보관함/ }).click();
    await expect(home.getByRole("tab", { name: /보관함/ })).toBeVisible();
    await expect(
      home.locator(".chat-overview-card").filter({ hasText: "QA 정산 완료 · 이력" }),
    ).toHaveCount(1);
    const token = await csrf(page, side);
    const restored = await page.request.post(`${root}/api/${prefix}/chat-archive/`, {
      headers: { "X-CSRFToken": token },
      data: { thread: `offer:${offer.id}`, archived: false },
    });
    expect(restored.ok()).toBe(true);
    const state = await (
      await page.request.get(`${root}/api/${prefix}/offers/${offer.id}/room/`)
    ).json();
    expect(state.room.open).toBe(false);
    expect(state.room.actions).toEqual([]);
    expect(state.room.progress).toBe("SETTLED");
    expect(state.room.settlement.status).toBe("CONFIRMED");
  });
  test(`B ${side} 진행 중 개인 보관·자료 다운로드·검색 오류와 접근 캐시 초기화`, async ({
    page,
  }) => {
    if (side === "creator") await creatorLogin(page);
    else await businessLogin(page);
    await roomFor(page, side, "QA 가이드 전달 · 인플루언서 확인");
    await expect(page.getByRole("button", { name: "목록에서 보관", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "자료", exact: true }).click();
    const materials = page.getByRole("dialog", { name: "자료", exact: true });
    await expect(materials.getByRole("link", { name: "qa-guide.txt", exact: true })).toBeVisible();
    const href = await materials
      .getByRole("link", { name: "qa-guide.txt", exact: true })
      .getAttribute("href");
    expect((await page.request.get(new URL(href!, page.url()).href)).ok()).toBe(true);
    await page.keyboard.press("Escape");
    await page.route("**/chat-records/", (route) =>
      route.fulfill({
        status: 503,
        json: { error: "UNAVAILABLE", detail: "검색을 다시 시도해 주세요." },
      }),
    );
    await page.getByRole("button", { name: "대화 검색", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "대화 검색", exact: true });
    await dialog.getByRole("searchbox", { name: "대화 검색", exact: true }).fill("QA");
    await dialog.getByRole("button", { name: "검색", exact: true }).click();
    await expect(dialog.getByRole("alert")).toContainText("검색을 다시 시도");
    await page.unroute("**/chat-records/");
    await dialog.getByRole("button", { name: "다시 시도", exact: true }).click();
    await expect(dialog.locator(".chat-record-results li")).not.toHaveCount(0);
    await page.evaluate(() => window.dispatchEvent(new CustomEvent("porturun:access-reset")));
    await expect(page.locator(".chat-record-results")).toHaveCount(0);
    await expect(page.locator(".chat-reply-preview")).toHaveCount(0);
  });
}

test("B 자료 종류와 검색 결과에 맞는 빈 상태를 안내한다", async ({ page }) => {
  await creatorLogin(page);
  await roomFor(page, "creator", "QA 가이드 전달 · 인플루언서 확인");
  await page.route("**/chat-records/", (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } }),
  );
  await page.getByRole("button", { name: "자료", exact: true }).click();
  const materials = page.getByRole("dialog", { name: "자료", exact: true });
  await expect(materials.getByRole("heading", { name: "아직 첨부 파일이 없습니다" })).toBeVisible();
  await expect(
    materials.getByText("대화에 첨부한 파일을 여기에서 모아 볼 수 있어요."),
  ).toBeVisible();
  await materials.getByRole("tab", { name: "링크", exact: true }).click();
  await expect(
    materials.getByRole("heading", { name: "아직 공유한 링크가 없습니다" }),
  ).toBeVisible();
  await expect(
    materials.getByText("대화와 제출물에 공유한 링크를 여기에서 모아 볼 수 있어요."),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(materials).toHaveCount(0);
  await page.getByRole("button", { name: "대화 검색", exact: true }).click();
  const search = page.getByRole("dialog", { name: "대화 검색", exact: true });
  await search.getByRole("searchbox", { name: "대화 검색" }).fill("없는 검색어");
  await search.getByRole("button", { name: "검색", exact: true }).click();
  await expect(search.getByRole("heading", { name: "검색 결과가 없습니다" })).toBeVisible();
  await expect(search.getByText("검색어를 짧게 입력하거나 다른 단어로 찾아보세요.")).toBeVisible();
});

test("B 지연 폴링 이후에도 검색 원문 구간 유지", async ({ page }) => {
  await creatorLogin(page);
  const { root, prefix, offer } = await roomFor(page, "creator", "QA 정산 완료 · 이력");
  const endpoint = `${root}/api/${prefix}/offers/${offer.id}/room/`;
  const token = await csrf(page, "creator");
  expect(
    (
      await page.request.post(endpoint + "messages/", {
        headers: { "X-CSRFToken": token },
        data: { text: "폴링 회귀 마지막 메시지", client_key: `poll-${Date.now()}` },
      })
    ).ok(),
  ).toBe(true);
  const original = (await (await page.request.get(endpoint)).json()).room;
  const target = original.messages.find(
    (message: { kind: string; text: string }) =>
      message.kind === "TEXT" && message.text.includes("QA"),
  );
  expect(target).toBeTruthy();
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let delayed = false;
  await page.route(`${endpoint}**`, async (route) => {
    if (
      route.request().method() !== "GET" ||
      new URL(route.request().url()).pathname !== new URL(endpoint).pathname
    )
      return route.continue();
    const params = new URL(route.request().url()).searchParams;
    if (params.has("after")) {
      delayed = true;
      await held;
      return route.fulfill({ json: { room: { ...original, messages: [], has_newer: false } } });
    }
    return route.fulfill({
      json: { room: { ...original, messages: original.messages.slice(-1), has_more: true } },
    });
  });
  await page.reload();
  await expect(page.getByRole("button", { name: "대화 검색", exact: true })).toBeVisible();
  await expect.poll(() => delayed).toBe(true);
  await expect(page.locator(`[data-message-id="${target.id}"]`)).toHaveCount(0);
  await page.getByRole("button", { name: "대화 검색", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "대화 검색", exact: true });
  await dialog.getByRole("searchbox", { name: "대화 검색", exact: true }).fill(target.text);
  await dialog.getByRole("button", { name: "검색", exact: true }).click();
  await dialog.getByRole("button", { name: "대화에서 보기", exact: true }).click();
  await expect(page.locator(`[data-message-id="${target.id}"]`)).toBeVisible();
  await expect(page.getByRole("button", { name: "새 메시지", exact: true })).toHaveCount(0);
  const response = page.waitForResponse(
    (res) => res.url().startsWith(endpoint) && new URL(res.url()).searchParams.has("after"),
  );
  release();
  await response;
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
      }),
  );
  await expect(page.locator(`[data-message-id="${target.id}"]`)).toBeVisible();
  await expect(page.getByRole("button", { name: "새 메시지", exact: true })).toHaveCount(0);
});

test("B 지연 폴링은 확정한 보관 상태를 되돌리지 않는다", async ({ page }) => {
  await creatorLogin(page);
  const { root, prefix, offer } = await roomFor(page, "creator", "QA 정산 완료 · 이력");
  const endpoint = `${root}/api/${prefix}/offers/${offer.id}/room/`;
  const original = (await (await page.request.get(endpoint)).json()).room;
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  let delayed = false;
  await page.route(`${endpoint}**`, async (route) => {
    if (
      route.request().method() !== "GET" ||
      new URL(route.request().url()).pathname !== new URL(endpoint).pathname
    )
      return route.continue();
    if (new URL(route.request().url()).searchParams.has("after")) {
      delayed = true;
      await held;
      return route.fulfill({ json: { room: { ...original, messages: [], has_newer: false } } });
    }
    return route.fulfill({ json: { room: original } });
  });
  await page.reload();
  await expect.poll(() => delayed).toBe(true);
  await page.getByRole("button", { name: "목록에서 보관", exact: true }).click();
  await expect(page.getByRole("button", { name: "목록에 복원", exact: true })).toBeVisible();
  const response = page.waitForResponse(
    (res) => res.url().startsWith(endpoint) && new URL(res.url()).searchParams.has("after"),
  );
  release();
  await response;
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(page.getByRole("button", { name: "목록에 복원", exact: true })).toBeVisible();
  await page.unroute(`${endpoint}**`);
  await page.getByRole("button", { name: "목록에 복원", exact: true }).click();
  await expect(page.getByRole("button", { name: "목록에서 보관", exact: true })).toBeVisible();
  expect((await (await page.request.get(endpoint)).json()).room.archived).toBe(false);
});
