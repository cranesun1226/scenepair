import { expect, test, type Page } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";
import type { Advertiser, Inquiry, Offer } from "../src/lib/matching-api";

async function preparePitch(page: Page) {
  await creatorLogin(page);
  const session = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  const { offers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/offers/`)
  ).json()) as { offers: Offer[] };
  for (const offer of offers.filter(
    (o) => o.advertiser.name === "QA 조사 브랜드" && !o.closed_at,
  )) {
    const response = await page.request.post(
      `${creatorUrl}/api/matching/offers/${offer.id}/action/`,
      { headers: { "X-CSRFToken": session.csrf_token }, data: { action: "withdraw" } },
    );
    expect(response.ok()).toBeTruthy();
  }
  const { inquiries } = (await (
    await page.request.get(`${creatorUrl}/api/matching/inquiries/`)
  ).json()) as { inquiries: Inquiry[] };
  for (const inquiry of inquiries.filter(
    (item) => item.company_name === "QA 조사 브랜드" && item.open,
  )) {
    const response = await page.request.post(
      `${creatorUrl}/api/matching/inquiries/${inquiry.id}/room/close/`,
      { headers: { "X-CSRFToken": session.csrf_token }, data: {} },
    );
    expect(response.ok()).toBeTruthy();
  }
  await page.goto(`${creatorUrl}/?tab=market`);
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "제안하기", exact: true }).click();
  return page.getByRole("dialog", { name: /역제안/ });
}

async function fillPitch(page: Page) {
  await page
    .getByLabel("콘텐츠 아이디어", { exact: true })
    .fill("제품 사용 장면을 소개하는 콘텐츠");
  await page.getByLabel("가능 일정 (선택)", { exact: true }).fill("다음 달 촬영 가능");
  await page.getByRole("checkbox", { name: /제안 내용과 공개 채널/ }).check();
  await expect(page.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue(
    "제품 사용 장면을 소개하는 콘텐츠",
  );
  await expect(page.getByLabel("가능 일정 (선택)", { exact: true })).toHaveValue(
    "다음 달 촬영 가능",
  );
}

test("advertiser discovery shows external links without company expansion", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(
    `${creatorUrl}/?tab=market&opportunity=campaign:old&budget_min=999&sort=budget_desc&ppl=SIMPLE`,
  );
  await expect(page.getByRole("heading", { name: "광고주 탐색" })).toBeVisible();
  await expect(page.locator(".campaign-row,.fee-range,.campaign-picker")).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "가입 광고주" })).toHaveCount(0);
  await expect.poll(() => new URL(page.url()).searchParams.has("budget_min")).toBe(false);
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(row.getByRole("button", { name: /기업 보기|기업 접기/ })).toHaveCount(0);
  await expect(row.getByRole("link", { name: /공식 사이트/ })).toHaveAttribute("target", "_blank");
  // 격리 QA의 YouTube 목적별 공개 승인은 기본 off다. 공식 사이트는 보이고 PPL 링크는 숨긴다.
  await expect(row.getByRole("link", { name: /최근 PPL/ })).toHaveCount(0);
  const filter = page.getByRole("button", { name: "필터", exact: true });
  if (await filter.isVisible()) await filter.click();
  await page.getByRole("button", { name: "진행 중 제외 안내" }).click();
  await expect(page.getByRole("tooltip")).toContainText("내 계정의 모든 채널");
});

test("reverse pitch receives without claiming delivery and leaves channel prices unchanged", async ({
  page,
}) => {
  const dialog = await preparePitch(page);
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const advertiser = advertisers.find((item) => item.name === "QA 조사 브랜드")!;
  await expect(dialog.getByLabel("희망 보수", { exact: true })).not.toHaveValue("");
  await dialog.getByLabel("희망 보수", { exact: true }).fill("1234567");
  await fillPitch(page);
  await dialog.getByRole("button", { name: "제안하기" }).click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  await expect(page.locator(".chat-main-header")).toContainText("진행 전");
  const { offers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/offers/`)
  ).json()) as { offers: Offer[] };
  const offer = offers.find((item) => item.advertiser.id === advertiser.id && !item.closed_at)!;
  expect(offer.creator_fee).toBe(1234567);
  expect(offer.delivered_at).toBeNull();
  expect(offer.expires_at).toBeNull();
  expect(offer.member_ready).toBe(false);
  expect(offer.shared_fields).toEqual([]);
  expect(offer.reports).toEqual({});
  await page.goto(`${creatorUrl}/?tab=market`);
  await expect(
    page
      .locator(".advertiser-row")
      .filter({ hasText: "QA 조사 브랜드" })
      .getByRole("button", { name: "대화 이어가기" }),
  ).toBeVisible();
});

