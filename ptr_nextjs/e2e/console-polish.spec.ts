import { expect, test } from "@playwright/test";
import { businessLogin, businessUrl, creatorLogin, creatorUrl, openChat } from "./qa";

function expectSameBox(
  actual: { x: number; y: number; width: number; height: number } | null,
  before: { x: number; y: number; width: number; height: number } | null,
) {
  expect(actual).not.toBeNull();
  expect(before).not.toBeNull();
  for (const key of ["x", "y", "width", "height"] as const)
    expect(actual![key]).toBeCloseTo(before![key], 2);
}

// Read visibility and geometry together: Suspense may replace a loading node
// between Locator.boundingBox's selector lookup and its ElementHandle read.
async function visibleControlBox(
  control: import("@playwright/test").Locator,
): Promise<{ x: number; y: number; width: number; height: number } | null> {
  let box: { x: number; y: number; width: number; height: number } | null = null;
  await expect
    .poll(async () => {
      box = await control.evaluate((element) => {
        const rect = element.getBoundingClientRect();
        return element.isConnected && rect.width > 0 && rect.height > 0
          ? { x: rect.x, y: rect.y, width: rect.width, height: rect.height }
          : null;
      });
      return box;
    })
    .not.toBeNull();
  return box;
}

test("탐색·협업 설정·영상의 지연 응답은 빈 상태 대신 입력 위치를 유지한다", async ({ page }) => {
  test.setTimeout(120000);
  await businessLogin(page);
  for (const width of [320, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/business/creator-channels/?**", async (route) => {
      await gate;
      await route.continue();
    });
    try {
      await page.goto(`${businessUrl}/?tab=creators`);
      await expect(page.getByRole("search", { name: "검색 조건" })).toBeVisible();
      await expect(page.locator(".creator-skeleton")).toHaveCount(4);
      await expect(
        page.getByText("조건에 맞는 인플루언서가 없습니다", { exact: true }),
      ).toHaveCount(0);
      const input = page.locator(".discovery-toolbar input");
      const before = await visibleControlBox(input);
      expect(before!.height).toBeCloseTo(44, 2);
      release();
      await expect(page.locator(".creator-row:not(.creator-skeleton)").first()).toBeVisible();
      expectSameBox(await visibleControlBox(input), before);
    } finally {
      release();
      await page.unrouteAll({ behavior: "wait" });
    }
  }
  await creatorLogin(page);
  for (const width of [320, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const panel of ["profile", "videos"]) {
      let release!: () => void;
      const gate = new Promise<void>((resolve) => {
        release = resolve;
      });
      const endpoint =
        panel === "profile" ? "**/api/matching/channels/*/profile/" : "**/api/channels/*/videos/";
      await page.route(endpoint, async (route) => {
        await gate;
        await route.continue();
      });
      try {
        await page.goto(`${creatorUrl}/?tab=channel&channelTab=${panel}`);
        await expect(page.locator(".channel-title-link")).toBeVisible();
        const control =
          panel === "profile"
            ? page.locator(".ppl-price-input input").first()
            : page.locator(".video-list-controls input[type=search]");
        await expect(
          panel === "profile"
            ? page.locator(".creator-matching .console-skeleton")
            : page.locator(".video-skeleton-list"),
        ).toBeVisible();
        await expect(control).toBeVisible();
        await expect(control).toBeDisabled();
        await expect(page.getByText("확인된 공개 영상이 없습니다", { exact: true })).toHaveCount(0);
        const before = await visibleControlBox(control);
        expect(before!.height).toBeCloseTo(44, 2);
        release();
        await expect(control).toBeEnabled();
        await expect(page.locator(".console-skeleton")).toHaveCount(0);
        expectSameBox(await visibleControlBox(control), before);
      } finally {
        release();
        await page.unrouteAll({ behavior: "wait" });
      }
    }
  }
});

