import { expect, test, type Page } from "@playwright/test";
import { dirname, join } from "node:path";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";
import type { Inquiry, Offer, ThreadSummary } from "../src/lib/matching-api";
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

async function navigate(page: Page, role: "business" | "creator", label: string) {
  const menu = page.getByRole("navigation", {
    name: role === "business" ? "광고주 메뉴" : "인플루언서 메뉴",
  });
  const mobile = (page.viewportSize()?.width || 1440) <= 920;
  if (mobile && !(await menu.isVisible()))
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click({ timeout: 10000 });
  if (label === "설정") {
    await page.locator(".console-account-trigger").click();
    await page.getByRole("menuitem", { name: "설정", exact: true }).click();
  } else await menu.getByRole("button", { name: label, exact: true }).click({ timeout: 10000 });
}

for (const role of ["business", "creator"] as const) {
  test(`${role}: 채팅 조회 지연·실패 중에도 다른 콘솔 화면을 사용할 수 있다`, async ({ page }) => {
    let release = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(
      `**/api/${role === "business" ? "business" : "matching"}/workspace/**`,
      async (route) => {
        await held;
        await route.fulfill({ status: 503, json: { error: "REQUEST_FAILED" } }).catch(() => {});
      },
    );
    try {
      await (role === "business" ? businessLogin(page) : creatorLogin(page));
      await navigate(page, role, "탐색");
      await expect(
        page.locator(role === "business" ? ".creator-row" : ".advertiser-row").first(),
      ).toBeVisible();
      await navigate(page, role, role === "business" ? "광고주 정보" : "채널");
      await expect(
        page
          .locator(role === "business" ? ".company-info-summary" : ".metric-grid .metric strong")
          .first(),
      ).toBeVisible();
      release();
      await navigate(page, role, "설정");
      await expect(page.locator(".settings-groups")).toBeVisible();
      await navigate(page, role, "채팅");
      await expect(
        page.locator(".chat-overview").getByRole("button", { name: "다시 불러오기" }),
      ).toBeVisible();
    } finally {
      release();
    }
  });
}

test("채널 패널별 조회·메모리 재사용과 프로필 단순 조회는 독립적으로 동작한다", async ({
  page,
}) => {
  await creatorLogin(page);
  const requests: URL[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/api/"))
      requests.push(new URL(request.url()));
  });
  await navigate(page, "creator", "채널");
  await expect(page.locator(".metric-grid .metric strong").first()).toBeVisible();
  const dashboards = () => requests.filter((url) => url.pathname.endsWith("/dashboard/"));
  expect(dashboards().map((url) => url.searchParams.get("section"))).toEqual(["overview"]);
  expect(requests.filter((url) => url.pathname.endsWith("/videos/"))).toHaveLength(0);
  await page.getByRole("tab", { name: "시청자", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "시청자" })).toBeVisible();
  await expect.poll(() => dashboards().length).toBe(2);
  expect(dashboards()[1].searchParams.get("section")).toBe("audience");
  await page.getByRole("tab", { name: "성과", exact: true }).click();
  await expect(page.locator(".metric-grid .metric strong").first()).toBeVisible();
  expect(dashboards()).toHaveLength(2);
  requests.length = 0;
  await page.getByRole("tab", { name: "협업 설정", exact: true }).click();
  await expect(page.getByRole("heading", { name: "협업 설정", exact: true })).toBeVisible();
  expect(
    requests.filter(
      (url) =>
        url.pathname.endsWith("/auth/me/") ||
        url.pathname.endsWith("/offers/") ||
        url.pathname.endsWith("/workspace/"),
    ),
  ).toHaveLength(0);
  requests.length = 0;
  await navigate(page, "creator", "탐색");
  await expect(page.locator(".advertiser-row").first()).toBeVisible();
  expect(requests.some((url) => url.pathname.includes("/profile/"))).toBe(false);
});

