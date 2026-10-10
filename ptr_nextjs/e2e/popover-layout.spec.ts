import { expect, test, type Locator, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";
import type { Channel } from "../src/lib/creator-api";
import type { Inquiry, InquiryContext, Offer } from "../src/lib/matching-api";

const sizes = [
  { width: 320, height: 568 },
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 900 },
];

test.beforeEach(async ({ page }) => {
  page.setDefaultTimeout(15000);
  await page.route(/\/room\/read\/$/, (route) => route.fulfill({ json: {} }));
  await page.route("**/sentry-tunnel?*", (route) => route.fulfill({ json: {} }));
  await page.route("**/phx-relay/**", (route) => route.fulfill({ json: {} }));
});

async function settle(page: Page) {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
}

async function fits(page: Page) {
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - innerWidth))
    .toBeLessThanOrEqual(1);
}

async function centered(
  control: Locator,
  labelSelector = ".disclosure-label",
  caretSelector = ".disclosure-caret",
) {
  const label = (await control.locator(labelSelector).boundingBox())!;
  const caret = (await control.locator(caretSelector).boundingBox())!;
  const box = (await control.boundingBox())!;
  expect(Math.abs(label.y + label.height / 2 - caret.y - caret.height / 2)).toBeLessThanOrEqual(1);
  expect(Math.abs(box.y + box.height / 2 - caret.y - caret.height / 2)).toBeLessThanOrEqual(1);
  expect(caret.x - label.x - label.width).toBeGreaterThanOrEqual(11);
  expect(box.height).toBeGreaterThanOrEqual(43.99);
}

function stable(
  before: NonNullable<Awaited<ReturnType<Locator["boundingBox"]>>>,
  after: typeof before,
) {
  for (const dimension of ["x", "y", "width", "height"] as const)
    expect(Math.abs(before[dimension] - after[dimension])).toBeLessThanOrEqual(1);
}

async function popupFits(page: Page, popup: Locator, trigger: Locator, margin = 15) {
  await expect(popup).toBeVisible();
  await settle(page);
  const box = (await popup.boundingBox())!;
  const anchor = (await trigger.boundingBox())!;
  const viewport = await page.evaluate(() => ({
    left: visualViewport?.offsetLeft ?? 0,
    top: visualViewport?.offsetTop ?? 0,
    width: visualViewport?.width ?? innerWidth,
    height: visualViewport?.height ?? innerHeight,
  }));
  expect(box.x).toBeGreaterThanOrEqual(viewport.left + margin);
  expect(box.y).toBeGreaterThanOrEqual(viewport.top + margin);
  expect(box.x + box.width).toBeLessThanOrEqual(viewport.left + viewport.width - margin);
  expect(box.y + box.height).toBeLessThanOrEqual(viewport.top + viewport.height - margin);
  expect(box.y + box.height <= anchor.y - 5 || box.y >= anchor.y + anchor.height + 5).toBeTruthy();
  expect(
    await popup.evaluate((element) => element.scrollWidth - element.clientWidth),
  ).toBeLessThanOrEqual(1);
  expect(
    await popup.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      return element.contains(
        document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2),
      );
    }),
  ).toBeTruthy();
  await fits(page);
}

async function inspectSelect(page: Page, trigger: Locator) {
  // Disabled loading controls can move when their data arrives; measure the
  // interactive control after hydration, before opening its anchored popup.
  await expect(trigger).toBeEnabled();
  await page.evaluate(() => document.fonts.ready);
  await settle(page);
  await trigger.scrollIntoViewIfNeeded();
  await centered(trigger, ".select-value", ".select-caret");
  const before = await trigger.boundingBox();
  const top = await page.evaluate(() => scrollY);
  await trigger.click();
  const popup = page.locator(".anchored-popover:has([role=listbox])");
  await popupFits(page, popup, trigger);
  await trigger.press("End");
  await expect(page.locator(".select-option.active")).toBeInViewport();
  await trigger.press("Home");
  await expect(page.locator(".select-option.active")).toBeInViewport();
  expect(Math.abs((await page.evaluate(() => scrollY)) - top)).toBeLessThanOrEqual(1);
  await trigger.press("Escape");
  await expect(popup).toHaveCount(0);
  await expect(trigger).toBeFocused();
  stable(before!, (await trigger.boundingBox())!);
}

