import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";
import type { Advertiser } from "../src/lib/matching-api";
import type { Channel } from "../src/lib/creator-api";

const brand: Advertiser = {
  id: "synthetic-brand",
  name: "합성 접수 브랜드",
  website: "",
  products: "제품 체험",
  description: "격리 UI 검증용 기업",
  logo_url: null,
  account_linked: false,
  delivery_available: false,
  eligible: true,
  evidence: [],
};
const channel = (id: string, title: string, status = "CONNECTED", eligible = true): Channel => ({
  id,
  youtube_id: null,
  status,
  metadata_at: null,
  last_synced_at: null,
  has_offers: false,
  eligible_for_pitch: eligible,
  metadata: { title },
});
const channels = [
  channel("paused", "연결 해제 채널", "PAUSED", false),
  channel("no-price", "조건 미등록 채널", "CONNECTED", false),
  channel("a", "첫 번째 채널"),
  channel("b", "두 번째 채널"),
];
const json = (value: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(value),
});

async function creatorFixture(page: Page, list = channels, profileEligible = true) {
  await creatorLogin(page);
  await page.route("**/api/channels/", (route) => route.fulfill(json({ channels: list })));
  await page.route("**/api/matching/channels/*/profile/", (route) => {
    const id = new URL(route.request().url()).pathname.split("/")[4];
    return route.fulfill(
      json({
        profile: {
          prices: { SIMPLE: id === "b" ? 222222 : 111111 },
          available: true,
          eligible: profileEligible,
          eligible_for_pitch: profileEligible,
          registered: true,
          listed: true,
          analytics_enabled: false,
          analytics_consented: false,
        },
      }),
    );
  });
  await page.route("**/api/matching/advertisers/?**", (route) =>
    route.fulfill(json({ advertisers: [brand], total: 1 })),
  );
  await page.route("**/api/matching/advertisers/synthetic-brand/", (route) =>
    route.fulfill(json({ advertiser: brand })),
  );
}

async function fill(page: Page) {
  await page.getByLabel("콘텐츠 아이디어", { exact: true }).fill("합성 제안 내용");
  await page.getByLabel("가능 일정 (선택)", { exact: true }).fill("다음 달");
  await page.getByRole("checkbox", { name: /제안 내용과 공개 채널/ }).check();
}

test("ineligible selected channels require explicit keyboard selection; sender, fee and retry payload stay pinned", async ({
  page,
}, info) => {
  await creatorFixture(page);
  for (const selected of ["paused", "no-price"]) {
    await page.goto(`${creatorUrl}/?tab=market&channel=${selected}`);
    await expect(
      page.getByText("제안할 채널을 직접 선택해 주세요.", { exact: false }),
    ).toBeVisible();
    await expect(
      page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }),
    ).toBeDisabled();
    const picker = page.getByRole("combobox", { name: /제안 채널/ });
    await picker.focus();
    await page.keyboard.press("Home");
    await page.keyboard.press("Enter");
    await expect(picker).toContainText("첫 번째 채널");
    await page
      .locator(".advertiser-row")
      .getByRole("button", { name: "포투런에 제안 접수" })
      .click();
    const dialog = page.getByRole("dialog", { name: /합성 접수 브랜드에 역제안/ });
    await expect(dialog.locator(".proposal-sender")).toContainText("첫 번째 채널");
    await expect(dialog.getByLabel("희망 보수", { exact: true })).toHaveValue("111111");
    await fill(page);
    await dialog.getByRole("button", { name: "닫기", exact: true }).click();
    await page.getByRole("button", { name: "계속 작성", exact: true }).click();
    await expect(dialog.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue(
      "합성 제안 내용",
    );
    await dialog.getByRole("button", { name: "닫기", exact: true }).click();
    await page.getByRole("button", { name: "변경 버리기", exact: true }).click();
  }
  const picker = page.getByRole("combobox", { name: /제안 채널/ });
  await picker.focus();
  await page.keyboard.press("End");
  await page.keyboard.press("Enter");
  await expect(picker).toContainText("두 번째 채널");
  await page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }).click();
  const dialog = page.getByRole("dialog", { name: /합성 접수 브랜드에 역제안/ });
  await expect(dialog.locator(".proposal-sender")).toContainText("두 번째 채널");
  await expect(dialog.getByLabel("희망 보수", { exact: true })).toHaveValue("222222");
  await expect(dialog.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue("");
  await fill(page);
  // A background URL selection changes the workspace, never the open sender snapshot.
  await page.evaluate(() => {
    const url = new URL(location.href);
    url.searchParams.set("channel", "a");
    history.replaceState(history.state, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(dialog.locator(".proposal-sender")).toContainText("두 번째 채널");
  await expect(dialog.getByLabel("희망 보수", { exact: true })).toHaveValue("222222");
  await page.screenshot({ path: info.outputPath("sender-composer.png"), fullPage: true });
  const sent: Record<string, unknown>[] = [];
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/matching/advertisers/synthetic-brand/pitch/", async (route) => {
    sent.push(route.request().postDataJSON());
    if (sent.length === 1) await gate;
    await route.abort();
  });
  await dialog.getByRole("button", { name: "포투런에 제안 접수" }).dblclick();
  await expect.poll(() => sent.length).toBe(1);
  release();
  await dialog.getByRole("button", { name: "전송 결과 다시 확인" }).click();
  await expect.poll(() => sent.length).toBe(2);
  expect(sent[1]).toEqual(sent[0]);
  expect(sent[0]).toMatchObject({
    channel_id: "b",
    creator_fee: 222222,
    expected_delivery_available: false,
  });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
});

