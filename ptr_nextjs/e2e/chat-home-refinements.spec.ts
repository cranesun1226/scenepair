import { expect, test, type Page } from "@playwright/test";
import { creatorLogin, creatorUrl } from "./qa";
import type { ThreadSummary } from "../src/lib/matching-api";

function thread(id: string, title: string, section: ThreadSummary["section"]): ThreadSummary {
  return {
    id: `offer:${id}`,
    kind: "offer",
    section,
    title,
    subtitle: "합성 협업",
    image: null,
    company: true,
    status: "CONFIRMED",
    stage: section === "history" ? "완료" : "진행 중",
    stage_tone: "neutral",
    result: section === "history" ? "완료" : "",
    mine: false,
    due_at: null,
    last_text: "합성 대화",
    last_at: "2026-10-01T00:00:00Z",
    unread: 0,
    next_action: {
      label: section === "history" ? "협업 기록 확인" : "광고주 확인 대기",
      actor: section === "history" ? "none" : "business",
      due_at: null,
      key: "",
    },
    pinned: false,
  };
}

async function mockOverview(
  page: Page,
  state: { active: ThreadSummary[]; archived: ThreadSummary[] },
) {
  await page.route("**/api/matching/workspace/?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("view") !== "overview") return route.continue();
    const source = params.get("archived") === "1" ? state.archived : state.active;
    const matching = source.filter((item) => item.title.includes(params.get("q") || ""));
    const attention = params.get("attention");
    const rows = matching.filter((item) =>
      attention === "mine" || attention === "unread"
        ? false
        : attention === "waiting"
          ? item.section !== "history"
          : true,
    );
    const group = params.get("group") || "queue";
    const items = group === "queue" ? rows : rows.filter((item) => item.section === group);
    return route.fulfill({
      json: {
        groups: { [group]: { items, count: items.length, next_cursor: null } },
        counts: {
          active: rows.filter((item) => item.section === "active").length,
          before: rows.filter((item) => item.section === "before").length,
          history: rows.filter((item) => item.section === "history").length,
          queue: rows.length,
        },
        unread: 0,
        attention_counts: {
          mine: 0,
          unread: 0,
          waiting: matching.filter((item) => item.section !== "history").length,
        },
        archive_supported: true,
      },
    });
  });
}

test("보관함에서 전체 협업으로 돌아오면 단계가 초기화되고 빈 필터는 협업 없음과 구분된다", async ({
  page,
}) => {
  await creatorLogin(page);
  await mockOverview(page, {
    active: [
      thread("11111111-1111-4111-8111-111111111111", "합성 진행 협업", "active"),
      thread("22222222-2222-4222-8222-222222222222", "합성 완료 협업", "history"),
    ],
    archived: [
      thread("33333333-3333-4333-8333-333333333333", "합성 보관 협업", "history"),
      thread("44444444-4444-4444-8444-444444444444", "합성 진행 보관", "active"),
      thread("55555555-5555-4555-8555-555555555555", "합성 협의 보관", "before"),
    ],
  });
  await page.goto(`${creatorUrl}/console/chat`);
  const home = page.locator(".chat-overview:visible");
  const all = home.getByRole("button", { name: "전체 협업 보기", exact: true });
  const archive = home.getByRole("button", { name: "보관함", exact: true });
  await archive.click();
  await expect(home.getByText("합성 보관 협업", { exact: true })).toBeVisible();
  await expect(home.getByText("합성 진행 보관", { exact: true })).toBeVisible();
  await expect(home.getByText("합성 협의 보관", { exact: true })).toBeVisible();
  await expect(archive).toHaveAttribute("aria-pressed", "true");
  await expect(all).toHaveAttribute("aria-pressed", "false");
  await expect(home.getByRole("group", { name: "협업 단계" })).toHaveCount(0);
  await all.click();
  await expect(home.getByText("합성 진행 협업", { exact: true })).toBeVisible();
  await expect(home.getByText("합성 완료 협업", { exact: true })).toBeVisible();
  await expect(archive).toHaveAttribute("aria-pressed", "false");
  await expect(all).toHaveAttribute("aria-pressed", "true");
  const stages = home.getByRole("group", { name: "협업 단계" });
  await expect(stages.getByRole("button", { name: "전체", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await stages.getByRole("button", { name: "진행 전", exact: true }).click();
  await expect(home.getByText("진행 전 단계의 협업이 없습니다.")).toBeVisible();
  await expect(home.getByText("아직 협업이 없습니다.")).toHaveCount(0);
  await expect(home.getByRole("button", { name: "새 협업 찾기" })).toHaveCount(0);
  await home.getByRole("button", { name: "단계 필터 해제" }).click();
  await expect(home.getByText("합성 진행 협업", { exact: true })).toBeVisible();
  await expect(home.getByText("합성 완료 협업", { exact: true })).toBeVisible();
  await home.getByRole("searchbox", { name: "상대·협업 찾기" }).fill("없는 검색어");
  await expect(home.getByText("검색 결과가 없습니다.")).toBeVisible();
  await home.getByRole("button", { name: "검색어 지우기" }).click();
  await expect(home.getByText("합성 진행 협업", { exact: true })).toBeVisible();
});

test("할 일이 없으면 새 협업을 찾고 실제 응답 대기가 있을 때만 대기 목록을 안내한다", async ({
  page,
}) => {
  await creatorLogin(page);
  const state: { active: ThreadSummary[]; archived: ThreadSummary[] } = {
    active: [],
    archived: [],
  };
  await mockOverview(page, state);
  await page.goto(`${creatorUrl}/console/chat`);
  const home = page.locator(".chat-overview:visible");
  await expect(home.getByText("지금 처리할 일이 없어요")).toBeVisible();
  await expect(home.getByRole("button", { name: "응답 대기 보기" })).toHaveCount(0);
  await home.getByRole("button", { name: "전체 협업 보기", exact: true }).click();
  await expect(home.getByText("아직 협업이 없습니다.")).toBeVisible();
  await home.getByRole("tab", { name: /^내 할 일/ }).click();
  await home.getByRole("button", { name: "새 협업 찾기" }).click();
  await expect(page.locator(".advertiser-discovery:visible")).toBeVisible();

  state.active = [thread("11111111-1111-4111-8111-111111111111", "합성 응답 대기", "active")];
  await page.goto(`${creatorUrl}/console/chat`);
  await expect(home.getByText("지금 처리할 일이 없어요")).toBeVisible();
  await expect(home.getByRole("button", { name: "새 협업 찾기" })).toHaveCount(0);
  await home.getByRole("button", { name: "응답 대기 보기" }).click();
  await expect(home.getByRole("tab", { name: /^응답 대기/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(home.getByText("합성 응답 대기", { exact: true })).toBeVisible();
});