test("숫자 필터는 연속 입력을 묶고 늦은 이전 응답을 화면에 반영하지 않는다", async ({ page }) => {
  await businessLogin(page);
  await navigate(page, "business", "탐색");
  await expect(page.getByRole("group", { name: "협업 가능 인플루언서 목록" })).toHaveAttribute(
    "aria-busy",
    "false",
  );
  const filter = page.getByRole("button", { name: "필터", exact: true });
  if (await filter.isVisible()) await filter.click();
  const values: string[] = [];
  let releaseOld = () => {};
  const oldReady = new Promise<void>((resolve) => {
    releaseOld = resolve;
  });
  await page.route("**/api/business/creator-channels/**", async (route) => {
    const value = new URL(route.request().url()).searchParams.get("fee_min");
    if (value) values.push(value);
    if (value === "100") {
      await oldReady;
      await route.fulfill({ json: { creators: [], total: 12345 } }).catch(() => {});
    } else await route.continue();
  });
  const input = page.getByRole("spinbutton", { name: "광고비 최소", exact: true });
  try {
    await input.fill("1");
    await input.fill("10");
    await input.fill("100");
    await expect.poll(() => values.length).toBe(1);
    expect(values).toEqual(["100"]);
    await input.fill("200");
    await expect.poll(() => values).toEqual(["100", "200"]);
    await expect(page.getByRole("group", { name: "협업 가능 인플루언서 목록" })).toHaveAttribute(
      "aria-busy",
      "false",
    );
    releaseOld();
    await page.waitForTimeout(400);
    await expect(page.locator(".discovery-count")).not.toContainText("12,345");
  } finally {
    releaseOld();
  }
});