test("single-channel composer names sender; fresh ineligible profile blocks submission without substituting", async ({
  page,
}) => {
  await creatorFixture(page, [channels[2]], false);
  await page.goto(`${creatorUrl}/?tab=market&channel=a`);
  await expect(page.getByRole("combobox", { name: /제안 채널/ })).toHaveCount(0);
  await page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }).click();
  const dialog = page.getByRole("dialog", { name: /합성 접수 브랜드에 역제안/ });
  await expect(dialog.locator(".proposal-sender")).toContainText("첫 번째 채널");
  await expect(dialog.getByRole("alert")).toContainText("이 채널은 현재 제안할 수 없습니다");
  await expect(dialog.getByRole("button", { name: "포투런에 제안 접수" })).toBeDisabled();
});

test("fresh server delivery eligibility overrides linked-account copy and reconsents when routing changes", async ({
  page,
}, info) => {
  await creatorFixture(page, [channels[2]]);
  let current = { ...brand, account_linked: true, delivery_available: false, eligible: false };
  await page.route("**/api/matching/advertisers/synthetic-brand/", (route) =>
    route.fulfill(json({ advertiser: current })),
  );
  await page.goto(`${creatorUrl}/?tab=market&channel=a`);
  await page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }).click();
  const dialog = page.getByRole("dialog", { name: /합성 접수 브랜드에 역제안/ });
  await expect(dialog.getByRole("button", { name: "포투런에 제안 접수" })).toBeDisabled();
  await expect(dialog.getByRole("alert")).toContainText("기업 정보를 확인 중");
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  current = { ...brand, account_linked: true, delivery_available: true, eligible: true };
  await page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }).click();
  await expect(dialog.getByRole("button", { name: "역제안 보내기" })).not.toHaveAttribute(
    "disabled",
    "",
  );
  await fill(page);
  await page.route("**/api/matching/advertisers/synthetic-brand/pitch/", (route) => {
    current = { ...brand, account_linked: false, delivery_available: false, eligible: true };
    return route.fulfill(
      json({ error: "PROPOSAL_ROUTE_CHANGED", detail: "제안 접수 경로가 변경되었습니다." }, 409),
    );
  });
  await dialog.getByRole("button", { name: "역제안 보내기" }).click();
  await expect(dialog.getByRole("button", { name: "포투런에 제안 접수" })).not.toHaveAttribute(
    "disabled",
    "",
  );
  await expect(dialog.getByRole("checkbox", { name: /제안 내용과 공개 채널/ })).not.toBeChecked();
  await expect(dialog.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue("합성 제안 내용");
  await page.screenshot({ path: info.outputPath("routing-reconsent.png"), fullPage: true });
});

