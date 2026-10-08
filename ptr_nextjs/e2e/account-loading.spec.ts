import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl } from "./qa";

test("계정 변경은 광고주 초안·편집 보호창을 폐기하고 새 계정 값만 전송한다", async ({ page }) => {
  await businessLogin(page);
  for (const width of [320, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto(`${businessUrl}/?tab=company`);
    await expect(page.locator(".company-info-summary:visible")).toBeVisible();
    const original = await (await page.request.get(`${businessUrl}/api/business/auth/me/`)).json();
    const next = {
      ...original,
      csrf_token: "synthetic-business-b",
      user: { name: "Synthetic B user" },
      contact: { ...original.contact, email: "b@example.test" },
      business: {
        ...original.business,
        name: "Synthetic business B",
        website: "https://b.example.test",
        pending_website: "",
        representative: "Synthetic B contact",
        contact_phone: "010-2222-3333",
        contact_email: "b@example.test",
        description: "Synthetic B description",
        products: "Synthetic B products",
        legal_verification: {
          ...original.business.legal_verification,
          registration_number: "2222222222",
          registered_representative: "Synthetic B representative",
        },
      },
    };
    await page.getByRole("button", { name: "정보 수정", exact: true }).click();
    await page.getByLabel("광고주명", { exact: true }).fill("SYNTHETIC_A_PRIVATE_DRAFT");
    await page.getByLabel("기업 소개", { exact: false }).fill("SYNTHETIC_A_PRIVATE_DESCRIPTION");
    if (width < 921) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    await page.getByRole("button", { name: "탐색", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toBeVisible();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/business/auth/me/", async (route) => {
      await gate;
      await route.fulfill({ json: next });
    });
    await page.evaluate(() =>
      window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "SESSION_CHANGED" })),
    );
    await expect(page.locator(".session-loading:visible")).toBeVisible();
    await expect(page.locator(".profile-form:visible")).toHaveCount(0);
    await expect(page.getByRole("dialog", { name: "저장하지 않은 변경사항" })).toHaveCount(0);
    release();
    await expect(
      page.getByRole("heading", { name: "Synthetic business B", exact: true }),
    ).toBeVisible();
    await expect(page.locator(".profile-form")).toHaveCount(0);
    await page.getByRole("button", { name: "정보 수정", exact: true }).click();
    for (const [label, value] of [
      ["광고주명", next.business.name],
      ["광고주 사이트", next.business.website],
      ["담당자 이름", next.business.representative],
      ["담당자 전화번호", next.business.contact_phone],
      ["담당자 이메일", next.business.contact_email],
      ["기업 소개", next.business.description],
      ["주요 사업·제품", next.business.products],
      ["사업자등록번호", next.business.legal_verification.registration_number],
      ["등록상 대표자", next.business.legal_verification.registered_representative],
    ])
      await expect(page.locator(".profile-form").getByLabel(label, { exact: false })).toHaveValue(
        value,
      );
    let sent: { body: Record<string, unknown>; csrf: string } | undefined;
    await page.route("**/api/business/profile/", async (route) => {
      sent = {
        body: route.request().postDataJSON(),
        csrf: route.request().headers()["x-csrftoken"],
      };
      await route.fulfill({ status: 400, json: { error: "SYNTHETIC_TEST_DONE" } });
    });
    await page.getByRole("button", { name: "변경 저장", exact: true }).click();
    await expect.poll(() => !!sent).toBe(true);
    expect(sent!.csrf).toBe("synthetic-business-b");
    expect(JSON.stringify(sent!.body)).not.toContain("SYNTHETIC_A_PRIVATE");
    expect(sent!.body).toMatchObject({
      name: next.business.name,
      registration_number: "2222222222",
      contact_email: "b@example.test",
    });
    await page.unrouteAll({ behavior: "wait" });
  }
});

