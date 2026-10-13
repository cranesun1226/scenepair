import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { businessUrl, creatorLogin, creatorUrl } from "./qa";

test("통합 인증을 끈 제품 로그인은 기존 인증 진입을 유지한다", async ({ page }) => {
  test.skip(process.env.QA_UNIFIED_AUTH === "True", "기존 인증 호환 환경 검사");
  const entryReads: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/entry/")) entryReads.push(request.url());
  });
  await page.goto(`${creatorUrl}/connect`);
  await expect(page).toHaveURL(/\/login\?next=/);
  await expect(page.locator('form[action="/api/auth/kakao/start/"]')).toBeVisible();
  await page.goto(`${businessUrl}/login?auth=login`);
  await expect(page.getByRole("heading", { name: "광고주 로그인", exact: true })).toBeVisible();
  await expect(page.getByLabel("이메일", { exact: true })).toBeEnabled();
  expect(entryReads).toEqual([]);
});

for (const width of [390, 1440]) {
  test(`채널 조회가 늦어도 탐색과 콘솔 메뉴를 사용할 수 있다 ${width}px`, async ({ page }) => {
    await creatorLogin(page);
    await page.setViewportSize({ width, height: 900 });
    let release!: () => void;
    const hold = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/channels/", async (route) => {
      const response = await route.fetch();
      await hold;
      await route.fulfill({ response });
    });
    try {
      await page.goto(`${creatorUrl}/?tab=market`);
      await expect(
        page.locator(".console-mininav:visible, .console-nav:visible").first(),
      ).toBeVisible();
      await expect(page.getByRole("textbox", { name: "기업 검색" })).toBeEnabled();
      await expect(page.locator(".advertiser-row").first()).toBeVisible();
      await expect(page.getByRole("status").filter({ hasText: "제안할 채널을 확인" })).toHaveCount(
        0,
      );
      await page
        .locator(".advertiser-row")
        .filter({ hasText: "QA 조사 브랜드" })
        .getByRole("button", { name: "상세 보기", exact: true })
        .click();
      await page
        .getByRole("dialog", { name: "광고주 상세", exact: true })
        .getByRole("button", { name: "이 광고주에게 제안하기", exact: true })
        .click();
      await expect(
        page.getByRole("status").filter({ hasText: "제안할 채널을 확인" }),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: "YouTube 채널 연결", exact: true }),
      ).toHaveCount(0);
    } finally {
      release();
    }
    await expect(page.getByRole("status").filter({ hasText: "제안할 채널을 확인" })).toHaveCount(0);
  });
}

test("온보딩 대상은 채널 조회 중에도 가입 설정 화면을 유지한다", async ({ page }) => {
  await creatorLogin(page, "qa-local-creator-onboarding-layout");
  let release!: () => void;
  const hold = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/channels/", async (route) => {
    const response = await route.fetch();
    await hold;
    await route.fulfill({ response });
  });
  try {
    await page.reload();
    await expect(
      page.getByRole("heading", { name: "PPL 형식별 단가를 정해 주세요", exact: true }),
    ).toBeVisible();
    await expect(page.locator(".console-mininav, .console-nav")).toHaveCount(0);
    await expect(page.getByText("연결된 채널을 확인하지 못했습니다.")).toHaveCount(0);
    await expect(page.locator(".enrollment-form button.enrollment-primary")).toBeDisabled();
  } finally {
    release();
  }
  await expect(page.getByRole("checkbox", { name: "기획 PPL", exact: true })).toBeEnabled();
});

test("채널 조회 실패는 탐색을 막지 않고 다시 조회할 수 있다", async ({ page }) => {
  await creatorLogin(page);
  let reads = 0;
  let failing = true;
  await page.route("**/api/channels/", (route) => {
    reads++;
    return failing
      ? route.fulfill({ status: 503, json: { detail: "합성 채널 조회 실패" } })
      : route.continue();
  });
  await page.goto(`${creatorUrl}/?tab=market`);
  await expect(page.getByRole("textbox", { name: "기업 검색" })).toBeEnabled();
  await page
    .locator(".advertiser-row")
    .filter({ hasText: "QA 조사 브랜드" })
    .getByRole("button", { name: "상세 보기", exact: true })
    .click();
  await page
    .getByRole("dialog", { name: "광고주 상세", exact: true })
    .getByRole("button", { name: "이 광고주에게 제안하기", exact: true })
    .click();
  const retry = page.getByRole("button", { name: "채널 다시 불러오기", exact: true });
  await expect(retry).toBeVisible();
  failing = false;
  await retry.click();
  await expect(retry).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: /제안 채널/ })).toBeVisible();
  expect(reads).toBeGreaterThanOrEqual(2);
});

test("채널 연결 후보 조회 중에도 선택 화면을 유지하고 기존 채널은 조회하지 않는다", async ({
  page,
}) => {
  await creatorLogin(page, "qa-local-creator-empty");
  // 이전 홈 문서에서 늦게 시작하는 요청은 연결 화면의 요청에 포함하지 않는다.
  await page.goto("about:blank");
  let channelReads = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/channels/") channelReads++;
  });
  let release!: () => void;
  const hold = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/channels/connection/", async (route) => {
    await hold;
    await route.fulfill({
      json: { channels: [{ youtube_id: "UCsynthetic", title: "합성 연결 후보", thumbnail: "" }] },
    });
  });
  try {
    await page.goto(`${creatorUrl}/connect`);
    await expect(
      page.getByRole("heading", { name: "연결할 채널을 골라 주세요", exact: true }),
    ).toBeVisible();
    await expect(page.getByText("채널 0개를 찾았어요")).toHaveCount(0);
    await expect(page.locator(".console-mininav, .console-nav")).toHaveCount(0);
    await expect(
      page.getByRole("button", { name: "선택한 채널 연결하기", exact: true }),
    ).toBeDisabled();
  } finally {
    release();
  }
  await expect(page.getByRole("checkbox", { name: /합성 연결 후보/ })).toBeChecked();
  expect(channelReads).toBe(0);
});