test("인증·첫 조건 등록·광고주 대기의 하단 계정과 펼침 제목은 중앙 정렬된다", async ({
  page,
  browser,
  hasTouch,
  isMobile,
}) => {
  test.setTimeout(180000);
  for (const gate of ["channel", "onboarding", "waitlist"] as const) {
    await page.context().clearCookies();
    if (gate === "waitlist") await businessLogin(page, "qa-local-business-pending");
    else
      await creatorLogin(
        page,
        gate === "channel" ? "qa-local-creator-empty" : "qa-local-creator-onboarding-layout",
      );
    const storageState = await page.context().storageState();
    for (const size of sizes) {
      // 로그인 상태를 복원한 새 컨텍스트에서 화면 크기별로 독립 검증한다.
      const context = await browser.newContext({
        storageState,
        viewport: size,
        hasTouch,
        isMobile,
        reducedMotion: "reduce",
      });
      const gatePage = await context.newPage();
      try {
        await gatePage.goto(gate === "waitlist" ? businessUrl : creatorUrl);
        const summary = gatePage.getByRole("button", { name: "계정 관리", exact: true });
        await expect(summary).toBeVisible();
        await expect(summary).toBeEnabled();
        if (gate === "onboarding") await expect(gatePage.locator(".matching-form")).toBeVisible();
        await gatePage.evaluate(() => document.fonts.ready);
        await summary.scrollIntoViewIfNeeded();
        await centered(summary);
        const before = await summary.boundingBox();
        await summary.click();
        await expect(summary).toHaveAttribute("aria-expanded", "true");
        await centered(summary);
        stable(before!, (await summary.boundingBox())!);
        await popupFits(
          gatePage,
          gatePage.getByRole("menu", { name: "계정 관리", exact: true }),
          summary,
        );
        await summary.click();
        await expect(gatePage.getByRole("menu", { name: "계정 관리", exact: true })).toHaveCount(0);
        const logout = (await gatePage
          .locator(".gate-account .enrollment-secondary > button")
          .boundingBox())!;
        expect(
          Math.abs(logout.y + logout.height / 2 - before!.y - before!.height / 2),
        ).toBeLessThanOrEqual(1);
        if (gate === "waitlist") {
          const submitted = gatePage.locator(".enrollment-details > summary");
          await centered(submitted);
          await submitted.locator(".disclosure-label").evaluate((element) => {
            element.textContent = "제출한 광고주 정보와 연락 담당자의 자세한 신청 내용 확인";
          });
          await centered(submitted);
        }
        await fits(gatePage);
      } finally {
        await context.close();
      }
    }
    await summaryMenuKeyboard(page);
  }
});

async function summaryMenuKeyboard(page: Page) {
  const trigger = page.getByRole("button", { name: "계정 관리", exact: true });
  await trigger.scrollIntoViewIfNeeded();
  await trigger.focus();
  await trigger.press("ArrowDown");
  const item = page.getByRole("menuitem", { name: "탈퇴하기", exact: true });
  await expect(item).toBeFocused();
  await item.press("Escape");
  await expect(trigger).toBeFocused();
  await trigger.press("Enter");
  await item.press("Enter");
  const confirmation = page.getByRole("dialog", { name: "탈퇴할까요?", exact: true });
  await expect(confirmation).toBeVisible();
  await confirmation.getByRole("button", { name: "취소", exact: true }).click();
  await expect(confirmation).toHaveCount(0);
  await expect(trigger).toBeFocused();
}