test("이전 광고주 편집기의 늦은 세션 조회는 새 계정 경계를 되돌리지 않는다", async ({ page }) => {
  await businessLogin(page);
  await page.goto(`${businessUrl}/?tab=company`);
  await expect(page.locator(".company-info-summary:visible")).toBeVisible();
  const original = await (await page.request.get(`${businessUrl}/api/business/auth/me/`)).json();
  const next = {
    ...original,
    csrf_token: "synthetic-business-b",
    business: { ...original.business, name: "Synthetic business B" },
  };
  let release!: () => void, requested!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const started = new Promise<void>((resolve) => {
    requested = resolve;
  });
  let reads = 0;
  await page.route("**/api/business/auth/me/", async (route) => {
    if (++reads === 1) {
      requested();
      await gate;
      await route.fulfill({ json: original }).catch(() => {});
    } else await route.fulfill({ json: next });
  });
  await page.route("**/api/business/profile/", (route) =>
    route.fulfill({ json: { business: original.business } }),
  );
  await page.getByRole("button", { name: "정보 수정", exact: true }).click();
  await page.getByRole("button", { name: "변경 저장", exact: true }).click();
  await started;
  const oldRequest = Promise.race([
    page.waitForEvent("requestfinished", (request) => request.url().includes("/business/auth/me/")),
    page.waitForEvent("requestfailed", (request) => request.url().includes("/business/auth/me/")),
  ]);
  await page.evaluate(() =>
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "SESSION_CHANGED" })),
  );
  await expect(
    page.getByRole("heading", { name: "Synthetic business B", exact: true }),
  ).toBeVisible();
  release();
  await oldRequest;
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
  await expect(
    page.getByRole("heading", { name: "Synthetic business B", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".profile-form")).toHaveCount(0);
  await page.unrouteAll({ behavior: "wait" });
});

for (const section of ["overview", "videos"] as const) {
  test(`${section} 동기화 갱신 중 권한 초기화하면 늦은 응답이 보고서를 복원하지 않는다`, async ({
    page,
  }) => {
    await creatorLogin(page);
    let finished = "2026-09-01T00:00:00Z",
      statuses = 0;
    await page.route("**/api/channels/*/sync/status/", (route) => {
      statuses++;
      return route.fulfill({ json: { status: "IDLE", error_code: "", finished_at: finished } });
    });
    await page.goto(`${creatorUrl}/?tab=channel&channelTab=${section}`);
    const data = page.locator(
      section === "overview" ? ".metric-grid:visible" : ".video-identity[href]:visible",
    );
    await expect(data.first()).toBeVisible();
    // 성과 스켈레톤도 metric-grid를 쓴다. 초기 GET이 끝나기 전에 갱신을 유도하면
    // 같은 URL의 진행 중 요청에 합쳐져 아래의 새 요청 관찰이 끝나지 않을 수 있다.
    await expect(page.locator(".console-content:visible .console-skeleton:visible")).toHaveCount(0);
    await expect.poll(() => statuses).toBeGreaterThan(0);
    const baselineResponse = page.waitForResponse((response) =>
      /\/sync\/status\/$/.test(new URL(response.url()).pathname),
    );
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await (await baselineResponse).finished();
    // 서버 수신 횟수가 아니라 응답 처리와 다음 렌더까지 baseline을 고정한다.
    await page.evaluate(
      () =>
        new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        ),
    );
    await expect.poll(() => statuses).toBeGreaterThan(1);
    let release!: () => void, requested!: () => void, settled!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const requestStarted = new Promise<void>((resolve) => {
      requested = resolve;
    });
    const requestSettled = new Promise<void>((resolve) => {
      settled = resolve;
    });
    let denied = false;
    const endpoint = section === "overview" ? "/dashboard/" : "/videos/";
    page.on("requestfinished", (request) => {
      if (request.url().includes(endpoint)) settled();
    });
    page.on("requestfailed", (request) => {
      if (request.url().includes(endpoint)) settled();
    });
    await page.route(
      `**/api/channels/*/${section === "overview" ? "dashboard/**" : "videos/"}`,
      async (route) => {
        if (denied) {
          await route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } });
          return;
        }
        const response = await route.fetch();
        requested();
        await gate;
        await route.fulfill({ response }).catch(() => {});
      },
    );
    finished = "2026-09-02T00:00:00Z";
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await requestStarted;
    await page.evaluate(() =>
      window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "ACCESS_DENIED" })),
    );
    await expect(data).toHaveCount(0);
    denied = true;
    release();
    await requestSettled;
    await page.evaluate(
      () =>
        new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        ),
    );
    if (section === "videos") {
      await page.getByRole("tab", { name: "성과", exact: true }).click();
      await page.getByRole("button", { name: "공개 영상 목록", exact: true }).click();
      await expect(page.locator(".console-main:visible").getByRole("alert").first()).toBeVisible();
    }
    await expect(data).toHaveCount(0);
    await expect(page.locator(".console-main:visible").getByRole("alert").first()).toBeVisible();
    await page.unrouteAll({ behavior: "wait" });
  });
}