test("pitch protects edits and manually retries a lost response with the same request", async ({
  page,
}) => {
  const dialog = await preparePitch(page);
  await fillPitch(page);
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  const guard = page.getByRole("dialog", { name: "저장하지 않은 변경사항" });
  await expect(guard).toBeVisible();
  await guard.getByRole("button", { name: "계속 작성" }).click();
  await expect(page.getByLabel("콘텐츠 아이디어", { exact: true })).toHaveValue(
    "제품 사용 장면을 소개하는 콘텐츠",
  );
  const sent: unknown[] = [];
  let releaseFirst!: () => void;
  const firstResponse = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  await page.route("**/api/matching/advertisers/*/pitch/", async (route) => {
    sent.push(route.request().postDataJSON());
    const response = await route.fetch();
    if (sent.length === 1) {
      await firstResponse;
      await route.abort();
    } else await route.fulfill({ response });
  });
  const sendWidth = (await dialog.getByRole("button", { name: "제안하기" }).boundingBox())!.width;
  await dialog.getByRole("button", { name: "제안하기" }).dblclick();
  await expect(dialog.getByRole("button", { name: "접수 중…" })).toBeDisabled();
  await expect.poll(() => sent.length).toBe(1);
  releaseFirst();
  await expect(dialog.getByRole("button", { name: "전송 결과 다시 확인" })).toBeVisible();
  expect(
    Math.abs(
      (await dialog.getByRole("button", { name: "전송 결과 다시 확인" }).boundingBox())!.width -
        sendWidth,
    ),
  ).toBeLessThanOrEqual(1);
  expect(sent).toHaveLength(1);
  await dialog.getByRole("button", { name: "전송 결과 다시 확인" }).click();
  await expect(page).toHaveURL(/thread=offer%3A/);
  expect(sent).toHaveLength(2);
  expect(sent[1]).toEqual(sent[0]);
});

test("advertiser console has one profile and sends proposals without a campaign selector", async ({
  page,
}) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company&companyTab=requests`);
  await expect(page.getByRole("tab", { name: "내 의뢰" })).toHaveCount(0);
  await expect(page.locator(".company-info-summary")).toContainText("QA 승인 광고주");
  await page.goto(`${businessUrl}/?tab=creators`);
  const row = page.locator(".creator-row").first();
  await row.getByRole("button", { name: /대화 이어가기|제안하기/ }).click();
  if (await page.getByRole("button", { name: "제안 보내기", exact: true }).isVisible()) {
    await expect(page.locator(".campaign-picker")).toHaveCount(0);
    await expect(page.getByLabel("제안 메시지", { exact: true })).toBeVisible();
  } else if (new URL(page.url()).searchParams.get("thread")?.startsWith("draft:")) {
    await expect(page.getByLabel("제안 메시지", { exact: true })).toBeVisible();
    await expect(page.locator(".campaign-picker")).toHaveCount(0);
  } else await expect(page).toHaveURL(/thread=offer%3A/);
});

test("advertiser rows remain readable with keyboard, reduced motion and high contrast", async ({
  page,
  isMobile,
  browserName,
}) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=market`);
  await page.emulateMedia({ reducedMotion: "reduce", forcedColors: "active" });
  const row = page.locator(".advertiser-row").first();
  const action = row.getByRole("button", { name: /제안하기|대화 이어가기/ });
  await expect(action).toBeEnabled();
  const website = row.getByRole("link", { name: "공식 사이트" });
  await website.focus();
  await expect(website).toBeFocused();
  await expect(row.getByRole("link", { name: /PPL/ })).toHaveCount(0);
  await page.keyboard.press(browserName === "webkit" ? "Alt+Tab" : "Tab");
  await expect(row.getByRole("button", { name: /상세 보기/ })).toBeFocused();
  await page.keyboard.press(browserName === "webkit" ? "Alt+Tab" : "Tab");
  await expect(action).toBeFocused();
  const border = await row.evaluate((element) =>
    parseFloat(getComputedStyle(element).borderBottomWidth),
  );
  expect(border).toBeLessThanOrEqual(1);
  if (isMobile) await action.tap();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
  ).toBeLessThanOrEqual(1);
});