test("disconnect after composer opens revalidates sender without losing authored fields", async ({
  page,
}, info) => {
  await creatorFixture(page, [channels[2]]);
  await page.goto(`${creatorUrl}/?tab=market&channel=a`);
  await page.locator(".advertiser-row").getByRole("button", { name: "포투런에 제안 접수" }).click();
  const dialog = page.getByRole("dialog", { name: /합성 접수 브랜드에 역제안/ });
  await fill(page);
  await dialog.getByLabel("희망 보수", { exact: true }).fill("345678");
  let refreshes = 0;
  await page.route("**/api/matching/channels/a/profile/", (route) => {
    refreshes++;
    return route.fulfill(
      refreshes === 1
        ? json({ error: "TRANSIENT_ERROR", detail: "합성 채널 확인 오류" }, 503)
        : json({ profile: { prices: { SIMPLE: 111111 }, eligible_for_pitch: false } }),
    );
  });
  await page.route("**/api/matching/advertisers/synthetic-brand/pitch/", (route) =>
    route.fulfill(json({ error: "VALIDATION_ERROR", detail: "채널을 다시 연결해 주세요." }, 400)),
  );
  await dialog.getByRole("button", { name: "포투런에 제안 접수" }).click();
  await expect(dialog.getByRole("alert")).toContainText("합성 채널 확인 오류");
  await page.screenshot({ path: info.outputPath("sender-revalidation-error.png"), fullPage: true });
  await dialog.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(
    dialog.getByText("이 채널은 현재 제안할 수 없습니다.", { exact: false }),
  ).toBeVisible();
  await expect(dialog.getByRole("button", { name: "포투런에 제안 접수" })).toBeDisabled();
  await expect(dialog.getByLabel("희망 보수", { exact: true })).toHaveValue("345678");
  await expect(dialog.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue("합성 제안 내용");
  await expect(dialog.getByLabel("가능 일정 (선택)", { exact: true })).toHaveValue("다음 달");
  await page.screenshot({ path: info.outputPath("sender-disconnected.png"), fullPage: true });
});

test("locked and stale access opens cost confirmation, existing chats continue, retries and rapid confirm stay explicit", async ({
  page,
}, info) => {
  await businessLogin(page);
  const original = await (
    await page.request.get(`${businessUrl}/api/business/creator-channels/`)
  ).json();
  const base = original.creators.find((row: { eligible?: boolean }) => row.eligible !== false);
  expect(base).toBeTruthy();
  const offers = await (await page.request.get(`${businessUrl}/api/business/offers/`)).json();
  const existing = offers.offers.find((offer: { room?: unknown }) => offer.room);
  expect(existing).toBeTruthy();
  let active = false,
    attempts = 0,
    confirms = 0;
  const wallet = {
    balance: 10,
    reserved: 0,
    enabled: true,
    writes_enabled: true,
    orders: [],
    refunds: [],
    entries: [],
    next_offset: null,
    review_required: false,
    payment_mode: "disabled",
    client_key: null,
    customer_key: "synthetic",
  };
  await page.route("**/api/business/credits/wallet/**", (route) => route.fulfill(json(wallet)));
  await page.route("**/api/business/creator-channels/**", (route) =>
    route.fulfill(
      json({
        ...original,
        total: 3,
        creators: [
          {
            ...base,
            title: "합성 잠긴 채널",
            contact_thread: null,
            my_proposal: null,
            access: {
              state: active ? "ACTIVE" : "LOCKED",
              expires_at: active ? new Date(Date.now() + 60000).toISOString() : null,
            },
          },
          {
            ...base,
            channel_id: "stale",
            title: "합성 만료 채널",
            contact_thread: null,
            my_proposal: null,
            access: { state: "ACTIVE", expires_at: "2020-01-01T00:00:00Z" },
          },
          {
            ...base,
            channel_id: "conversation",
            title: "합성 기존 대화",
            eligible: false,
            my_proposal: null,
            contact_thread: { kind: "offer", id: existing.id },
            access: { state: "EXPIRED", expires_at: null },
          },
        ],
      }),
    ),
  );
  const quote = {
    id: "synthetic-quote",
    expires_at: new Date(Date.now() + 600000).toISOString(),
    required_credits: 1,
    unlock_amount: 1000,
    advertising_total: base.price || 100000,
    excluded_count: 0,
    channels: [
      {
        channel_id: base.channel_id,
        title: "합성 잠긴 채널",
        ppl_type: base.ppl_type,
        price: base.price || 100000,
        eligible: true,
        charged: true,
        reason: null,
      },
    ],
  };
  await page.route("**/api/business/credits/unlock-quotes/", (route) => {
    attempts++;
    return route.fulfill(
      attempts === 1
        ? json({ error: "TRANSIENT_ERROR", detail: "합성 견적 오류" }, 503)
        : json({ quote }),
    );
  });
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    "**/api/business/credits/unlock-quotes/synthetic-quote/confirm/",
    async (route) => {
      confirms++;
      await gate;
      if (confirms === 1)
        await route.fulfill(
          json(
            { error: "QUOTE_EXPIRED", detail: "견적이 만료되었습니다. 새 견적을 확인해 주세요." },
            409,
          ),
        );
      else {
        active = true;
        await route.fulfill(json({ ok: true }));
      }
    },
  );
  await page.goto(`${businessUrl}/?tab=creators`);
  const row = page.locator(".creator-row").filter({ hasText: "합성 잠긴 채널" });
  const stale = page.locator(".creator-row").filter({ hasText: "합성 만료 채널" });
  const conversation = page.locator(".creator-row").filter({ hasText: "합성 기존 대화" });
  await expect(row.getByRole("button", { name: "제안하기" })).toHaveCount(0);
  await expect(stale.getByRole("button", { name: "이용권·비용 확인" })).toBeVisible();
  await expect(conversation.getByRole("button", { name: "대화 이어가기" })).toBeEnabled();
  await expect(conversation.getByRole("button", { name: "분석 이용권 확인" })).toBeVisible();
  await page.screenshot({ path: info.outputPath("locked-actions.png"), fullPage: true });
  const action = row.getByRole("button", { name: "이용권·비용 확인" });
  await action.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "채널 해제 확인" });
  await expect(dialog.getByRole("alert")).toContainText("합성 견적 오류");
  await page.screenshot({ path: info.outputPath("quote-error.png"), fullPage: true });
  await dialog.getByRole("button", { name: "다시 불러오기" }).click();
  await expect(dialog).toContainText("1크레딧 · 1,000원");
  await expect(page.getByLabel("제안 메시지", { exact: true })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("access-confirmation.png"), fullPage: true });
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  await expect(action).toBeFocused();
  await action.click();
  await dialog.getByRole("checkbox").check();
  await dialog.getByRole("button", { name: "1크레딧 사용하고 해제" }).dblclick();
  await expect.poll(() => confirms).toBe(1);
  release();
  await expect(dialog.getByRole("alert")).toContainText("견적이 만료");
  await page.screenshot({ path: info.outputPath("expired-quote.png"), fullPage: true });
  await dialog.getByRole("button", { name: "새 견적 확인" }).click();
  await dialog.getByRole("button", { name: "1크레딧 사용하고 해제" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row.getByRole("button", { name: "제안하기" })).toBeEnabled();
  expect(confirms).toBe(2);
  await conversation.getByRole("button", { name: "대화 이어가기" }).click();
  await expect(page).toHaveURL(new RegExp(`thread=offer%3A${existing.id}`));
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
});