for (const section of ["overview", "videos"] as const) {
  test(`${section} 같은 패널 재시도 성공 후 동기화 감시와 새 완료 데이터가 복구된다`, async ({
    page,
  }) => {
    await creatorLogin(page);
    let finished = "2026-09-01T00:00:00Z",
      statuses = 0,
      reads = 0;
    let denied = false,
      background = false;
    await page.route("**/api/channels/*/sync/status/", (route) => {
      statuses++;
      return route.fulfill({ json: { status: "IDLE", error_code: "", finished_at: finished } });
    });
    await page.route(
      `**/api/channels/*/${section === "overview" ? "dashboard/**" : "videos/"}`,
      async (route) => {
        reads++;
        if (denied) {
          await route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } });
          return;
        }
        const response = await route.fetch();
        const payload = await response.json();
        if (background) {
          if (section === "overview")
            payload.channel.metadata.title = "SYNTHETIC_BACKGROUND_CHANNEL";
          else payload.videos[0].title = "SYNTHETIC_BACKGROUND_VIDEO";
        }
        await route.fulfill({ response, json: payload });
      },
    );
    await page.goto(`${creatorUrl}/?tab=channel&channelTab=${section}`);
    const data = page.locator(
      section === "overview" ? ".metric-grid:visible" : ".video-identity[href]:visible",
    );
    const alert = page.locator(".console-main:visible").getByRole("alert").first();
    await expect(data.first()).toBeVisible();
    await expect(page.locator(".console-content:visible .console-skeleton:visible")).toHaveCount(0);
    await expect.poll(() => statuses).toBeGreaterThan(0);
    const baselineResponse = page.waitForResponse((response) =>
      /\/sync\/status\/$/.test(new URL(response.url()).pathname),
    );
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await (await baselineResponse).finished();
    // 서버 수신 횟수가 아니라 응답 처리와 다음 렌더까지 baseline을 고정한다.
    await page.evaluate(
      () =>
        new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        ),
    );
    await expect.poll(() => statuses).toBeGreaterThan(1);
    const url = page.url();
    denied = true;
    finished = "2026-09-02T00:00:00Z";
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(alert).toBeVisible();
    await expect(data).toHaveCount(0);
    const suspendedStatuses = statuses;
    denied = false;
    await alert.getByRole("button", { name: "다시 불러오기", exact: true }).click();
    await expect(data.first()).toBeVisible();
    await expect(page.locator(".console-content:visible .console-skeleton:visible")).toHaveCount(0);
    await expect(alert).toHaveCount(0);
    await expect(page).toHaveURL(url);
    await expect.poll(() => statuses, { timeout: 3000 }).toBeGreaterThan(suspendedStatuses);
    const recoveredReads = reads;
    background = true;
    finished = "2026-09-03T00:00:00Z";
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect.poll(() => reads).toBeGreaterThan(recoveredReads);
    await expect(
      page
        .locator(section === "overview" ? ".channel-title-link:visible" : ".video-identity:visible")
        .filter({
          hasText:
            section === "overview" ? "SYNTHETIC_BACKGROUND_CHANNEL" : "SYNTHETIC_BACKGROUND_VIDEO",
        }),
    ).toBeVisible();
    await expect(page).toHaveURL(url);
    await page.unrouteAll({ behavior: "wait" });
  });
}

test("양쪽 콘솔의 진입·분할 패널 청크는 누락 preload 없이 로드된다", async ({ page }) => {
  const missing: string[] = [];
  page.on("response", (response) => {
    if (response.url().includes("/_next/static/") && response.status() >= 400)
      missing.push(response.url());
  });
  await businessLogin(page);
  for (const [query, ready] of [
    ["tab=creators", ".creator-row:visible"],
    ["tab=credits", ".credit-balance:visible"],
    ["tab=settings", ".settings-groups:visible"],
  ]) {
    await page.goto(`${businessUrl}/?${query}`);
    await expect(page.locator(ready).first()).toBeVisible();
    await expect(page.locator(".console-main:visible .console-skeleton:visible")).toHaveCount(0);
  }
  await creatorLogin(page);
  for (const [query, ready] of [
    ["tab=market", ".advertiser-row:visible"],
    ["tab=channel", ".metric-grid:visible"],
    ["tab=channel&channelTab=profile", ".creator-matching form:visible"],
  ]) {
    await page.goto(`${creatorUrl}/?${query}`);
    await expect(page.locator(ready).first()).toBeVisible();
    await expect(page.locator(".console-main:visible .console-skeleton:visible")).toHaveCount(0);
  }
  expect(missing).toEqual([]);
});