test("역제안은 동의 전 클릭·키보드·직접 제출을 안내로 처리한다", async ({ page }) => {
  const dialog = await preparePitch(page);
  const send = dialog.getByRole("button", { name: "제안하기" });
  const consent = dialog.getByRole("checkbox", { name: /제안 내용과 공개 채널/ });
  const notice = dialog.locator(".proposal-consent-notice");
  await expect(dialog.getByLabel("희망 보수", { exact: true })).not.toHaveValue("");
  await expect(send).toHaveAttribute("aria-disabled", "true");
  expect(await send.evaluate((element: HTMLButtonElement) => element.disabled)).toBe(false);
  await expect(dialog.getByText("기업 확인 후 공유할 분석 자료")).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: /최근 28일/ })).toHaveCount(0);
  const requests: unknown[] = [];
  await page.route("**/api/matching/advertisers/*/pitch/", async (route) => {
    requests.push(route.request().postDataJSON());
    await route.fulfill({ status: 400, json: { error: { message: "전송하지 않아야 합니다." } } });
  });
  const relativeTop = () =>
    send.evaluate(
      (element) =>
        element.getBoundingClientRect().top -
        element.closest(".proposal-actions")!.getBoundingClientRect().top,
    );
  const before = await relativeTop();
  for (const action of [
    () => send.click({ force: true }),
    async () => {
      await send.focus();
      await page.keyboard.press("Enter");
    },
    async () => {
      await send.focus();
      await page.keyboard.press("Space");
    },
    () => dialog.locator("form").evaluate((element: HTMLFormElement) => element.requestSubmit()),
  ]) {
    await action();
    await expect(notice).toHaveText("위의 전달 동의에 체크해 주세요.");
    await expect(consent).toBeFocused();
    expect(requests).toHaveLength(0);
    expect(Math.abs((await relativeTop()) - before)).toBeLessThanOrEqual(1);
  }
  await consent.check();
  await expect(send).not.toHaveAttribute("aria-disabled", "true");
  await expect(notice).toBeEmpty();
  await send.click();
  await expect(dialog.getByLabel("콘텐츠 아이디어", { exact: true })).toBeFocused();
  expect(requests).toHaveLength(0);
  await consent.uncheck();
  await expect(send).toHaveAttribute("aria-disabled", "true");
});

test("문의에서 역제안으로 전환할 때도 전달 동의와 빈 공유 항목을 사용한다", async ({ page }) => {
  const dialog = await preparePitch(page);
  const feeInput = dialog.getByLabel("희망 보수", { exact: true });
  await expect(feeInput).not.toHaveValue("");
  const channelId = (await feeInput.getAttribute("id"))!.replace("proposal-fee-", "");
  await dialog.getByRole("button", { name: "닫기", exact: true }).click();
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const advertiser = advertisers.find((item) => item.name === "QA 조사 브랜드")!;
  const session = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  const started = await page.request.post(`${creatorUrl}/api/matching/inquiries/start/`, {
    headers: { "X-CSRFToken": session.csrf_token },
    data: {
      channel_id: channelId,
      advertiser_id: advertiser.id,
      ppl_type: "PLANNED",
      text: "제품 소개 협업을 문의합니다",
      client_key: crypto.randomUUID(),
    },
  });
  expect(started.ok()).toBeTruthy();
  const { thread } = await started.json();
  expect(thread.kind).toBe("inquiry");
  const id = thread.id as string;
  await page.goto(`${creatorUrl}/?tab=workspace&thread=inquiry:${id}`);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeVisible();
  const openTerms = page.getByRole("button", { name: "협업 조건 정리", exact: true });
  if ((page.viewportSize()?.width || 0) <= 920) await openTerms.click();
  const panel = page.getByRole("dialog", { name: "협업 관리", exact: true });
  await expect(panel).toBeVisible();
  const terms = panel
    .locator("details.management-section")
    .filter({ has: page.locator("summary").filter({ hasText: /^협업 조건 정리$/ }) });
  if (!(await terms.evaluate((node) => (node as HTMLDetailsElement).open)))
    await terms.locator(":scope > summary").click();
  await expect(panel.locator(".creator-proposal")).toBeVisible();
  const send = panel.getByRole("button", { name: "제안하기" });
  await expect(send).toHaveAttribute("aria-disabled", "true");
  await expect(panel.getByText("기업 확인 후 공유할 분석 자료")).toHaveCount(0);
  await fillPitch(page);
  const requests: URL[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/api/"))
      requests.push(new URL(request.url()));
  });
  const sent = page.waitForRequest(`**/api/matching/inquiries/${id}/convert/`);
  await send.click();
  expect((await sent).postDataJSON()).toMatchObject({ shared_fields: [], delivery_consent: true });
  await expect(page).toHaveURL(/thread=offer%3A/);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
  const selected = new URL(page.url()).searchParams.get("thread");
  expect(
    requests.some(
      (url) => url.pathname.endsWith("/workspace/") && url.searchParams.get("thread") === selected,
    ),
  ).toBe(true);
  expect(
    requests.filter(
      (url) =>
        url.pathname.endsWith("/auth/me/") ||
        (url.pathname.endsWith("/workspace/") &&
          url.searchParams.get("thread") === `inquiry:${id}`),
    ),
  ).toHaveLength(0);
  const oldSummary = await page.request.get(
    `${creatorUrl}/api/matching/workspace/?thread=inquiry:${id}`,
  );
  expect(oldSummary.status()).toBe(404);
});

