import { expect, test } from "@playwright/test";

// Synthetic responses on a dedicated runtime; no service data or provider calls.
const home = process.env.QA_HOME_AUTH_URL;
test.skip(!home, "QA_HOME_AUTH_URL requires a runtime with UNIFIED_AUTH_ENABLED=true");
for (const provider of ["email", "kakao"] as const) {
  for (const role of ["creator", "business"] as const) {
    if ((role === "creator") !== (provider === "kakao")) continue;
    for (const width of [390, 1440]) {
      test(`${provider} ${role} signup completes without SMS at ${width}px`, async ({ page }) => {
        await page.setViewportSize({ width, height: 1000 });
        const target = role === "business" ? process.env.QA_ADVERTISER_HOME_AUTH_URL : home;
        test.skip(!target, "역할별 통합 인증 런타임이 필요합니다.");
        const destination = new URL("/synthetic-console", target!).href;
        const snapshots: { step: string; busy: boolean; leaving: boolean }[] = [];
        await page.exposeFunction("recordEntry", (snapshot: (typeof snapshots)[number]) =>
          snapshots.push(snapshot),
        );
        let entered!: () => void;
        const started = new Promise<void>((resolve) => (entered = resolve));
        let release!: () => void;
        const hold = new Promise<void>((resolve) => (release = resolve));
        await page.route(destination, async (route) => {
          entered();
          await hold;
          await route.fulfill({
            contentType: "text/html; charset=utf-8",
            body: "<main>작업 콘솔</main>",
          });
        });
        let completions = 0;
        let phoneRequests = 0;
        await page.route("**/api/entry/**", async (route) => {
          const path = new URL(route.request().url()).pathname;
          let response: object = {};
          if (path.includes("/phone/")) phoneRequests++;
          if (path.endsWith("/me/")) {
            response = {
              csrf_token: "synthetic-csrf",
              sms_configured: false,
              kakao_configured: true,
              pending: provider === "kakao" ? { step: "signup", role } : null,
            };
          } else if (path.endsWith("/email/start/")) {
            response = { step: "email_code", email: "member@example.com", email_expires_in: 300 };
          } else if (path.endsWith("/email/verify/")) {
            response = { step: "create_password" };
          } else if (path.endsWith("/email/password/")) {
            response = { step: "signup", role };
          } else if (path.endsWith("/role/")) {
            response = { step: "signup", role };
          } else if (path.endsWith("/complete/")) {
            completions++;
            const body = route.request().postDataJSON();
            expect(body).not.toHaveProperty("phone");
            expect(body.legal_acceptances).toBeTruthy();
            response = { step: "authenticated", destinations: [{ role, url: destination }] };
          }
          await route.fulfill({ json: response });
        });
        await page.goto(new URL("/login?next=%2Fconsole", target!).href);
        if (provider === "email") {
          await page.getByLabel("이메일 주소", { exact: true }).fill("member@example.com");
          await page.getByRole("button", { name: "이메일로 계속하기", exact: true }).click();
          await page.getByLabel("이메일 인증번호", { exact: true }).fill("123456");
          await page.getByRole("button", { name: "이메일 인증 확인", exact: true }).click();
          await page.getByLabel("새 비밀번호", { exact: true }).fill("Synthetic!Password123");
          await page.getByRole("button", { name: "계속하기", exact: true }).click();
        }
        // 역할은 도메인으로 고정된다. 홈 단가 데모의 형식 선택은 가입 패널 밖에 있다.
        await expect(page.locator(".home-auth").getByRole("radio")).toHaveCount(0);
        await expect(page.getByRole("button", { name: "역할 변경" })).toHaveCount(0);
        await expect(
          page.getByRole("link", {
            name: role === "creator" ? /광고주 서비스를/ : /인플루언서 서비스로/,
          }),
        ).toHaveAttribute(
          "href",
          role === "creator" ? process.env.QA_ADVERTISER_HOME_AUTH_URL! : home!,
        );
        await expect(page.getByRole("heading", { name: "가입을 마무리해 주세요" })).toBeVisible();
        await expect(page.getByRole("textbox", { name: "휴대폰 번호" })).toHaveCount(0);
        await expect(page.getByText("휴대폰 인증을 준비 중입니다.", { exact: false })).toHaveCount(
          0,
        );
        const complete = page.getByRole("button", { name: "가입 완료", exact: true });
        await expect(complete).toBeEnabled();
        await complete.click();
        expect(completions).toBe(0);
        await page.locator('input[name="age_confirmed"]').check();
        await page.locator('input[name="terms_accepted"]').check();
        await page.evaluate(() => {
          const panel = document.querySelector<HTMLElement>(".home-auth")!;
          const record = (leaving = false) =>
            (
              window as unknown as Window & {
                recordEntry: (value: object) => Promise<void>;
              }
            ).recordEntry({
              step: panel.dataset.step,
              busy: panel.getAttribute("aria-busy") === "true",
              leaving,
            });
          new MutationObserver(() => void record()).observe(panel, {
            attributes: true,
            attributeFilter: ["data-step", "aria-busy"],
          });
          window.addEventListener("beforeunload", () => void record(true));
        });
        await complete.click({ noWaitAfter: true });
        try {
          await started;
          await expect
            .poll(() =>
              snapshots.some(
                (snapshot) => snapshot.leaving && snapshot.step === "signup" && snapshot.busy,
              ),
            )
            .toBe(true);
        } finally {
          release();
        }
        await expect(page.getByText("작업 콘솔", { exact: true })).toBeVisible();
        expect(snapshots.some((snapshot) => snapshot.step === "authenticated")).toBe(false);
        expect(completions).toBe(1);
        expect(phoneRequests).toBe(0);
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        );
      });
    }
  }
}

for (const role of ["creator", "business"] as const) {
  test(`${role} exposes only its login method`, async ({ page }) => {
    const target = role === "business" ? process.env.QA_ADVERTISER_HOME_AUTH_URL : home;
    test.skip(!target, "역할별 통합 인증 런타임이 필요합니다.");
    await page.goto(target!);
    await expect(
      page.getByRole("heading", {
        name: role === "creator" ? "인플루언서로 시작하기" : "광고주로 시작하기",
      }),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "카카오 로그인", exact: true })).toHaveCount(
      role === "creator" ? 1 : 0,
    );
    await expect(page.getByLabel("이메일 주소", { exact: true })).toHaveCount(
      role === "business" ? 1 : 0,
    );
  });
}
