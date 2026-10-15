import { createHash, createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, type Page } from "@playwright/test";

const password =
  process.env.QA_ACCOUNT_PASSWORD ||
  readFileSync(resolve(__dirname, "../../.qa-password"), "utf8").trim();
if (password.length < 12) throw new Error("Run just qa-seed before browser tests.");
export const businessUrl = process.env.QA_BUSINESS_URL || "http://localhost:3200";
export const creatorUrl = process.env.QA_CREATOR_URL || "http://localhost:3000";
export const djangoUrl = process.env.QA_DJANGO_URL || "http://localhost:8100";

// Fixtures explicitly accept losing an earlier synthetic session's draft on account switch.
async function gotoForLogin(page: Page, url: string) {
  const acceptUnload = async (dialog: import("@playwright/test").Dialog) => {
    if (dialog.type() === "beforeunload") await dialog.accept();
  };
  page.on("dialog", acceptUnload);
  try {
    await page.goto(url);
  } finally {
    page.off("dialog", acceptUnload);
  }
}

export async function businessLogin(page: Page, username = "qa-local-business-main") {
  await gotoForLogin(page, `${businessUrl}/?auth=login`);
  // 서버의 기본 가입 폼이 URL을 읽어 로그인 폼으로 전환된 뒤 입력한다.
  await expect(page.getByRole("heading", { name: "광고주 로그인", exact: true })).toBeVisible();
  await page.getByLabel("이메일", { exact: true }).fill(`${username}@example.test`);
  await page.getByLabel("비밀번호", { exact: true }).fill(password);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(`${businessUrl}/`);
  if (username === "qa-local-business-main") {
    await expect(page.locator(".chat-panel input[aria-label='상대·협업 찾기']")).toHaveCount(1);
  }
}

/** 인플루언서 첫 화면은 홈이다. 채팅 보드에서 시작하는 시나리오는 showCreatorChat을 함께 쓴다. */
export async function creatorLogin(
  page: Page,
  username = "qa-local-creator-main",
  { landing = "home" }: { landing?: "chat" | "home" } = {},
) {
  await gotoForLogin(page, `${creatorUrl}/api/qa/login/`);
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page).toHaveURL(`${creatorUrl}/`);
  if (username === "qa-local-creator-main") {
    await expect(page.locator(".chat-panel input[aria-label='상대·협업 찾기']")).toHaveCount(1);
    // 로그인 직후 홈 틀이 그려진 뒤 다음 동작을 시작한다.
    await expect(page.locator(".creator-home").first()).toBeVisible();
    if (landing === "chat") await showCreatorChat(page);
  }
}

export async function operatorLogin(
  page: Page,
  username: "qa-local-operator-manager" | "qa-local-operator-viewer",
) {
  await page.goto(`${djangoUrl}/vhxnfjsqnwkehlwk!/login/`);
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password);
  await page.locator('input[type="submit"]').click();
  await expect(page).toHaveURL(`${djangoUrl}/vhxnfjsqnwkehlwk!/security/mfa/`);
  const seed = process.env.QA_ADMIN_TOTP_SECRET;
  if (!seed) throw new Error("Run scripts/test-e2e to use isolated administrator MFA fixtures.");
  const key = createHash("sha256")
    .update(seed + username)
    .digest();
  function token() {
    const counter = Buffer.alloc(8);
    counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
    const hash = createHmac("sha1", key).update(counter).digest();
    const offset = hash[hash.length - 1] & 15;
    return String((hash.readUInt32BE(offset) & 0x7fffffff) % 1000000).padStart(6, "0");
  }
  await page.getByLabel("인증 코드 또는 복구 코드", { exact: true }).fill(token());
  await page.locator('input[type="submit"]').click();
  if (page.url().includes("/security/mfa/")) {
    // 앞선 테스트가 사용한 TOTP를 재사용하지 않고 다음 코드로 로그인한다.
    await page.waitForTimeout(30100 - (Date.now() % 30000));
    await page.getByLabel("인증 코드 또는 복구 코드", { exact: true }).fill(token());
    await page.locator('input[type="submit"]').click();
  }
  await expect(page).toHaveURL(`${djangoUrl}/vhxnfjsqnwkehlwk!/`);
}

/** 문서를 다시 읽지 않고 사이드바에서 채팅 보드를 연다. 좁은 화면은 메뉴를 먼저 연다. */
export async function showCreatorChat(page: Page) {
  // 좁은 화면의 사이드바는 메뉴를 열어야 조작할 수 있다.
  if ((page.viewportSize()?.width || 1440) < 921)
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  const chat = page
    .getByRole("navigation")
    .getByRole("button", { name: "채팅", exact: true })
    .and(page.locator(":enabled"));
  await chat.click();
  await expect(page.locator(".chat-overview").first()).toBeVisible();
}

export async function openChat(page: Page, title: string) {
  const openSidebar = async () => {
    const menu = page.getByRole("button", { name: "메뉴 열기", exact: true });
    if (await menu.isVisible()) await menu.click();
    else await page.getByRole("button", { name: "전체 메뉴", exact: true }).click();
  };
  // 인플루언서 홈의 좁은 화면 메뉴에는 상대·협업 찾기이 없으므로 채팅 보드로 먼저 이동한다.
  if (await page.locator(".creator-home").first().isVisible()) await showCreatorChat(page);
  if (!(await page.locator(".chat-panel input[aria-label='상대·협업 찾기']").count())) {
    const chat = page.getByRole("navigation").getByRole("button", { name: "채팅", exact: true });
    if (!(await chat.isVisible())) await openSidebar();
    await chat.click();
  }
  await expect(page.locator(".chat-panel input[aria-label='상대·협업 찾기']")).toHaveCount(1);
  const search = page.locator(".chat-panel").getByRole("searchbox", { name: "상대·협업 찾기" });
  if ((page.viewportSize()?.width || 1440) <= 920 && !(await search.isVisible()))
    await openSidebar();
  await expect(search).toBeVisible();
  await search.fill(title);
  const selected = page.locator(".workspace-room-item[data-thread-id]:visible").first();
  await expect(selected).toBeVisible();
  const id = await selected.getAttribute("data-thread-id");
  await selected.click();
  await expect(page.locator(`[data-thread-id="${id}"]`)).toHaveAttribute("aria-current", "true");
  await expect(page.locator(".chat-main-header:visible")).toBeVisible();
  await expect(page.getByRole("region", { name: "채팅방", exact: true })).toBeVisible();
  const mobile = (page.viewportSize()?.width || 1440) < 921;
  if (mobile) await page.getByRole("button", { name: "협업 관리", exact: true }).click();
  const selector = page.getByRole("combobox", { name: "협업 정보 선택", exact: true });
  await expect(selector).toBeVisible();
  await expect(selector).toBeEnabled();
  let option: string | undefined;
  await expect
    .poll(
      async () => {
        option = await selector.locator("option").evaluateAll((nodes, text) => {
          const option = nodes.find((node) => node.textContent?.includes(text)) as
            HTMLOptionElement | undefined;
          return option?.value;
        }, title);
        return option;
      },
      { message: `협업 선택: ${title}` },
    )
    .toBeTruthy();
  await selector.selectOption(option!);
  if (mobile) await page.getByRole("button", { name: "협업 관리 닫기", exact: true }).click();
}
