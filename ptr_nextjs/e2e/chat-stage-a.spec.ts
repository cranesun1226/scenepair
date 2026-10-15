import { expect, test, type Page } from "@playwright/test";
import type { Offer } from "../src/lib/matching-api";
import {
  businessLogin,
  businessUrl,
  creatorLogin,
  creatorUrl,
  showCreatorChat,
  openChat,
} from "./qa";

test("A 브라우저 뒤로 가기로 채팅 홈에 돌아와도 초안을 보존한다", async ({ page }) => {
  await creatorLogin(page);
  await showCreatorChat(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
  await input.fill("뒤로 가기 보존 초안");
  await page.goBack();
  await expect(page.locator(".chat-overview:visible")).toBeVisible();
  await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  await expect(input).toHaveValue("뒤로 가기 보존 초안");
});

test("A 이전 서버 응답은 전체 협업으로 표시하고 지원하지 않는 업무 탭을 숨긴다", async ({
  page,
}) => {
  let requests = 0;
  await page.route("**/workspace/?**", async (route) => {
    requests++;
    const url = new URL(route.request().url());
    for (const key of ["attention", "attention_counts", "queue"]) url.searchParams.delete(key);
    const response = await route.fetch({ url: url.href });
    const payload = await response.json();
    delete payload.attention_counts;
    await route.fulfill({ response, json: payload });
  });
  await businessLogin(page);
  const home = page.locator(".chat-overview:visible");
  await expect(
    home.getByText("업무별 분류를 아직 사용할 수 없어 전체 협업을 표시합니다."),
  ).toBeVisible();
  await expect(home.getByRole("tablist", { name: "협업 업무" })).toHaveCount(0);
  await expect(home.getByRole("heading", { name: /^전체 협업/ })).toBeVisible();
  await expect(home.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
  await expect(
    home.locator(".chat-overview-card").filter({ hasText: "QA 정산 완료" }),
  ).toBeVisible();
  await page.getByRole("searchbox", { name: "상대·협업 찾기" }).first().fill("QA");
  await expect(home.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
  await expect(home.getByRole("tablist", { name: "협업 업무" })).toHaveCount(0);
  expect(requests).toBeLessThan(12);
});

test("A 초기화 뒤 늦은 첨부 응답은 이전 초안을 복원하지 않는다", async ({ page }) => {
  await creatorLogin(page);
  await openSeedRoom(page, "creator");
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let uploaded = false;
  let completed = false;
  await page.route("**/offers/*/room/files/", async (route) => {
    const response = await route.fetch();
    uploaded = true;
    await gate;
    await route.fulfill({ response });
    completed = true;
  });
  await page.locator(".chat-composer-dock input[type=file]").setInputFiles({
    name: "late.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("synthetic QA attachment"),
  });
  try {
    await expect.poll(() => uploaded).toBe(true);
    await page.evaluate(() => window.dispatchEvent(new CustomEvent("porturun:access-reset")));
  } finally {
    release();
  }
  await expect.poll(() => completed).toBe(true);
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(page.locator(".composer-files li")).toHaveCount(0);
  const protectedDraft = await page.evaluate(() => {
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  });
  expect(protectedDraft).toBe(false);
});

async function openSeedRoom(
  page: Page,
  side: "creator" | "business",
  label = "QA 조건 협의 · 양측 승인",
) {
  const root = side === "creator" ? creatorUrl : businessUrl;
  const prefix = side === "creator" ? "matching" : "business";
  const { offers } = (await (await page.request.get(`${root}/api/${prefix}/offers/`)).json()) as {
    offers: Offer[];
  };
  const offer = offers.find(
    (row) =>
      row.channel_title === label &&
      !row.closed_at &&
      !["DECLINED", "WITHDRAWN", "EXPIRED"].includes(row.status),
  );
  if (!offer) throw new Error(`활성 QA 협업을 찾지 못했습니다: ${label}`);
  await page.goto(`${root}/console${side === "creator" ? "/chat" : ""}?thread=offer:${offer.id}`);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
}

for (const side of ["creator", "business"] as const) {
  test(`A 홈은 업무 탭과 공유 검색을 제공한다: ${side}`, async ({ page }) => {
    if (side === "creator") {
      await creatorLogin(page);
      await showCreatorChat(page);
    } else await businessLogin(page);
    const home = page.locator(".chat-overview:visible");
    await expect(home.getByRole("tab", { name: /^내 할 일/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(home.getByRole("tab", { name: /^새 소식/ })).toBeVisible();
    await expect(home.getByRole("tab", { name: /^응답 대기/ })).toBeVisible();
    await expect(page.getByRole("searchbox", { name: "상대·협업 찾기" }).first()).toBeVisible();
    await expect(home.locator(".chat-overview-board")).toHaveAttribute("aria-busy", "false");
    await home.getByRole("button", { name: "전체 협업 보기" }).click();
    await page
      .getByRole("searchbox", { name: "상대·협업 찾기" })
      .first()
      .fill("QA 조건 협의 · 양측 승인");
    const row = home.locator(".chat-overview-card").filter({ hasText: "QA 조건 협의 · 양측 승인" });
    await expect(row).toHaveCount(1);
    await row.getByRole("button", { name: /대화 열기/ }).click();
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  });

  test(`A 미전송 초안은 방 전환에서 보존되고 이탈 보호와 입력 안내가 있다: ${side}`, async ({
    page,
  }) => {
    if (side === "creator") await creatorLogin(page);
    else await businessLogin(page);
    await openSeedRoom(page, side);
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await input.fill("미전송 확인용 초안");
    const blocked = await page.evaluate(() => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    });
    expect(blocked).toBe(true);
    await page.getByRole("button", { name: "채팅 홈으로" }).click();
    await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
    await page
      .locator(".chat-overview:visible")
      .getByRole("button", { name: "전체 협업 보기" })
      .click();
    await page
      .getByRole("searchbox", { name: "상대·협업 찾기" })
      .first()
      .fill("QA 조건 협의 · 양측 승인");
    await page
      .locator(".chat-overview-card-main:visible")
      .filter({ hasText: "QA 조건 협의 · 양측 승인" })
      .click();
    await expect(input).toHaveValue("미전송 확인용 초안");
    await input.fill("가".repeat(2700));
    await expect(page.locator(".chat-composer-count")).toContainText("2,700");
    await input.evaluate((node) => {
      const data = new DataTransfer();
      data.setData("text/plain", "가".repeat(301));
      node.dispatchEvent(
        new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }),
      );
    });
    await expect(input).toHaveValue("가".repeat(2700));
    await expect(page.getByRole("alert").filter({ hasText: "3,000자를 넘는 내용" })).toBeVisible();
    await input.fill("");
  });
}

test("A 초안 제출은 대화 옆 패널에서 이전 검수 맥락과 함께 열린다", async ({ page }) => {
  await creatorLogin(page);
  await openSeedRoom(page, "creator", "QA 초안 수정 · 의견 반영");
  await page.getByRole("button", { name: "초안 제출", exact: true }).click();
  const task = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await expect(task.getByRole("heading", { name: "초안 제출", exact: true })).toBeVisible();
  const guide = task.getByRole("heading", { name: /^제작 가이드 v/ });
  await expect(guide).toBeHidden();
  await task.getByText("제작 가이드·이전 제출물", { exact: true }).click();
  await expect(guide).toBeVisible();
  await task.getByText("제작 가이드·이전 제출물", { exact: true }).click();
  await expect(guide).toBeHidden();
  const mobile = (page.viewportSize()?.width || 1440) < 921;
  await expect(task).toHaveAttribute("aria-modal", String(mobile));
  if (!mobile) {
    const input = page.getByRole("textbox", { name: "메시지 입력", exact: true });
    await expect(input).toBeInViewport();
    await input.fill("작업 중 확인할 메시지");
    await expect(task.getByRole("heading", { name: "초안 제출", exact: true })).toBeVisible();
  }
});

test("A 검수는 의견만으로 수정 요청할 수 있고 구간별 의견은 필요할 때 추가한다", async ({
  page,
}) => {
  await businessLogin(page);
  await openSeedRoom(page, "business", "QA 기획안 제출 · 광고주 검수");
  await page.locator(".workspace-next-action button").click();
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await expect(panel.getByRole("button", { name: "승인", exact: true })).toBeEnabled();
  const changes = panel.getByRole("button", { name: "수정 요청", exact: true });
  await expect(changes).toBeDisabled();
  await expect(panel.getByRole("button", { name: "+ 타임코드 코멘트", exact: true })).toBeHidden();
  await panel
    .getByRole("textbox", { name: "검수 의견 (선택)", exact: true })
    .fill("제품 설명을 보완해 주세요.");
  await expect(changes).toBeEnabled();
  await panel.getByText("구간별 의견 추가 (선택)", { exact: true }).click();
  await panel.getByRole("button", { name: "+ 타임코드 코멘트", exact: true }).click();
  await panel.getByRole("textbox", { name: "타임코드", exact: true }).fill("1:23");
  await panel
    .getByRole("textbox", { name: "코멘트", exact: true })
    .fill("제품명을 정확히 표시해 주세요.");
  await expect(changes).toBeEnabled();
  const timecode = panel.getByRole("textbox", { name: "타임코드", exact: true });
  await timecode.fill("잘못된 시각");
  await panel.getByText("구간별 의견 추가 (선택)", { exact: true }).click();
  await changes.click();
  await expect(timecode).toBeVisible();
  await expect(timecode).toBeFocused();
  await expect(timecode).toHaveAttribute("aria-invalid", "true");
});

test("A 전달한 가이드와 미확정 공개 링크는 기존 내용을 보존하며 수정할 수 있다", async ({
  page,
}) => {
  await businessLogin(page);
  await openSeedRoom(page, "business", "QA 가이드 전달 · 인플루언서 확인");
  const offerId = new URL(page.url()).searchParams.get("thread")!.slice("offer:".length);
  const guideEndpoint = `${businessUrl}/api/business/offers/${offerId}/room/`;
  const original = (await (await page.request.get(guideEndpoint)).json()).room.brief;
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await panel.getByText("진행 기록", { exact: true }).click();
  await panel.getByRole("button", { name: "가이드 수정", exact: true }).click();
  const points = panel.getByRole("textbox", {
    name: "소구 포인트·필수 메시지 (필수)",
    exact: true,
  });
  await expect(points).toHaveValue(original.key_points);
  const revisedPoints = `${original.key_points}\n추가 안내 ${Date.now()}`;
  await points.fill(revisedPoints);
  const guideSaved = page.waitForResponse(
    (response) =>
      response.url() === `${guideEndpoint}progress/` && response.request().method() === "POST",
  );
  await panel.getByRole("button", { name: "가이드 전달", exact: true }).click();
  const guideResponse = await guideSaved;
  expect(guideResponse.ok()).toBe(true);
  const revisedGuide = (await guideResponse.json()).room.brief;
  expect(revisedGuide).toMatchObject({
    key_points: revisedPoints,
    version: original.version + 1,
    required: original.required,
    forbidden: original.forbidden,
    notes: original.notes,
  });

  await creatorLogin(page);
  const { offers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/offers/`)
  ).json()) as {
    offers: Offer[];
  };
  const scheduled = offers.find((offer) => offer.channel_title === "QA 영상 공개 예정")!;
  const liveEndpoint = `${creatorUrl}/api/matching/offers/${scheduled.id}/room/`;
  const initialUrl = "https://youtu.be/abcdefghijk";
  const registered = await page.request.post(`${liveEndpoint}progress/`, {
    headers: { "X-CSRFToken": await csrfFor(page, "creator") },
    data: { action: "report_live", url: initialUrl, published_at: "2026-10-01T12:30:00+09:00" },
  });
  expect(registered.ok()).toBe(true);
  const publication = (await registered.json()).room.publication;
  await page.goto(`${creatorUrl}/console/chat?thread=offer:${scheduled.id}`);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  await panel.getByText("진행 기록", { exact: true }).click();
  await panel.getByRole("button", { name: "공개 링크 수정", exact: true }).click();
  const link = panel.getByRole("textbox", { name: "공개된 영상 URL (필수)", exact: true });
  await expect(link).toHaveValue(initialUrl);
  const revisedUrl = "https://youtu.be/lmnopqrstuv";
  await link.fill(revisedUrl);
  const liveSaved = page.waitForResponse(
    (response) =>
      response.url() === `${liveEndpoint}progress/` && response.request().method() === "POST",
  );
  await panel.getByRole("button", { name: "등록", exact: true }).click();
  const liveResponse = await liveSaved;
  expect(liveResponse.ok()).toBe(true);
  const revisedPublication = (await liveResponse.json()).room.publication;
  expect(revisedPublication).toMatchObject({ url: revisedUrl, confirmed_at: null });
  expect(Date.parse(revisedPublication.published_at)).toBe(Date.parse(publication.published_at));
});

test("A 철회 확인을 취소하면 요청하지 않고 확인하면 한 번 요청한다", async ({ page }) => {
  await creatorLogin(page);
  await openSeedRoom(page, "creator", "QA 인플루언서 역제안 · 광고주 검토");
  let requests = 0;
  await page.route("**/offers/*/action/", async (route) => {
    requests++;
    await route.fulfill({
      status: 400,
      json: { error: "VALIDATION_ERROR", message: "상태를 다시 확인해 주세요." },
    });
  });
  const info = page.getByRole("button", { name: "협업 관리", exact: true });
  if (await info.isVisible()) await info.click();
  await page
    .locator(".chat-detail-panel summary")
    .filter({ hasText: /^협업 조건/ })
    .click();
  await page.getByRole("button", { name: "역제안 철회", exact: true }).click();
  expect(requests).toBe(0);
  const confirm = page.getByRole("dialog", { name: "역제안 철회 확인" });
  await expect(confirm).toContainText("기록은 남습니다");
  await confirm.getByRole("button", { name: "계속 협의" }).click();
  expect(requests).toBe(0);
  await page.getByRole("button", { name: "역제안 철회", exact: true }).click();
  await confirm.getByRole("button", { name: "역제안 철회", exact: true }).click();
  await expect.poll(() => requests).toBe(1);
});

test("A 종료 결과 재조회 실패는 방 입력까지 잠그고 재조회로 복구한다", async ({ page }) => {
  await creatorLogin(page);
  await openSeedRoom(page, "creator", "QA 인플루언서 역제안 · 광고주 검토");
  let failRead = false;
  await page.route(/\/offers\/[^/]+\/(?:\?.*)?$/, async (route) => {
    if (!failRead) return route.continue();
    await route.fulfill({ status: 503, json: { error: "SERVICE_UNAVAILABLE" } });
  });
  await page.route("**/offers/*/action/", async (route) => {
    failRead = true;
    await route.fulfill({
      status: 400,
      json: { error: "VALIDATION_ERROR", message: "최신 상태를 확인해 주세요." },
    });
  });
  const info = page.getByRole("button", { name: "협업 관리", exact: true });
  if (await info.isVisible()) await info.click();
  await page
    .locator(".chat-detail-panel summary")
    .filter({ hasText: /^협업 조건/ })
    .click();
  await page.getByRole("button", { name: "역제안 철회", exact: true }).click();
  const confirm = page.getByRole("dialog", { name: "역제안 철회 확인" });
  await confirm.getByRole("button", { name: "역제안 철회", exact: true }).click();
  await expect(confirm.getByRole("button", { name: "최신 상태 다시 확인" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeDisabled();
  await expect(confirm.getByRole("button", { name: "역제안 철회", exact: true })).toBeDisabled();
  failRead = false;
  await confirm.getByRole("button", { name: "최신 상태 다시 확인" }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
  await confirm.getByRole("button", { name: "계속 협의" }).click();
});

for (const side of ["creator", "business"] as const) {
  test(`A 숨겨진 방의 초안도 콘솔 이탈을 보호한다: ${side}`, async ({ page }) => {
    if (side === "creator") await creatorLogin(page);
    else await businessLogin(page);
    await openSeedRoom(page, side);
    await page.getByRole("textbox", { name: "메시지 입력", exact: true }).fill("숨겨진 방의 초안");
    await page.getByRole("button", { name: "채팅 홈으로" }).click();
    if ((page.viewportSize()?.width || 1440) < 921)
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    const nav = page.getByRole("navigation", {
      name: side === "creator" ? "인플루언서 메뉴" : "광고주 메뉴",
    });
    await nav
      .getByRole("button", { name: side === "creator" ? "홈" : "광고주 정보", exact: true })
      .click();
    const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
    await expect(prompt).toContainText("작성 중인 메시지");
    await prompt.getByRole("button", { name: "계속 작성" }).click();
    await expect(page.locator(".chat-overview:visible")).toBeVisible();
    if ((page.viewportSize()?.width || 1440) < 921)
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    await nav
      .getByRole("button", { name: side === "creator" ? "홈" : "광고주 정보", exact: true })
      .click();
    await prompt.getByRole("button", { name: "내용 버리고 이동" }).click();
    const unload = await page.evaluate(() => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    });
    expect(unload).toBe(false);
  });
}

async function csrfFor(page: Page, side: "creator" | "business") {
  const root = side === "creator" ? creatorUrl : businessUrl;
  const session = await (
    await page.request.get(`${root}/api/${side === "creator" ? "auth" : "business/auth"}/me/`)
  ).json();
  return session.csrf_token as string;
}

for (const side of ["creator", "business"] as const) {
  test(`A 거절은 기본 취소 포커스와 Escape, 중복 요청 방지를 제공한다: ${side}`, async ({
    page,
  }) => {
    if (side === "creator") await creatorLogin(page);
    else await businessLogin(page);
    await openSeedRoom(
      page,
      side,
      side === "creator"
        ? "QA 광고주 직접 제안 · 인플루언서 응답"
        : "QA 인플루언서 역제안 · 광고주 검토",
    );
    const info = page.getByRole("button", { name: "협업 관리", exact: true });
    if (await info.isVisible()) await info.click();
    await page
      .locator(".chat-detail-panel summary")
      .filter({ hasText: /^협업 조건/ })
      .click();
    let count = 0;
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/offers/*/action/", async (route) => {
      count++;
      await gate;
      await route.fulfill({
        status: 400,
        json: { error: "VALIDATION_ERROR", message: "상태를 다시 확인해 주세요." },
      });
    });
    await page.getByRole("button", { name: "거절", exact: true }).click();
    const confirm = page.getByRole("dialog", { name: "거절 확인" });
    await expect(confirm.getByRole("button", { name: "계속 협의" })).toBeFocused();
    await confirm.press("Escape");
    expect(count).toBe(0);
    await page.getByRole("button", { name: "거절", exact: true }).click();
    const submit = confirm.getByRole("button", { name: "거절", exact: true });
    await submit.evaluate((node) => {
      (node as HTMLButtonElement).click();
      (node as HTMLButtonElement).click();
    });
    try {
      await expect.poll(() => count).toBe(1);
      await expect(confirm.getByRole("button", { name: "처리 중…" })).toBeDisabled();
    } finally {
      release();
    }
    await expect(confirm.getByRole("alert")).toBeVisible();
  });

  test(`A 일반 문의 종료도 확인 전에는 요청하지 않는다: ${side}`, async ({ page }) => {
    await creatorLogin(page);
    const { channels } = await (await page.request.get(`${creatorUrl}/api/channels/`)).json();
    const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
    const token = await csrfFor(page, "creator");
    const target = {
      channel_id: channels.find(
        (row: { metadata: { title: string } }) => row.metadata.title === "QA 거절된 제안 · 이력",
      ).id,
      advertiser_id: offers.find(
        (row: { channel_title: string }) => row.channel_title === "QA 거절된 제안 · 이력",
      ).advertiser.id,
      ppl_type: "SHORTS",
    };
    const resolved = await page.request.get(
      `${creatorUrl}/api/matching/inquiries/resolve/?${new URLSearchParams(target)}`,
    );
    expect(resolved.ok()).toBe(true);
    let { thread } = await resolved.json();
    if (!thread) {
      const start = await page.request.post(`${creatorUrl}/api/matching/inquiries/start/`, {
        headers: { "X-CSRFToken": token },
        data: { ...target, text: "합성 QA 문의", client_key: crypto.randomUUID() },
      });
      expect(start.ok()).toBe(true);
      ({ thread } = await start.json());
    }
    expect(thread.kind).toBe("inquiry");
    if (side === "business") await businessLogin(page);
    const root = side === "creator" ? creatorUrl : businessUrl;
    await page.goto(
      `${root}/console${side === "creator" ? "/chat" : ""}?thread=inquiry:${thread.id}`,
    );
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
    const info = page.getByRole("button", { name: "협업 관리", exact: true });
    if (await info.isVisible()) await info.click();
    let count = 0;
    await page.route("**/inquiries/*/room/close/", async (route) => {
      count++;
      await route.fulfill({
        status: 400,
        json: { error: "VALIDATION_ERROR", message: "상태를 다시 확인해 주세요." },
      });
    });
    await page.getByRole("button", { name: "문의 종료", exact: true }).click();
    const confirm = page.getByRole("dialog", { name: "문의 종료 확인" });
    expect(count).toBe(0);
    await expect(confirm).toContainText("기록은 남습니다");
    await confirm.getByRole("button", { name: "계속 협의" }).click();
    expect(count).toBe(0);
    await page.getByRole("button", { name: "문의 종료", exact: true }).click();
    await confirm.getByRole("button", { name: "문의 종료", exact: true }).click();
    await expect.poll(() => count).toBe(1);
    await expect(confirm.getByRole("alert")).toBeVisible();
  });
}

test("A 실제 제출과 수정 요청 후 재제출 폼에 버전과 검수 의견을 함께 보여준다", async ({
  page,
}) => {
  await creatorLogin(page);
  const { offers } = await (await page.request.get(`${creatorUrl}/api/matching/offers/`)).json();
  const offer = offers.find(
    (row: { channel_title: string }) => row.channel_title === "QA 초안 수정 · 의견 반영",
  );
  const submitted = await page.request.post(
    `${creatorUrl}/api/matching/offers/${offer.id}/room/progress/`,
    {
      headers: { "X-CSRFToken": await csrfFor(page, "creator") },
      data: {
        action: "submit_work",
        kind: "DRAFT",
        url: "https://youtu.be/abcdefghijk",
        note: "합성 QA 제출",
      },
    },
  );
  expect(submitted.ok()).toBe(true);
  const { room } = await submitted.json();
  const draft = room.submissions
    .filter((row: { kind: string }) => row.kind === "DRAFT")
    .sort((a: { version: number }, b: { version: number }) => b.version - a.version)[0];
  await businessLogin(page);
  const reviewed = await page.request.post(
    `${businessUrl}/api/business/offers/${offer.id}/room/progress/`,
    {
      headers: { "X-CSRFToken": await csrfFor(page, "business") },
      data: {
        action: "review",
        submission_id: draft.id,
        decision: "changes",
        note: "설명을 명확하게 수정해 주세요",
        comments: [{ seconds: 63, kind: "REQUIRED", text: "1:03 자막을 수정해 주세요" }],
      },
    },
  );
  expect(reviewed.ok()).toBe(true);
  await creatorLogin(page);
  await openSeedRoom(page, "creator", "QA 초안 수정 · 의견 반영");
  await page.getByRole("button", { name: "초안 제출", exact: true }).click();
  const task = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await task.getByText("제작 가이드·이전 제출물", { exact: true }).click();
  await expect(task.getByText(`초안 v${draft.version}`, { exact: true })).toBeVisible();
  await expect(task).toContainText("설명을 명확하게 수정해 주세요");
  const submittedVersion = task
    .locator(".submission")
    .filter({ has: page.getByText(`초안 v${draft.version}`, { exact: true }) });
  await submittedVersion.getByText("구간별 검수 의견 1개", { exact: true }).click();
  await expect(
    submittedVersion.getByText("1:03 자막을 수정해 주세요", { exact: true }),
  ).toBeVisible();
  await task.getByLabel("설명 (선택)").fill("새 버전의 설명");
  await page.setViewportSize({ width: 920, height: 844 });
  await expect(task.getByLabel("설명 (선택)")).toHaveValue("새 버전의 설명");
  await page.setViewportSize({ width: 921, height: 844 });
  await expect(task.getByLabel("설명 (선택)")).toHaveValue("새 버전의 설명");
  await task.press("Escape");
  const guard = page.getByRole("dialog", { name: "저장하지 않은 변경사항" });
  await expect(guard).toBeVisible();
  await guard.getByRole("button", { name: "계속 작성" }).click();
  await expect(task.getByLabel("설명 (선택)")).toHaveValue("새 버전의 설명");
});

test("A 철회 응답 유실과 이전 조회가 겹쳐도 최신 종료 상태로 수렴한다", async ({ page }, info) => {
  const side = info.project.name === "desktop" ? "business" : "creator";
  const action = side === "business" ? "제안 철회" : "역제안 철회";
  await (side === "business" ? businessLogin(page) : creatorLogin(page));
  await openSeedRoom(
    page,
    side,
    side === "business" ? "QA 인플루언서 의향 확인 · 광고주 선정" : "QA 라이프 채널",
  );
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let held = false;
  await page.route(/\/offers\/[^/]+\/room\/(?:\?.*)?$/, async (route) => {
    if (route.request().method() !== "GET" || held) return route.continue();
    const response = await route.fetch();
    held = true;
    await gate;
    await route.fulfill({ response });
  });
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  try {
    await expect.poll(() => held).toBe(true);
    const infoButton = page.getByRole("button", { name: "협업 관리", exact: true });
    if (await infoButton.isVisible()) await infoButton.click();
    await page
      .locator(".chat-detail-panel summary")
      .filter({ hasText: /^협업 조건/ })
      .click();
    await page.route("**/offers/*/action/", async (route) => {
      const response = await route.fetch();
      expect(response.ok()).toBe(true);
      await route.abort("failed");
    });
    await page.getByRole("button", { name: action, exact: true }).click();
    const confirm = page.getByRole("dialog", { name: `${action} 확인` });
    await confirm.getByRole("button", { name: action, exact: true }).click();
    await expect(confirm).toHaveCount(0);
    await expect(page.locator(".chat-closed")).toBeVisible();
  } finally {
    release();
  }
  await expect(page.locator(".chat-closed")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toHaveCount(0);
});
