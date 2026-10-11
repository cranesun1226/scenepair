import { expect, test } from "@playwright/test";
import { businessLogin, creatorLogin } from "./qa";

for (const side of ["creator", "business"] as const) {
  test(`${side} 계정 메뉴는 방향키로 열고 이동하며 Tab으로 원래 흐름에 돌아간다`, async ({
    page,
  }) => {
    await page.route("**/sentry-tunnel?*", (route) => route.fulfill({ json: {} }));
    await page.route("**/phx-relay/**", (route) => route.fulfill({ json: {} }));
    await (side === "creator" ? creatorLogin(page) : businessLogin(page));
    const mobile = (page.viewportSize()?.width ?? 1440) <= 920;
    const trigger = page.locator(".console-account-trigger");
    await expect(trigger).toBeEnabled();
    const firstMainControl =
      side === "creator"
        ? page.getByRole("button", { name: "집계 기준", exact: true })
        : page.getByRole("tab", { name: /^내 할 일/ });
    await expect(firstMainControl).toBeEnabled();
    if (mobile) await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    const menu = page.getByRole("menu", { name: "계정 메뉴" });
    const settings = menu.getByRole("menuitem", { name: "설정", exact: true });
    const logout = menu.getByRole("menuitem", { name: "로그아웃", exact: true });
    const previous = page
      .getByRole("region", { name: "채팅 목록", exact: true })
      .getByRole("button", { name: /^완료·종료/ });
    const next = mobile
      ? page.getByRole("button", { name: "메뉴 닫기", exact: true })
      : firstMainControl;
    await expect(previous).toBeVisible();
    await expect(previous).toBeEnabled();

    // 데이터가 준비된 화면의 실제 Tab 순서와 메뉴를 닫은 뒤의 순서를 비교한다.
    await trigger.focus();
    await expect(trigger).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(next).toBeFocused();
    await trigger.focus();
    await expect(trigger).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(previous).toBeFocused();

    await trigger.press("ArrowDown");
    await expect(settings).toBeFocused();
    await expect(trigger).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("ArrowUp");
    await expect(logout).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(settings).toBeFocused();
    await page.keyboard.press("End");
    await expect(logout).toBeFocused();
    await page.keyboard.press("Home");
    await expect(settings).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    await expect(trigger).toBeFocused();

    await trigger.press("ArrowUp");
    await expect(logout).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(menu).toHaveCount(0);
    await expect(next).toBeFocused();

    await trigger.press("Enter");
    await expect(settings).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(menu).toHaveCount(0);
    await expect(previous).toBeFocused();

    await trigger.click();
    await expect(menu).toBeVisible();
    await previous.focus();
    await expect(menu).toHaveCount(0);
    await expect(previous).toBeFocused();
  });
}