test("협업 가격은 탭 전환·브라우저 뒤로가기를 보호하고 되돌릴 수 있다", async ({ page }) => {
  await creatorLogin(page);
  await page.goto(`${creatorUrl}/?tab=channel`);
  await page.getByRole("tab", { name: "협업 설정", exact: true }).click();
  const price = page.locator(".ppl-price-input input").first();
  await expect(price).toBeEnabled();
  const original = await price.inputValue();
  await price.fill(String(Number(original.replaceAll(",", "")) + 10000));
  await page.getByRole("tab", { name: "성과", exact: true }).click();
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(price).toHaveValue(
    (Number(original.replaceAll(",", "")) + 10000).toLocaleString("en-US"),
  );
  await page.evaluate(() => history.back());
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(page.getByRole("tab", { name: "협업 설정", exact: true })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.evaluate(() => history.back());
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "변경 버리기" }).click();
  await expect(page.getByRole("tab", { name: "성과", exact: true })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("tab", { name: "협업 설정", exact: true }).click();
  await expect(price).toHaveValue(original);
  await price.fill(String(Number(original.replaceAll(",", "")) + 10000));
  await page.getByRole("button", { name: "되돌리기", exact: true }).click();
  await expect(price).toHaveValue(original);
});

test("조건 수정은 같은 상세 패널에 열리고 미저장 내용을 보호한다", async ({ page }) => {
  await creatorLogin(page);
  await openChat(page, "QA 광고주 직접 제안 · 인플루언서 응답");
  await page.locator(".workspace-next-action").getByRole("button").click();
  await page.getByRole("button", { name: "참여 조건 입력", exact: true }).click();
  const editor = page.getByRole("region", { name: "참여 조건", exact: true });
  await expect(editor).toBeVisible();
  await expect(editor.getByRole("button", { name: "← 뒤로", exact: true })).toBeFocused();
  const original = await editor.getByLabel("콘텐츠 아이디어·조건").inputValue();
  await editor.getByLabel("콘텐츠 아이디어·조건").fill("변경 내용을 보존합니다");
  await editor.getByRole("button", { name: "← 뒤로", exact: true }).click();
  const prompt = page.getByRole("dialog", { name: "저장하지 않은 변경사항", exact: true });
  await expect(prompt).toBeVisible();
  await prompt.getByRole("button", { name: "계속 작성" }).click();
  await expect(editor.getByLabel("콘텐츠 아이디어·조건")).toHaveValue("변경 내용을 보존합니다");
  await editor.getByRole("button", { name: "← 뒤로", exact: true }).click();
  await prompt.getByRole("button", { name: "변경 버리기" }).click();
  await expect(editor).toHaveCount(0);
  await expect(page.getByRole("button", { name: "참여 조건 입력", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "참여 조건 입력", exact: true }).click();
  await expect(editor.getByLabel("콘텐츠 아이디어·조건")).toHaveValue(original);
});

test("양쪽 콘솔은 다른 메뉴에서도 채팅 검색·목록을 유지한다", async ({ page }) => {
  test.setTimeout(120000);
  for (const role of ["business", "creator"] as const) {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    const origin = role === "business" ? businessUrl : creatorUrl;
    const paths =
      role === "business"
        ? ["creators", "company", "credits", "settings"]
        : ["market", "channel", "settings"];
    const writes: string[] = [];
    const observe = (request: import("@playwright/test").Request) => {
      if (
        request.method() !== "GET" &&
        /\/(?:read|messages)\//.test(new URL(request.url()).pathname)
      )
        writes.push(request.method());
    };
    page.on("request", observe);
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      for (const tab of paths) {
        await page.goto(`${origin}/?tab=${tab}`);
        const search = page.getByLabel("상대·협업 찾기", { exact: true });
        await expect(search).toHaveCount(1);
        if (!(await search.isVisible()))
          await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
        await expect(search).toBeVisible();
        await expect(page.locator(".workspace-room-item").first()).toBeVisible();
        await expect(page).toHaveURL(new RegExp(`[?&]tab=${tab}(?:&|$)`));
        await search.fill("QA");
        await expect(page.locator(".workspace-room-item").first()).toBeVisible();
        await expect(page.locator(".console-main")).toBeAttached();
      }
    }
    page.off("request", observe);
    expect(writes).toEqual([]);
  }
});