test("탐색의 모든 안내와 필터·정렬은 화면 끝에서도 겹치거나 잘리지 않는다", async ({
  page,
  browserName,
}) => {
  test.setTimeout(180000);
  await businessLogin(page);
  for (const size of sizes) {
    await page.setViewportSize(size);
    await page.goto(`${businessUrl}/?tab=creators`);
    await expect(
      page.getByRole("group", { name: "협업 가능 인플루언서 목록", exact: true }),
    ).toHaveAttribute("aria-busy", "false");
    const filter = page.getByRole("button", { name: /^필터/ });
    if (size.width <= 920) {
      await centered(filter, ":scope > .disclosure-label");
      await expect(filter.locator(".disclosure-caret")).toHaveCSS("transition-duration", "0s");
    } else await expect(filter).not.toBeVisible();
    const results = page.locator(".discovery-panel-results");
    const tips = results.locator(".info-tip > button");
    await expect(page.getByRole("button", { name: "CPV 정의", exact: true })).toHaveCount(1);
    for (const tip of await tips.all()) {
      await tip.scrollIntoViewIfNeeded();
      const before = await tip.boundingBox();
      await tip.click();
      await popupFits(page, page.getByRole("tooltip"), tip);
      await tip.press("Escape");
      await expect(page.getByRole("tooltip")).toHaveCount(0);
      stable(before!, (await tip.boundingBox())!);
    }
    for (const select of await results.locator("[role=combobox]").all())
      await inspectSelect(page, select);
    if (size.width <= 920) await filter.click();
    const panel = page.getByRole("dialog", { name: "탐색 조건", exact: true });
    await expect(panel).toBeVisible();
    for (const tip of await panel.locator(".info-tip > button").all()) {
      await tip.scrollIntoViewIfNeeded();
      await tip.click();
      await popupFits(page, page.getByRole("tooltip"), tip);
      await tip.press("Escape");
    }
    for (const select of await panel.locator("[role=combobox]").all())
      await inspectSelect(page, select);
    if (size.width <= 920)
      await panel.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
    await tips.first().focus();
    await tips.first().press("Enter");
    await tips.first().press("Tab");
    await expect(page.getByRole("tooltip")).toHaveCount(0);
  }
  if (browserName !== "webkit") {
    await page.emulateMedia({ forcedColors: "active" });
    const tip = page.locator(".info-tip > button").first();
    await tip.focus();
    await tip.press("Enter");
    await expect(tip).toHaveCSS("outline-width", "1px");
    await popupFits(page, page.getByRole("tooltip"), tip);
    await tip.press("Escape");
    await page.emulateMedia({ forcedColors: "none" });
  }
});