test("역제안 폼은 실제 너비에 따라 2열·1열로 배치한다", async ({ page }, info) => {
  const dialog = await preparePitch(page);
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const form = dialog.locator(".creator-proposal");
    const type = dialog.getByRole("combobox");
    const fee = dialog.getByLabel("희망 보수", { exact: true });
    await expect(fee).not.toHaveValue("");
    const formBox = (await form.boundingBox())!;
    const typeBox = (await type.boundingBox())!;
    const feeBox = (await fee.boundingBox())!;
    if (formBox.width >= 600) {
      expect(Math.abs(typeBox.y - feeBox.y)).toBeLessThanOrEqual(1);
      expect(feeBox.x).toBeGreaterThan(typeBox.x + typeBox.width);
    } else {
      expect(feeBox.y).toBeGreaterThan(typeBox.y + typeBox.height);
      expect(Math.abs(feeBox.x - typeBox.x)).toBeLessThanOrEqual(1);
    }
    const idea = (await dialog.getByLabel("콘텐츠 아이디어", { exact: true }).boundingBox())!;
    expect(Math.abs(idea.width - formBox.width)).toBeLessThanOrEqual(1);
    const send = (await dialog.getByRole("button", { name: "제안하기" }).boundingBox())!;
    if (formBox.width < 600) expect(Math.abs(send.width - formBox.width)).toBeLessThanOrEqual(1);
    else expect(Math.abs(send.x + send.width - formBox.x - formBox.width)).toBeLessThanOrEqual(1);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    await dialog.screenshot({ path: info.outputPath(`proposal-${width}.png`) });
  }
});

test("이전 기업 링크는 기업명 검색과 기본 외부 링크로 이어진다", async ({ page }) => {
  await creatorLogin(page);
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const advertiser = advertisers.find((item) => item.name === "QA 승인 광고주")!;
  await page.route("**/api/matching/companies/42/", (route) =>
    route.fulfill({ json: { advertiser } }),
  );
  await page.goto(`${creatorUrl}/?tab=market&opportunity=company:42`);
  await expect(page.getByRole("group", { name: "광고주 목록", exact: true })).toHaveAttribute(
    "aria-busy",
    "false",
  );
  await expect(page.getByLabel("기업 검색")).toHaveValue("QA 승인 광고주");
  const row = page.locator(".advertiser-row").filter({ hasText: "QA 승인 광고주" });
  await expect(row.getByRole("link", { name: "공식 사이트" })).toBeVisible();
  await expect(page.getByRole("button", { name: /기업 보기|기업 접기/ })).toHaveCount(0);
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("QA 승인 광고주");
});