test("목록 밖 직접 링크와 메시지 갱신은 선택한 상세·요약만 조회한다", async ({ page }) => {
  await businessLogin(page);
  const thread = await page.evaluate(async () => {
    const data = await (await fetch("/api/business/workspace/")).json();
    return data.groups.active.items[0].id as string;
  });
  let hideLists = true;
  await page.route("**/api/business/workspace/**", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    if (hideLists && data.groups)
      for (const group of Object.values(data.groups) as { items: unknown[] }[]) group.items = [];
    await route.fulfill({ response, json: data });
  });
  await page.goto(`${businessUrl}/?tab=workspace&thread=${encodeURIComponent(thread)}`);
  await expect(page.getByRole("region", { name: "채팅방" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
  const requests: URL[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/api/"))
      requests.push(new URL(request.url()));
  });
  await page
    .getByRole("textbox", { name: "메시지 입력", exact: true })
    .fill("격리 성능 회귀 검사의 메시지");
  await page.getByRole("button", { name: "메시지 보내기", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toHaveValue("");
  await expect
    .poll(
      () =>
        requests.filter(
          (url) =>
            url.pathname.endsWith("/workspace/") && url.searchParams.get("thread") === thread,
        ).length,
    )
    .toBeGreaterThan(0);
  expect(
    requests.filter(
      (url) => url.pathname.endsWith("/auth/me/") || url.pathname.endsWith("/offers/"),
    ),
  ).toHaveLength(0);
  expect(
    requests.filter(
      (url) => url.pathname.endsWith("/workspace/") && !url.searchParams.has("thread"),
    ),
  ).toHaveLength(0);
  for (const url of requests.filter((url) => url.pathname.endsWith("/room/")))
    expect(url.searchParams.get("include_context")).toBe("0");
  hideLists = false;
  // 숨김 동안 폴링·SSE는 멈추고 복귀 시 메시지 증분 조회를 시작한다.
  await page.waitForTimeout(300);
  requests.length = 0;
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.waitForTimeout(5200);
  expect(requests).toHaveLength(0);
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect
    .poll(() => requests.filter((url) => url.pathname.endsWith("/room/")).length)
    .toBeGreaterThan(0);
});

test("SSE 중복 신호와 읽음은 전체 세션·목록 갱신을 만들지 않는다", async ({ page }) => {
  await page.addInitScript(() => {
    class SignalSource extends EventTarget {
      static sources: SignalSource[] = [];
      onopen: (() => void) | null = null;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: (() => void) | null = null;
      constructor() {
        super();
        SignalSource.sources.push(this);
        setTimeout(() => this.onopen?.(), 0);
      }
      close() {}
    }
    Object.assign(window, { EventSource: SignalSource, __signalSources: SignalSource.sources });
  });
  await businessLogin(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  await page.waitForTimeout(300);
  const requests: URL[] = [];
  page.on("request", (request) => {
    if (request.method() === "GET" && request.url().includes("/api/"))
      requests.push(new URL(request.url()));
  });
  await page.evaluate(() => {
    const sources = (
      window as unknown as { __signalSources: { onmessage: (event: MessageEvent) => void }[] }
    ).__signalSources;
    for (let i = 0; i < 5; i++)
      sources.at(-1)?.onmessage(new MessageEvent("message", { data: JSON.stringify({ id: 0 }) }));
  });
  await page.waitForTimeout(400);
  expect(requests.filter((url) => url.pathname.endsWith("/room/"))).toHaveLength(0);
  expect(
    requests.filter(
      (url) =>
        url.pathname.endsWith("/auth/me/") ||
        (url.pathname.endsWith("/workspace/") && !url.searchParams.has("thread")),
    ),
  ).toHaveLength(0);
});

test("SSE 종료 시 보조 조회를 기다리지 않고 권한을 다시 확인한다", async ({ page }) => {
  await page.addInitScript(() => {
    class SignalSource extends EventTarget {
      static sources: SignalSource[] = [];
      onopen: (() => void) | null = null;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: (() => void) | null = null;
      constructor() {
        super();
        SignalSource.sources.push(this);
        setTimeout(() => this.onopen?.(), 0);
      }
      close() {}
    }
    Object.assign(window, { EventSource: SignalSource, __signalSources: SignalSource.sources });
  });
  await businessLogin(page);
  await openChat(page, "QA 조건 협의 · 양측 승인");
  await page.waitForTimeout(300);
  let checks = 0;
  await page.route(/\/api\/business\/offers\/[^/]+\/room\/(?:\?.*)?$/, async (route) => {
    checks++;
    await route.fulfill({ status: 403, json: { error: "ACCESS_DENIED" } });
  });
  await page.evaluate(() => {
    const sources = (window as unknown as { __signalSources: EventTarget[] }).__signalSources;
    sources.at(-1)?.dispatchEvent(new Event("close"));
  });
  await expect.poll(() => checks, { timeout: 3000 }).toBeGreaterThan(0);
  await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toHaveCount(0);
});

test("첫 화면의 모바일 4G·CPU 감속 실험실 지표를 기록한다", async ({ page, context }, info) => {
  await businessLogin(page);
  const session = await context.newCDPSession(page);
  await session.send("Network.enable");
  await session.send("Network.setCacheDisabled", { cacheDisabled: true });
  await session.send("Network.emulateNetworkConditions", {
    offline: false,
    latency: 150,
    downloadThroughput: (1.6 * 1024 * 1024) / 8,
    uploadThroughput: (750 * 1024) / 8,
    connectionType: "cellular4g",
  });
  await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  await page.addInitScript(() => {
    const metrics = { lcp_ms: 0, cls: 0 };
    Object.assign(window, { __labMetrics: metrics });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) metrics.lcp_ms = entry.startTime;
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries() as (PerformanceEntry & {
        hadRecentInput: boolean;
        value: number;
      })[])
        if (!entry.hadRecentInput) metrics.cls += entry.value;
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto(`${businessUrl}/?tab=company`);
  await expect(page.locator(".company-info-summary")).toBeVisible();
  await page.waitForTimeout(800);
  const result = await page.evaluate(() => ({
    ...(window as unknown as { __labMetrics: { lcp_ms: number; cls: number } }).__labMetrics,
    js_encoded_bytes: performance
      .getEntriesByType("resource")
      .filter((entry) => entry.name.includes("/_next/static/") && entry.name.endsWith(".js"))
      .reduce((total, entry) => total + (entry as PerformanceResourceTiming).encodedBodySize, 0),
    font_encoded_bytes: performance
      .getEntriesByType("resource")
      .filter((entry) => entry.name.includes(".woff2"))
      .reduce((total, entry) => total + (entry as PerformanceResourceTiming).encodedBodySize, 0),
    font_files: performance
      .getEntriesByType("resource")
      .filter((entry) => entry.name.includes(".woff2")).length,
  }));
  expect(result.lcp_ms).toBeGreaterThan(0);
  expect(result.font_files).toBeGreaterThan(0);
  const report = {
    sample: "lab_single_navigation",
    viewport: info.project.name,
    cpu_rate: 4,
    network: "4G",
    ...result,
  };
  console.log("PERF " + JSON.stringify(report));
  await info.attach("performance-lab.json", {
    body: JSON.stringify(report, null, 2),
    contentType: "application/json",
  });
});

test("데스크톱 반복 탭 이동의 피드백·재사용 표시·INP를 측정한다", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "모바일 첫 진입은 별도 4G 검사로 측정한다");
  await creatorLogin(page);
  await navigate(page, "creator", "채널");
  await expect(page.locator(".metric-grid .metric strong").first()).toBeVisible();
  await page.getByRole("tab", { name: "시청자", exact: true }).click();
  await expect(page.locator(".audience-composition strong").first()).toBeVisible();
  await page.getByRole("tab", { name: "성과", exact: true }).click();
  await expect(page.locator(".metric-grid .metric strong").first()).toBeVisible();
  await page.addScriptTag({
    path: join(dirname(require.resolve("web-vitals")), "web-vitals.iife.js"),
  });
  await page.evaluate(() => {
    const state = {
      inp_ms: null as number | null,
      samples: [] as { feedback_ms: number; ready_ms: number }[],
    };
    Object.assign(window, { __tabLab: state });
    (
      window as unknown as {
        webVitals: {
          onINP: (
            callback: (metric: { value: number }) => void,
            options: { reportAllChanges: boolean },
          ) => void;
        };
      }
    ).webVitals.onINP(
      (metric) => {
        state.inp_ms = metric.value;
      },
      { reportAllChanges: true },
    );
  });
  const dashboards: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/dashboard/")) dashboards.push(request.url());
  });
  const labels = ["시청자", "성과", "시청자", "성과", "시청자", "성과"];
  for (const [index, label] of labels.entries()) {
    await page.evaluate((label) => {
      const state = (
        window as unknown as { __tabLab: { samples: { feedback_ms: number; ready_ms: number }[] } }
      ).__tabLab;
      const tab = Array.from(document.querySelectorAll<HTMLElement>('[role="tab"]')).find(
        (node) => node.textContent?.trim() === label,
      )!;
      tab.addEventListener(
        "pointerdown",
        () => {
          const start = performance.now();
          let feedback = 0;
          const check = () => {
            const selected = tab.getAttribute("aria-selected") === "true";
            if (selected && !feedback) feedback = performance.now() - start;
            const panel = document.getElementById(tab.getAttribute("aria-controls")!);
            const marker = panel?.querySelector(
              label === "성과" ? ".metric-grid .metric strong" : ".audience-composition strong",
            );
            if (selected && marker && marker.getClientRects().length)
              requestAnimationFrame(() =>
                state.samples.push({ feedback_ms: feedback, ready_ms: performance.now() - start }),
              );
            else requestAnimationFrame(check);
          };
          requestAnimationFrame(check);
        },
        { once: true },
      );
    }, label);
    await page.getByRole("tab", { name: label, exact: true }).click();
    await expect
      .poll(() =>
        page.evaluate(
          () => (window as unknown as { __tabLab: { samples: unknown[] } }).__tabLab.samples.length,
        ),
      )
      .toBe(index + 1);
  }
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as unknown as { __tabLab: { inp_ms: number | null } }).__tabLab.inp_ms,
      ),
    )
    .not.toBeNull();
  const data = await page.evaluate(
    () =>
      (
        window as unknown as {
          __tabLab: { inp_ms: number; samples: { feedback_ms: number; ready_ms: number }[] };
        }
      ).__tabLab,
  );
  expect(data.samples).toHaveLength(6);
  expect(dashboards).toHaveLength(0);
  const feedback = Math.max(...data.samples.map((row) => row.feedback_ms));
  const ready = Math.max(...data.samples.map((row) => row.ready_ms));
  expect(feedback).toBeLessThanOrEqual(100);
  expect(ready).toBeLessThanOrEqual(300);
  expect(data.inp_ms).toBeLessThanOrEqual(200);
  const report = {
    sample: "lab_six_cached_tab_moves",
    viewport: "desktop",
    feedback_max_ms: feedback,
    ready_max_ms: ready,
    inp_ms: data.inp_ms,
    dashboard_requests: dashboards.length,
  };
  console.log("PERF " + JSON.stringify(report));
  await info.attach("performance-tabs.json", {
    body: JSON.stringify(report, null, 2),
    contentType: "application/json",
  });
});