test("업무가 없으면 기본 탭을 유지하고 전체 협업과 검색 빈 상태를 구별한다", async ({ page }) => {
  for (const role of ["business", "creator"] as const) {
    await (role === "business" ? businessLogin(page) : creatorLogin(page));
    await page.route(
      role === "business" ? "**/api/business/workspace/**" : "**/api/matching/workspace/**",
      async (route) => {
        const response = await route.fetch();
        const payload = await response.json();
        const groups = Object.fromEntries(
          Object.keys(payload.groups).map((key) => [
            key,
            { items: [], count: 0, next_cursor: null },
          ]),
        );
        await route.fulfill({
          response,
          json: {
            ...payload,
            groups,
            counts: { queue: 0, active: 0, before: 0, history: 0 },
            attention_counts: { mine: 0, unread: 0, waiting: 0 },
            unread: 0,
          },
        });
      },
    );
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(
        `${role === "business" ? businessUrl : creatorUrl}/console${role === "creator" ? "/chat" : ""}`,
      );
      const chat = page.locator(".chat-overview:visible");
      await expect(chat.getByRole("tab", { name: /^내 할 일/ })).toHaveAttribute(
        "aria-selected",
        "true",
      );
      await expect(chat.getByText("지금 처리할 일이 없어요")).toBeVisible();
      await chat.getByRole("button", { name: "전체 협업 보기" }).click();
      const explore = chat.getByRole("button", { name: "새 협업 찾기", exact: true });
      await expect(explore).toBeVisible();
      const search = page.getByRole("searchbox", { name: "상대·협업 찾기", exact: true });
      await search.fill("합성 결과 없음");
      await expect(chat.getByText("검색 결과가 없습니다.", { exact: true })).toBeVisible();
      await expect(explore).toHaveCount(0);
      await search.fill("");
      await expect(explore).toBeVisible();
    }
    await page.unrouteAll({ behavior: "wait" });
  }
});

test("긴 회사명·없는 로고·깨진 로고의 작은 아바타 문구가 잘리지 않는다", async ({ page }) => {
  await creatorLogin(page);
  await page.route("**/api/matching/workspace/**", async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    for (const group of Object.values(payload.groups) as {
      items: { title: string; image: string | null; company: boolean }[];
    }[]) {
      group.items = group.items.map((item, index) => ({
        ...item,
        company: true,
        title: "포투런 긴 회사명 합성 검증",
        image: index % 2 ? `${creatorUrl}/qa-broken-logo.png` : null,
      }));
    }
    await route.fulfill({ response, json: payload });
  });
  await page.route("**/qa-broken-logo.png", (route) => route.fulfill({ status: 404, body: "" }));
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${creatorUrl}/?tab=workspace`);
    await expect(page.locator(".chat-overview-card:visible").first()).toBeVisible();
    if (!(await page.getByRole("searchbox", { name: "상대·협업 찾기" }).isVisible()))
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    for (const zoom of [1, 1.25, 2]) {
      await page.evaluate((zoom) => {
        document.body.style.zoom = String(zoom);
      }, zoom);
      const avatars = page.locator(".identity-avatar.company:visible[data-image-state=fallback]");
      await expect.poll(() => avatars.count()).toBeGreaterThan(0);
      const boxes = await avatars.evaluateAll((nodes) =>
        nodes.map((node) => {
          const outer = node.getBoundingClientRect();
          const text = node.querySelector("small")!.getBoundingClientRect();
          return {
            fits:
              text.left >= outer.left &&
              text.right <= outer.right &&
              text.top >= outer.top &&
              text.bottom <= outer.bottom,
            caption: node.querySelector("small")!.textContent,
          };
        }),
      );
      expect(boxes.every((box) => box.fits && box.caption === "로고 없음")).toBe(true);
    }
    await page.evaluate(() => {
      document.body.style.zoom = "";
    });
  }
  await page.unrouteAll({ behavior: "wait" });
});