test("하단·오른쪽 툴팁은 회전·작은 가시 영역·긴 설명에도 트리거를 덮지 않는다", async ({
  page,
}) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=creators`);
  await expect(
    page.getByRole("group", { name: "협업 가능 인플루언서 목록", exact: true }),
  ).toHaveAttribute("aria-busy", "false");
  const tip = page.getByRole("button", { name: "CPV 정의", exact: true });
  await tip.locator("..").evaluate((element) => {
    document.body.append(element);
    Object.assign((element as HTMLElement).style, {
      position: "fixed",
      bottom: "24px",
      right: "8px",
      zIndex: "10",
    });
  });
  await tip.click();
  for (const size of [
    sizes[0],
    sizes[1],
    { width: 844, height: 390 },
    { width: 320, height: 240 },
  ]) {
    await page.setViewportSize(size);
    await popupFits(page, page.getByRole("tooltip"), tip);
    const box = (await page.getByRole("tooltip").boundingBox())!;
    expect(box.y + box.height).toBeLessThanOrEqual((await tip.boundingBox())!.y - 5);
  }
  await page
    .getByRole("tooltip")
    .locator(".anchored-popover-content")
    .evaluate((element) => {
      element.textContent = "https://example.test/" + "LongUnbrokenExplanation".repeat(70);
    });
  await popupFits(page, page.getByRole("tooltip"), tip);
  await page.setViewportSize({ width: 320, height: 72 });
  await expect(page.getByRole("tooltip")).toHaveCount(0);
  await expect(tip).toHaveAttribute("aria-expanded", "false");
});

test("채널 선택은 전체 목록이 들어갈 방향으로 열리고 스크롤 시 원점을 따른다", async ({ page }) => {
  await creatorLogin(page);
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto(`${creatorUrl}/?tab=channel`);
  const select = page.locator("#channel-picker");
  await expect(select).toBeVisible();
  await select.locator("..").evaluate((element) => {
    Object.assign((element as HTMLElement).style, {
      position: "fixed",
      top: "430px",
      left: "20px",
      width: "280px",
      zIndex: "10",
    });
  });
  await select.click();
  const popup = page.locator(".anchored-popover:has([role=listbox])");
  await popupFits(page, popup, select);
  expect((await popup.boundingBox())!.y + (await popup.boundingBox())!.height).toBeLessThanOrEqual(
    (await select.boundingBox())!.y - 5,
  );
  expect((await popup.boundingBox())!.height).toBe(360);
  await select.press("End");
  await expect(page.locator(".select-option.active")).toBeInViewport();
  await select.press("Escape");
  await select.locator("..").evaluate((element) => {
    (element as HTMLElement).removeAttribute("style");
  });
  await select.scrollIntoViewIfNeeded();
  await select.click();
  await page.evaluate(() => window.scrollBy(0, 60));
  if (await popup.count()) await popupFits(page, popup, select);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect(popup).toHaveCount(0);
});

test("채널·역제안·첫 조건 등록의 모든 선택 목록은 긴 채널명도 내부에서 처리한다", async ({
  page,
  browser,
  hasTouch,
  isMobile,
}) => {
  test.setTimeout(180000);
  await creatorLogin(page);
  for (const size of sizes) {
    await page.setViewportSize(size);
    await page.goto(`${creatorUrl}/?tab=channel`);
    await expect(page.locator(".metric-grid:not(.console-skeleton .metric-grid)")).toBeVisible();
    await inspectSelect(page, page.locator("#channel-picker"));
    await page.goto(`${creatorUrl}/?tab=market`);
    await expect(page.getByRole("group", { name: "광고주 목록", exact: true })).toHaveAttribute(
      "aria-busy",
      "false",
    );
    await inspectSelect(page, page.locator("#advertiser-channel"));
    const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
    await row.getByRole("button", { name: "제안하기", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: /역제안/ });
    const type = dialog.getByRole("combobox");
    await inspectSelect(page, type);
    await type.click();
    expect(
      await page
        .locator(".anchored-popover")
        .evaluate((element) => element.parentElement?.matches("dialog[open]")),
    ).toBeTruthy();
    await page.getByRole("option").first().click();
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  }
  await creatorLogin(page, "qa-local-creator-onboarding-layout");
  const context = await browser.newContext({
    storageState: await page.context().storageState(),
    viewport: sizes[0],
    hasTouch,
    isMobile,
  });
  const onboarding = await context.newPage();
  try {
    await onboarding.route("**/api/channels/", async (route) => {
      const response = await route.fetch();
      const data = (await response.json()) as { channels: Channel[] };
      const first = data.channels[0];
      return route.fulfill({
        json: {
          channels: [
            first,
            {
              ...first,
              id: "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa",
              metadata: {
                ...first.metadata,
                title: "아주 긴 채널 이름이 입력되어도 화살표와 목록이 겹치지 않는 채널",
              },
            },
          ],
        },
      });
    });
    await onboarding.goto(creatorUrl);
    await expect(onboarding.locator(".matching-form")).toBeVisible();
    await inspectSelect(onboarding, onboarding.locator("#onboarding-channel"));
  } finally {
    await context.close();
  }
});

test("이전 문의 주소의 채널 선택과 두 역할 제안·문의 패널도 정상이다", async ({ page }) => {
  test.setTimeout(180000);
  await creatorLogin(page);
  const { channels } = (await (await page.request.get(`${creatorUrl}/api/channels/`)).json()) as {
    channels: Channel[];
  };
  const channel = channels.find((item) => item.status === "CONNECTED")!;
  for (const side of ["creator", "business"] as const) {
    if (side === "business") {
      await page.context().clearCookies();
      await businessLogin(page);
    }
    const origin = side === "creator" ? creatorUrl : businessUrl;
    const prefix = side === "creator" ? "matching" : "business";
    const { offers } = (await (
      await page.request.get(`${origin}/api/${prefix}/offers/`)
    ).json()) as { offers: Offer[] };
    const offer = offers.find((item) => item.status === "SENT")!;
    const context: InquiryContext = {
      channel_id: channel.id,
      advertiser_id: offer.advertiser.id,
      ppl_type: offer.ppl_type,
      company_name: offer.company_name,
      company_website: offer.company_website || "",
      channel_title: channel.metadata.title || "QA 채널",
      channel_youtube_id: channel.youtube_id || "",
      ppl_type_label: offer.ppl_type_label,
      reference_price: offer.creator_fee,
    };
    await page.route(`**/api/${prefix}/inquiries/resolve/?*`, (route) =>
      route.fulfill({ json: { context, thread: null } }),
    );
    const target = {
      channel_id: context.channel_id,
      advertiser_id: context.advertiser_id,
      ppl_type: context.ppl_type,
    };
    const draft = new URL(origin);
    draft.searchParams.set("thread", `draft:${encodeURIComponent(JSON.stringify(target))}`);
    const id = "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa";
    const inquiry: Inquiry = {
      ...context,
      id,
      status: "OPEN",
      open: true,
      replied: false,
      expires_at: null,
      updated_at: "2026-09-28T00:00:00Z",
      thread: { kind: "inquiry", id },
      room: { unread: 0, last_text: "", last_at: null },
    };
    await page.route(`**/api/${prefix}/inquiries/`, (route) =>
      route.fulfill({ json: { inquiries: [inquiry] } }),
    );
    await page.route(`**/api/${prefix}/inquiries/${id}/room/**`, (route) =>
      route.fulfill({
        json: {
          inquiry,
          thread: inquiry.thread,
          room: {
            open: true,
            can_send: true,
            send_block_reason: "",
            messages: [],
            last_id: 0,
            last_read: 0,
            peer_last_read: 0,
            has_more: false,
            unread: 0,
          },
        },
      }),
    );
    for (const size of sizes) {
      await page.setViewportSize(size);
      await page.goto(draft.href);
      await inspectSelect(page, page.locator(".inquiry-chat [role=combobox]"));
      await fits(page);
      await page.getByRole("button", { name: "조건 미정 문의하기", exact: true }).click();
      if (side === "creator") await inspectSelect(page, page.locator("#inquiry-channel"));
      await page.goto(`${origin}/?thread=inquiry:${id}`);
      const manage = page
        .locator(".chat-main-header")
        .getByRole("button", { name: "협업 관리", exact: true });
      if (size.width <= 920 && (await manage.getAttribute("aria-expanded")) !== "true")
        await manage.click();
      const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
      const summary = panel.locator("summary");
      await centered(summary);
      if (
        !(await panel
          .locator("details")
          .first()
          .evaluate((node) => (node as HTMLDetailsElement).open))
      )
        await summary.click();
      await inspectSelect(page, panel.getByRole("combobox", { name: /PPL 유형/ }));
      await fits(page);
      const screenshot = test.info().outputPath(`${side}-inquiry-panel-${size.width}.png`);
      await page.screenshot({ path: screenshot });
      await test.info().attach(`${side}-inquiry-panel-${size.width}`, {
        path: screenshot,
        contentType: "image/png",
      });
      if (size.width === 1440) {
        let release!: () => void, entered!: () => void;
        const held = new Promise<void>((resolve) => {
          release = resolve;
        });
        const started = new Promise<void>((resolve) => {
          entered = resolve;
        });
        const mutation = side === "creator" ? "files" : "messages";
        const path = `/api/${prefix}/inquiries/${id}/room/${mutation}/`;
        await page.route(`**${path}`, async (route) => {
          entered();
          await held;
          await route.fulfill({
            json:
              side === "creator"
                ? { file: { id: "late-file", filename: "권한 초기화 후 첨부.pdf", size: 7 } }
                : {
                    thread: { kind: "offer", id: offer.id },
                    message: {
                      id: 999,
                      text: "권한 초기화 후 메시지",
                      mine: true,
                      kind: "TEXT",
                      payload: {},
                    },
                  },
          });
        });
        if (side === "creator")
          await page.locator('.chat-composer-dock input[type="file"]').setInputFiles({
            name: "synthetic.pdf",
            mimeType: "application/pdf",
            buffer: Buffer.from("fixture"),
          });
        else {
          await page
            .getByRole("textbox", { name: "메시지 입력", exact: true })
            .fill("합성 지연 전송");
          await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
        }
        await started;
        await page.route(`**/api/${prefix}/inquiries/${id}/room/**`, (route) =>
          route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } }),
        );
        await page.evaluate(() =>
          window.dispatchEvent(
            new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" }),
          ),
        );
        await expect(panel.getByRole("heading", { name: "문의 요약", exact: true })).toHaveCount(0);
        await expect(panel.getByRole("combobox", { name: /PPL 유형/ })).toHaveCount(0);
        await expect(
          page.getByRole("textbox", { name: "메시지 입력", exact: true }),
        ).not.toBeVisible();
        const completed = page.waitForResponse((response) => response.url().endsWith(path));
        release();
        await completed;
        await expect
          .poll(() => new URL(page.url()).searchParams.get("thread"))
          .toBe(`inquiry:${id}`);
        await expect(page.locator(".composer-files li")).toHaveCount(0);
        await expect(panel.getByRole("heading", { name: "문의 요약", exact: true })).toHaveCount(0);
      }
    }
  }
});

for (const side of ["creator", "business"] as const) {
  test(`${side} 협업 패널의 중첩 제목·조건 수정·신고 선택은 모달 안에서도 정상이다`, async ({
    page,
  }) => {
    test.setTimeout(180000);
    await (side === "creator" ? creatorLogin(page) : businessLogin(page));
    const origin = side === "creator" ? creatorUrl : businessUrl;
    for (const size of [sizes[0], sizes[2], sizes[3]]) {
      await page.setViewportSize(size);
      await page.goto(origin);
      await openChat(page, "QA 조건 협의 · 양측 승인");
      const manage = page
        .locator(".chat-main-header")
        .getByRole("button", { name: "협업 관리", exact: true });
      if (size.width <= 920 && (await manage.getAttribute("aria-expanded")) !== "true")
        await manage.click();
      const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
      const terms = panel
        .locator(".management-context > details")
        .filter({ has: page.getByText("협업 조건", { exact: true }) });
      if (!(await terms.evaluate((node) => (node as HTMLDetailsElement).open)))
        await terms.locator("summary").first().click();
      for (const summary of await panel.locator("summary:visible").all()) await centered(summary);
      await panel
        .getByRole("button", { name: /조건 다시 제안|조건 제안하기/, exact: true })
        .click();
      await inspectSelect(page, page.locator("#terms-ppl-type"));
      await page.getByRole("button", { name: "← 뒤로", exact: true }).click();
      const reporting = panel
        .locator("details")
        .filter({ has: page.getByText("문의·신고", { exact: true }) });
      if (!(await reporting.evaluate((node) => (node as HTMLDetailsElement).open)))
        await reporting.locator("summary").first().click();
      await panel.getByRole("button", { name: "신고", exact: true }).click();
      const reason = panel.getByRole("combobox", { name: /신고 사유/ });
      await inspectSelect(page, reason);
      await reason.click();
      await reason.press("Escape");
      await expect(panel).toBeVisible();
      if (size.width <= 920)
        await page.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
      await fits(page);
    }
    if (side === "creator") {
      await page.goto(origin);
      await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");
      await page.locator(".workspace-next-action button").click();
      await page.getByRole("button", { name: "참여 조건 입력", exact: true }).click();
      await inspectSelect(page, page.locator("#response-ppl-type"));
    }
  });

  test(`${side} 계정 메뉴와 모바일 대화 메뉴는 본문에 가리지 않고 키보드로 닫힌다`, async ({
    page,
  }) => {
    test.setTimeout(180000);
    await (side === "creator" ? creatorLogin(page) : businessLogin(page));
    const origin = side === "creator" ? creatorUrl : businessUrl;
    for (const size of [...sizes, { width: 844, height: 390 }]) {
      await page.setViewportSize(size);
      await page.goto(origin);
      if (size.width <= 920)
        await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
      const account = page.locator(".console-account-trigger:enabled");
      await account.click();
      const menu = page.getByRole("menu", { name: "계정 메뉴" });
      await popupFits(page, menu, account, 8);
      await account.press("Escape");
      await expect(menu).toHaveCount(0);
      if (size.width <= 920)
        await page
          .getByRole("button", { name: "메뉴 닫기", exact: true })
          .click({ position: { x: size.width - 8, y: 8 } });
      await openChat(page, "QA 기획안 제출 · 광고주 검수");
      if (size.width <= 920) {
        const menuTrigger = page.getByRole("button", { name: "전체 메뉴" });
        await menuTrigger.press("Enter");
        const navigation = page.getByRole("navigation", {
          name: side === "business" ? "광고주 메뉴" : "인플루언서 메뉴",
        });
        await expect(navigation).toBeVisible();
        await expect(navigation.locator("button").first()).toBeFocused();
        await page.keyboard.press("Escape");
        await expect(page.locator(".console-sidebar")).toBeHidden();
        await expect(menuTrigger).toBeFocused();
      }
    }
  });
}
