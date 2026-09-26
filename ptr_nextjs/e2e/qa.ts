import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, type Page } from "@playwright/test";

const password = readFileSync(resolve(__dirname, "../../.qa-password"), "utf8").trim();
if (password.length < 12) throw new Error("Run just qa-seed before browser tests.");
export const businessUrl = process.env.QA_BUSINESS_URL || "http://localhost:3200";
export const creatorUrl = process.env.QA_CREATOR_URL || "http://localhost:3100";
export const djangoUrl = process.env.QA_DJANGO_URL || "http://localhost:8100";

export async function businessLogin(page: Page, username = "qa-local-business-main") {
  await page.goto(`${businessUrl}/?auth=login`);
  await page.getByLabel("이메일", { exact: true }).fill(`${username}@example.test`);
  await page.getByLabel("비밀번호", { exact: true }).fill(password);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(`${businessUrl}/`);
  if (username === "qa-local-business-main") {
    await expect(page.locator(".chat-panel input[aria-label='채팅 검색']")).toHaveCount(1);
  }
}

export async function creatorLogin(page: Page, username = "qa-local-creator-main") {
  await page.goto(`${creatorUrl}/api/qa/login/`);
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page).toHaveURL(`${creatorUrl}/`);
  if (username === "qa-local-creator-main") {
    await expect(page.locator(".chat-panel input[aria-label='채팅 검색']")).toHaveCount(1);
  }
}

export async function operatorLogin(page: Page, username: "qa-local-operator-manager" | "qa-local-operator-viewer") {
  await page.goto(`${djangoUrl}/admin/login/`);
  await page.locator('input[name="username"]').fill(username);
  await page.locator('input[name="password"]').fill(password);
  await page.locator('input[type="submit"]').click();
  await expect(page).toHaveURL(`${djangoUrl}/admin/`);
}

export async function openChat(page: Page, title: string) {
  await page.getByRole("searchbox", { name: "채팅 검색" }).fill(title);
  await page.locator(".workspace-room-item").filter({ hasText: title }).click();
  await expect(page.locator(".chat-main-header")).toContainText(title);
  await expect(page.getByRole("region", { name: "채팅방" })).toBeVisible();
}

/** 앞선 시나리오가 공개 의뢰를 추가해도 목표 캠페인을 볼 수 있게 펼친다. */
export async function showCompanyCampaigns(page: Page, companyName: string) {
  const company = page.getByRole("group", { name: "광고주 목록" }).locator(".directory-card")
    .filter({ hasText: companyName });
  await expect(company).toBeVisible();
  const more = company.getByRole("button", { name: /전체 \d+건 보기/ });
  if (await more.count()) await more.click();
  return company;
}