test("외부 링크는 최신 영상·누락 정보·안전하지 않은 주소를 구분한다", async ({ page }, info) => {
  await creatorLogin(page);
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const original = advertisers.find((item) => item.name === "QA 조사 브랜드")!;
  const video = {
    source: "YOUTUBE",
    source_label: "YouTube",
    url: "https://www.youtube.com/watch?v=ABCDEFGHIJK",
    title: "합성 PPL 영상",
    channel_name: "합성 QA 채널",
    published_on: "2026-09-01",
    checked_on: "2026-09-02",
  };
  const longTitle = "제품 사용기를 비교하는 긴 PPL 영상 제목 ".repeat(15).trim();
  const description =
    "운동과 일상의 회복을 돕는 제품을 만드는 브랜드입니다. 실제 제품의 사용 경험과 생활 속 변화를 구체적으로 보여주는 콘텐츠로 인플루언서와의 협업 가능성을 살펴볼 수 있습니다. 제품 특징과 사용 대상을 확인하고 내 채널에 맞는 아이디어를 제안해 보세요.";
  const rows: Advertiser[] = [
    {
      ...original,
      description,
      products: "건강·생활 제품",
      logo_url: `${creatorUrl}/missing-test-logo.webp`,
      evidence: [
        {
          ...video,
          source: "TRANSPARENCY",
          title: "영상이 아닌 광고 근거",
          published_on: "2026-09-28",
        },
        { ...video, title: "오래된 영상", published_on: "2026-08-01", checked_on: "2026-09-28" },
        { ...video, title: longTitle, published_on: "2026-09-01", checked_on: "2026-09-02" },
        { ...video, title: "게시일 없는 영상", published_on: null, checked_on: "2026-09-28" },
        { ...video, url: "javascript:alert(1)", title: "잘못된 주소", published_on: "2026-09-28" },
      ],
    },
    {
      ...original,
      id: "11111111-1111-4111-8111-111111111111",
      name: "게시일·제목 없는 기업",
      website: "/relative",
      evidence: [{ ...video, title: "", published_on: null }],
    },
    {
      ...original,
      id: "22222222-2222-4222-8222-222222222222",
      name: "사이트만 있는 기업",
      evidence: [],
    },
    {
      ...original,
      id: "33333333-3333-4333-8333-333333333333",
      name: "유효한 링크 없는 기업",
      website: "javascript:alert(1)",
      evidence: [{ ...video, url: "https://user:secret@example.test" }],
    },
  ];
  await page.route("**/missing-test-logo.webp", (route) =>
    route.fulfill({ status: 404, body: "" }),
  );
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) =>
    route.fulfill({ json: { advertisers: rows, total: rows.length } }),
  );
  await page.goto(`${creatorUrl}/?tab=market`);
  const latest = page.locator(".advertiser-row").filter({ hasText: "QA 조사 브랜드" });
  await expect(
    latest.getByRole("link", { name: `최근 PPL: ${longTitle}`, exact: true }),
  ).toBeVisible();
  await expect(latest.getByRole("link")).toHaveCount(2);
  await expect(latest.locator(".advertiser-products")).toHaveText(description);
  await expect(latest.locator(".advertiser-products")).toHaveCSS("-webkit-line-clamp", "2");
  await expect(latest.locator('.discovery-avatar[data-image-state="fallback"]')).toContainText(
    "로고 없음",
  );
  await expect(page.locator(".advertiser-directory-notice")).toHaveCount(0);
  // Approved UI removed the global notice; official rows and proposal modals retain their own notices.
  await expect(latest).not.toContainText("운영팀 등록");
  await expect(latest).not.toContainText("계정 미연결");
  await expect(latest).not.toContainText("현재 협업 의사는 확인되지");
  const missing = page.locator(".advertiser-row").filter({ hasText: "게시일·제목 없는 기업" });
  await expect(
    missing.getByRole("link", { name: "PPL 영상: YouTube 영상", exact: true }),
  ).toBeVisible();
  await expect(
    missing.getByRole("link", { name: "PPL 영상: YouTube 영상", exact: true }),
  ).toHaveText("PPL 사례↗");
  await expect(missing.getByRole("link")).toHaveCount(1);
  await expect(
    page.locator(".advertiser-row").filter({ hasText: "사이트만 있는 기업" }).getByRole("link"),
  ).toHaveCount(1);
  await expect(
    page.locator(".advertiser-row").filter({ hasText: "유효한 링크 없는 기업" }).getByRole("link"),
  ).toHaveCount(0);
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
    ).toBeLessThanOrEqual(1);
    const action = (await latest
      .getByRole("button", { name: "제안하기", exact: true })
      .boundingBox())!;
    const row = (await latest.boundingBox())!;
    expect(action.x).toBeGreaterThanOrEqual(row.x);
    expect(action.x + action.width).toBeLessThanOrEqual(row.x + row.width);
    expect(action.y).toBeGreaterThanOrEqual(row.y);
    expect(action.y + action.height).toBeLessThanOrEqual(row.y + row.height);
    const website = (await latest.getByRole("link", { name: "공식 사이트" }).boundingBox())!;
    const ppl = (await latest
      .getByRole("link", { name: `최근 PPL: ${longTitle}`, exact: true })
      .boundingBox())!;
    expect(ppl.y).toBeGreaterThanOrEqual(website.y);
    expect(ppl.x + ppl.width).toBeLessThanOrEqual(
      (await latest.boundingBox())!.x + (await latest.boundingBox())!.width,
    );
    const details = (await latest.getByRole("button", { name: /상세 보기/ }).boundingBox())!;
    for (const link of [website, ppl, details]) {
      expect(link.y).toBeGreaterThanOrEqual(row.y);
      expect(link.y + link.height).toBeLessThanOrEqual(row.y + row.height);
      expect(
        action.x + action.width <= link.x + 1 ||
          link.x + link.width <= action.x + 1 ||
          action.y + action.height <= link.y + 1 ||
          link.y + link.height <= action.y + 1,
      ).toBe(true);
    }
    await page.screenshot({
      path: info.outputPath(`advertiser-links-${width}.png`),
      fullPage: true,
    });
  }
});