test("필수 동의 복구 후 같은 문서에서 서버 확인을 거쳐 콘솔로 복귀한다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await creatorLogin(page);
  // 서버 HTML이 보이는 것만으로는 이벤트 처리기가 준비됐다고 판단하지 않는다.
  await page.getByRole("button", { name: "탐색", exact: true }).click();
  await expect(
    page
      .locator('.console-content:visible input[placeholder="기업명·사업·제품 검색"]:visible')
      .first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "채팅", exact: true }).click();
  const me = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  let reads = 0;
  let requiresConsent = true;
  await page.route("**/api/auth/me/", (route) => {
    reads++;
    return route.fulfill({
      json: requiresConsent
        ? { ...me, legal_state: { ...me.legal_state, required: ["age", "terms"] } }
        : me,
    });
  });
  await page.evaluate(() => {
    (window as Window & { entryMarker?: string }).entryMarker = "same-document";
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: "SIGNUP_REQUIRED" }));
  });
  await expect(page.locator(".legal-required-form")).toBeVisible();
  await page.locator('input[name="age_confirmed"]').check();
  await page.locator('input[name="terms_accepted"]').check();
  requiresConsent = false;
  // The isolated QA account already accepted these documents; this is an idempotent server write.
  await page.getByRole("button", { name: "확인하고 계속하기", exact: true }).click();
  await expect(page.locator(".legal-required-form")).toHaveCount(0);
  await expect(
    page.getByRole("searchbox", { name: "상대·협업 찾기", exact: true }).first(),
  ).toBeVisible();
  expect(await page.evaluate(() => (window as Window & { entryMarker?: string }).entryMarker)).toBe(
    "same-document",
  );
  expect(reads).toBeGreaterThanOrEqual(2);
});

test("가입 완료 전용 화면은 최신 동의로 새 문서 없이 복귀한다", async ({ page }) => {
  const project = process.env.COMPOSE_PROJECT_NAME;
  const password = process.env.QA_ACCOUNT_PASSWORD;
  test.skip(
    !project?.startsWith("porturun-e2e-") || !password,
    "격리 E2E 프로젝트에서만 QA 계정을 만듭니다.",
  );
  const username = `qa-local-creator-transition-${test.info().project.name}-${test.info().retry}`;
  const emptyEnv = test.info().outputPath("empty.env");
  writeFileSync(emptyEnv, "", { mode: 0o600 });
  execFileSync(
    "docker",
    [
      "compose",
      "--env-file",
      emptyEnv,
      "-f",
      "docker-compose.yml",
      "-f",
      "compose.e2e.yml",
      "-p",
      project!,
      "exec",
      "-T",
      "-e",
      "QA_ACCOUNT_PASSWORD",
      "django",
      "python",
      "manage.py",
      "shell",
    ],
    {
      cwd: resolve(process.cwd(), ".."),
      input: `import os\nfrom django.contrib.auth import get_user_model\nfrom creators.models import CreatorProfile\nuser = get_user_model().objects.create_user(username="${username}", password=os.environ["QA_ACCOUNT_PASSWORD"])\nCreatorProfile.objects.create(user=user)\n`,
      stdio: ["pipe", "pipe", "pipe"],
    },
  );
  let sessionReads = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/auth/me/") sessionReads++;
  });
  await page.goto(`${creatorUrl}/api/qa/login/`);
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/signup\/complete\?/);
  await expect(page.locator(".legal-required-form")).toBeVisible();
  expect(sessionReads).toBe(0);
  await page.evaluate(() => {
    (window as Window & { entryMarker?: string }).entryMarker = "same-document";
  });
  await page.locator('input[name="age_confirmed"]').check();
  await page.locator('input[name="terms_accepted"]').check();
  let release!: () => void, requested!: () => void;
  const hold = new Promise<void>((resolve) => (release = resolve));
  const started = new Promise<void>((resolve) => (requested = resolve));
  await page.route(`${creatorUrl}/?*`, async (route) => {
    if (route.request().headers().rsc !== "1") return route.continue();
    const response = await route.fetch();
    requested();
    await hold;
    await route.fulfill({ response });
  });
  try {
    await page.getByRole("button", { name: "확인하고 계속하기", exact: true }).click();
    await started;
    await expect(page.locator(".legal-required-form")).toHaveAttribute("aria-busy", "true");
    await expect(page.getByRole("button", { name: "저장 중…", exact: true })).toBeDisabled();
  } finally {
    release();
  }
  await expect(page).toHaveURL(`${creatorUrl}/`);
  await expect(
    page.getByRole("heading", { name: "내 YouTube 채널을 연결하세요", exact: true }),
  ).toBeVisible();
  expect(await page.evaluate(() => (window as Window & { entryMarker?: string }).entryMarker)).toBe(
    "same-document",
  );
  const me = await (await page.request.get(`${creatorUrl}/api/auth/me/`)).json();
  expect(me.legal_state.required).toEqual([]);
});