for (const role of ["business", "creator"] as const) {
  test(`${role}: 상대방이 문의를 전환하면 새 제안 요약으로 대화가 열린다`, async ({ page }) => {
    const prefix = role === "business" ? "business" : "matching";
    const base = role === "business" ? businessUrl : creatorUrl;
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const { offers } = (await (await page.request.get(`${base}/api/${prefix}/offers/`)).json()) as {
      offers: Offer[];
    };
    const offer = offers.find(
      (item) => item.collaboration.product_name === "QA 조건 협의 · 양측 승인",
    )!;
    const workspace = await (await page.request.get(`${base}/api/${prefix}/workspace/`)).json();
    const previous = Object.values(workspace.groups as Record<string, { items: ThreadSummary[] }>)
      .flatMap((group) => group.items)
      .find((item) => item.id === `offer:${offer.id}`);
    expect(previous, "전환에 사용할 실제 제안 요약").toBeDefined();
    const id = crypto.randomUUID();
    const inquiry: Inquiry = {
      id,
      channel_id: "",
      advertiser_id: offer.advertiser.id,
      company_name: offer.company_name,
      company_website: offer.company_website || "",
      channel_title: offer.channel_title,
      channel_youtube_id: offer.channel_youtube_id || "",
      ppl_type: "PLANNED",
      ppl_type_label: "기획 PPL",
      reference_price: 800000,
      status: "OPEN",
      open: true,
      replied: true,
      expires_at: null,
      updated_at: offer.updated_at,
      thread: { kind: "inquiry", id },
      room: { unread: 0, last_text: "조건 협의 중", last_at: offer.updated_at },
    };
    const summary: ThreadSummary = {
      ...previous!,
      id: `inquiry:${id}`,
      kind: "inquiry",
      section: "before",
      status: "OPEN",
      stage: "문의 중",
      mine: false,
      unread: 0,
      pinned: false,
    };
    let converted = false;
    await page.route(`**/api/${prefix}/workspace/**`, async (route) => {
      if (new URL(route.request().url()).searchParams.get("thread") === summary.id) {
        await route.fulfill({
          status: converted ? 404 : 200,
          json: converted ? { error: "NOT_FOUND" } : { items: [summary] },
        });
        return;
      }
      const response = await route.fetch();
      const data = await response.json();
      if (!converted && data.groups?.before) {
        data.groups.before.items.push(summary);
        data.groups.before.count++;
        data.counts.before++;
      }
      await route.fulfill({ response, json: data });
    });
    await page.route(new RegExp(`/api/${prefix}/inquiries/${id}/room/(?:\\?.*)?$`), (route) =>
      route.fulfill({
        json: converted
          ? {
              inquiry: { ...inquiry, status: "LINKED" },
              thread: { kind: "offer", id: offer.id },
              room: null,
            }
          : {
              inquiry,
              thread: inquiry.thread,
              room: {
                open: true,
                can_send: true,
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
    const initialSummary = page.waitForResponse(
      (response) => new URL(response.url()).searchParams.get("thread") === summary.id,
    );
    await page.goto(`${base}/?tab=workspace&thread=${encodeURIComponent(summary.id)}`);
    await initialSummary;
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
    const requests: URL[] = [];
    page.on("request", (request) => {
      if (request.method() === "GET" && request.url().includes("/api/"))
        requests.push(new URL(request.url()));
    });
    converted = true;
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect
      .poll(() => new URL(page.url()).searchParams.get("thread"))
      .toBe(`offer:${offer.id}`);
    await expect(page.getByRole("textbox", { name: "메시지 입력", exact: true })).toBeEnabled();
    expect(
      requests.some(
        (url) =>
          url.pathname.endsWith("/workspace/") &&
          url.searchParams.get("thread") === `offer:${offer.id}`,
      ),
    ).toBe(true);
    expect(
      requests.filter(
        (url) =>
          url.pathname.endsWith("/auth/me/") ||
          (url.pathname.endsWith("/workspace/") && url.searchParams.get("thread") === summary.id),
      ),
    ).toHaveLength(0);
    await expect(page.locator(`.workspace-room-item[data-thread-id="${summary.id}"]`)).toHaveCount(
      0,
    );
  });
}