test("대화에서 돌아오면 탐색 검색·페이지·스크롤을 복원한다", async ({ page }) => {
  await creatorLogin(page);
  const { advertisers } = (await (
    await page.request.get(`${creatorUrl}/api/matching/advertisers/`)
  ).json()) as { advertisers: Advertiser[] };
  const contact = advertisers.find((item) => item.contact_thread)!;
  expect(contact).toBeTruthy();
  const pages = [0, 1].map((offset) =>
    Array.from({ length: 20 }, (_, index) =>
      index === 19
        ? contact
        : {
            ...contact,
            id: crypto.randomUUID(),
            name: `QA 목록 ${offset * 20 + index + 1}`,
            contact_thread: null,
          },
    ),
  );
  await page.route(/\/api\/matching\/advertisers\/\?/, (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get("offset"));
    return route.fulfill({ json: { advertisers: pages[offset / 20], total: 40 } });
  });
  await page.goto(`${creatorUrl}/?tab=market&q=QA&hide=1`);
  await expect(page.locator(".advertiser-row")).toHaveCount(20);
  await page.getByRole("button", { name: "다음", exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("page")).toBe("2");
  await expect(page.getByRole("group", { name: "광고주 목록", exact: true })).toHaveAttribute(
    "aria-busy",
    "false",
  );
  await expect(page.locator(".advertiser-row").nth(18)).toContainText("QA 목록 39");
  const chat = page
    .locator(".advertiser-row")
    .last()
    .getByRole("button", { name: "대화 이어가기" });
  await chat.scrollIntoViewIfNeeded();
  const scrollTop = () =>
    page.evaluate(() => {
      const main = document.querySelector<HTMLElement>(".console--with-context .console-main");
      return main && ["auto", "scroll"].includes(getComputedStyle(main).overflowY)
        ? main.scrollTop
        : window.scrollY;
    });
  const top = await scrollTop();
  expect(top).toBeGreaterThan(0);
  await chat.click();
  await expect(page).toHaveURL(/tab=workspace/);
  await page.goBack();
  await expect(page.locator(".advertiser-row")).toHaveCount(20);
  await expect(page.getByLabel("기업 검색")).toHaveValue("QA");
  await expect.poll(async () => Math.abs((await scrollTop()) - top)).toBeLessThanOrEqual(2);
  const filter = page.getByRole("button", { name: "필터", exact: true });
  if (await filter.isVisible()) await filter.click();
  await expect(page.getByRole("checkbox", { name: "진행 중 제외", exact: true })).toBeChecked();
  if (await filter.isVisible())
    await page.getByRole("button", { name: "탐색 조건 닫기", exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("page")).toBe("2");
  await page.goBack();
  await expect.poll(() => new URL(page.url()).searchParams.has("page")).toBe(false);
});

test("기본 확인은 필요한 문서만 명시적으로 저장하고 현재 탐색 위치로 돌아온다", async ({
  page,
}) => {
  for (const role of ["creator", "business"] as const) {
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    const origin = role === "creator" ? creatorUrl : businessUrl;
    const tab = role === "creator" ? "market" : "creators";
    const heading = role === "creator" ? "광고주 탐색" : "인플루언서 탐색";
    const session = await (
      await page.request.get(
        `${origin}/api/${role === "creator" ? "auth/me/" : "business/auth/me/"}`,
      )
    ).json();
    const terms = session.legal_state.documents.terms;
    const endpoint = `${origin}/api/account/legal-acceptances/`;
    const headers = { "X-CSRFToken": session.csrf_token };
    // 이 테스트는 scripts/test-e2e의 합성 계정과 독립 DB에서만 실행한다.
    const pending = await page.request.post(endpoint, {
      headers,
      data: { documents: { terms: { ...terms, accepted: false } } },
    });
    expect(pending.ok()).toBeTruthy();
    try {
      const submitted: Record<string, unknown>[] = [];
      page.on("request", (request) => {
        if (request.url() === endpoint && request.method() === "POST")
          submitted.push(request.postDataJSON());
      });
      await page.goto(`${origin}/?tab=${tab}&q=QA`);
      await expect(page).toHaveURL(/\/signup\/complete\?/);
      await expect(page.getByRole("heading", { name: heading })).toHaveCount(0);
      await expect(page.locator(".chat-panel")).toHaveCount(0);
      await expect(page.getByRole("heading", { name: "가입 확인 마무리" })).toBeVisible();
      expect((await (await page.request.get(endpoint)).json()).required).toEqual(["terms"]);
      const form = page.locator(".legal-required-form");
      await expect(form.getByRole("checkbox")).toHaveCount(1);
      await expect(form.getByRole("checkbox")).not.toBeChecked();
      expect(submitted).toHaveLength(0);
      await form.getByRole("button", { name: "확인하고 계속하기" }).click();
      expect(submitted).toHaveLength(0);
      await form.getByRole("checkbox").check();
      await form.getByRole("button", { name: "확인하고 계속하기" }).click();
      await expect(page.getByRole("heading", { name: heading })).toBeVisible();
      await expect(page.locator(".legal-required-form")).toHaveCount(0);
      expect(submitted).toEqual([{ documents: { terms: { ...terms, accepted: true } } }]);
      expect(new URL(page.url()).searchParams.get("q")).toBe("QA");
      expect(new URL(page.url()).searchParams.get("tab")).toBe(tab);
    } finally {
      await page.request.post(endpoint, {
        headers,
        data: { documents: { terms: { ...terms, accepted: true } } },
      });
    }
  }
});

test("기존 회원 로그인 경로는 가입 체크를 반복하지 않는다", async ({ page }) => {
  await page.goto(creatorUrl);
  await expect(page.locator('input[name="age_confirmed"]')).toHaveCount(1);
  await expect(page.locator('input[name="terms_accepted"]')).toHaveCount(1);
  await page.getByRole("button", { name: "기존 회원 로그인" }).click();
  await expect(
    page.locator(
      'input[name="age_confirmed"],input[name="terms_accepted"],input[name="legal_acceptances"]',
    ),
  ).toHaveCount(0);
  await expect(page.getByRole("button", { name: "카카오로 로그인", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "가입하기", exact: true }).click();
  await expect(page.locator('input[name="age_confirmed"]')).not.toBeChecked();
  await expect(page.locator('input[name="terms_accepted"]')).not.toBeChecked();
});

for (const role of ["creator", "business"] as const) {
  test(`${role}: 열린 콘솔의 동의 철회는 현재 문서에서 차단하고 새로고침 후에도 명시적 동의만 저장한다`, async ({
    page,
  }, info) => {
    await (role === "creator" ? creatorLogin(page) : businessLogin(page));
    // 이미 열린 콘솔의 복귀 위치를 검사하므로 초기 채널 URL 설정까지 기다린다.
    await page.waitForLoadState("networkidle");
    const origin = role === "creator" ? creatorUrl : businessUrl;
    const session = await (
      await page.request.get(
        `${origin}/api/${role === "creator" ? "auth/me/" : "business/auth/me/"}`,
      )
    ).json();
    const terms = session.legal_state.documents.terms;
    const endpoint = `${origin}/api/account/legal-acceptances/`;
    const headers = { "X-CSRFToken": session.csrf_token };
    const target = new URL(page.url()).pathname + new URL(page.url()).search;
    const pending = await page.request.post(endpoint, {
      headers,
      data: { documents: { terms: { ...terms, accepted: false } } },
    });
    expect(pending.ok()).toBeTruthy();
    try {
      const submitted: unknown[] = [];
      page.on("request", (request) => {
        if (request.url() === endpoint && request.method() === "POST")
          submitted.push(request.postDataJSON());
      });
      await expect(page.getByRole("heading", { name: "가입 확인 마무리" })).toBeVisible({
        timeout: 35000,
      });
      expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe(target);
      await expect(page.locator(".chat-panel")).toHaveCount(0);
      await expect(page.locator(".legal-required-form").getByRole("checkbox")).not.toBeChecked();
      expect(submitted).toEqual([]);
      await page.screenshot({
        path: info.outputPath(`${role}-inline-consent.png`),
        fullPage: true,
      });
      await page.reload();
      await expect(page).toHaveURL(/\/signup\/complete\?/);
      expect(new URL(page.url()).searchParams.get("next")).toBe(target);
      const form = page.locator(".legal-required-form");
      await expect(form.getByRole("checkbox")).toHaveCount(1);
      await expect(form.getByRole("checkbox")).not.toBeChecked();
      await form.getByRole("button", { name: "확인하고 계속하기" }).click();
      expect(submitted).toEqual([]);
      await form.getByRole("checkbox").check();
      await form.getByRole("button", { name: "확인하고 계속하기" }).click();
      await expect(page.locator(".chat-panel input[aria-label='채팅 검색']")).toHaveCount(1);
      expect(submitted).toEqual([{ documents: { terms: { ...terms, accepted: true } } }]);
      expect((await (await page.request.get(endpoint)).json()).required).toEqual([]);
    } finally {
      await page.request.post(endpoint, {
        headers,
        data: { documents: { terms: { ...terms, accepted: true } } },
      });
    }
  });
}

test("creator: 동의 재확인 실패는 이전 콘솔을 숨기고 실제 문서 조회를 재시도한다", async ({
  page,
}, info) => {
  await creatorLogin(page);
  const session = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  const terms = session.legal_state.documents.terms;
  const endpoint = `${creatorUrl}/api/account/legal-acceptances/`;
  const headers = { "X-CSRFToken": session.csrf_token };
  const sessionEndpoint = `${creatorUrl}/api/auth/me/`;
  await page.route(sessionEndpoint, (route) =>
    route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } }),
  );
  expect(
    (
      await page.request.post(endpoint, {
        headers,
        data: { documents: { terms: { ...terms, accepted: false } } },
      })
    ).ok(),
  ).toBeTruthy();
  try {
    await expect(page.getByRole("heading", { name: "가입 확인 마무리" })).toBeVisible({
      timeout: 35000,
    });
    await expect(page.getByRole("button", { name: "다시 확인하기", exact: true })).toBeVisible();
    await expect(page.getByRole("main")).toHaveCount(1);
    await expect(page.locator(".chat-panel,.console-sidebar")).toHaveCount(0);
    await expect(page.locator(".legal-required-form")).toHaveCount(0);
    await page.screenshot({
      path: info.outputPath("creator-consent-recheck-failure.png"),
      fullPage: true,
    });
    await page.unroute(sessionEndpoint);
    await page.getByRole("button", { name: "다시 확인하기", exact: true }).click();
    const form = page.locator(".legal-required-form");
    await expect(form.getByRole("checkbox")).toHaveCount(1);
    await expect(form.getByRole("checkbox")).not.toBeChecked();
    await expect(page.locator(".chat-panel,.console-sidebar")).toHaveCount(0);
  } finally {
    await page.unroute(sessionEndpoint);
    await page.request.post(endpoint, {
      headers,
      data: { documents: { terms: { ...terms, accepted: true } } },
    });
  }
});
