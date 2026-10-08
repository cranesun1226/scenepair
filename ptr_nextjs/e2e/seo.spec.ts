import { expect, test } from "@playwright/test";
import { businessUrl, creatorUrl } from "./qa";

test.use({ javaScriptEnabled: false });

const main = new URL(creatorUrl).origin;
const advertiser = new URL(businessUrl).origin;
const unified = process.env.QA_UNIFIED_AUTH === "True";

test("공개 랜딩은 JS 없이 검색 메타와 구조화 데이터를 제공한다", async ({ page }) => {
  test.skip(!unified, "공개 역할 랜딩이 활성화된 환경에서 검사한다.");
  for (const origin of [main, advertiser]) {
    const response = await page.goto(`${origin}/?utm_source=seo-test`);
    expect(response?.status()).toBe(200);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", "index, follow");
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", origin);
    await expect(page.locator('meta[property="og:url"]')).toHaveAttribute("content", origin);
    await expect(page.locator("h1")).toHaveCount(1);
    const data = JSON.parse(await page.locator('script[type="application/ld+json"]').innerText());
    expect(
      data["@graph"].find((item: { "@type": string }) => item["@type"] === "WebSite").url,
    ).toBe(`${origin}/`);
    expect(
      data["@graph"].find((item: { "@type": string }) => item["@type"] === "Organization").url,
    ).toBe(`${main}/`);
    expect(
      data["@graph"].find((item: { "@type": string }) => item["@type"] === "Organization").logo,
    ).toBe(`${main}/brand/logo-porturun.png`);
  }
});

test("공개 문서의 메타는 두 호스트에서 메인 canonical을 사용한다", async ({ page }) => {
  for (const origin of [main, advertiser]) {
    for (const path of ["/pricing", "/terms", "/privacy"]) {
      expect((await page.goto(origin + path))?.status()).toBe(200);
      await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", "index, follow");
      await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", main + path);
      await expect(page.locator("h1")).toHaveCount(1);
    }
  }
});

test("robots와 사이트맵은 공개 URL을 발견시키고 중복·내부 URL을 제외한다", async ({ request }) => {
  for (const origin of [main, advertiser]) {
    const response = await request.get(`${origin}/robots.txt`);
    expect(response.status()).toBe(200);
    const robots = await response.text();
    expect(robots).toContain(`Sitemap: ${origin}/sitemap.xml`);
    for (const path of ["/login", "/signup", "/pricing", "/terms", "/privacy"]) {
      expect(robots).not.toContain(`Disallow: ${path}`);
    }
    const sitemap = await request.get(`${origin}/sitemap.xml`);
    expect(sitemap.status()).toBe(200);
    const urls = [...(await sitemap.text()).matchAll(/<loc>(.*?)<\/loc>/g)].map(
      (match) => match[1],
    );
    expect(urls).toEqual(
      origin === main
        ? [`${main}/`, `${main}/pricing`, `${main}/terms`, `${main}/privacy`]
        : unified
          ? [`${advertiser}/`]
          : [],
    );
  }
});

test("인증 화면은 noindex이며 익명 콘솔과 내부 경로는 공개되지 않는다", async ({
  page,
  request,
}) => {
  for (const origin of [main, advertiser]) {
    for (const path of ["/login", "/signup", "/payments/return"]) {
      await page.goto(origin + path);
      await expect(page.locator('meta[name="robots"]')).toHaveAttribute(
        "content",
        "noindex, nofollow",
      );
      await expect(page.locator('link[rel="canonical"]')).toHaveCount(0);
    }
    for (const path of ["/console", "/settings"]) {
      const response = await request.get(origin + path, { maxRedirects: 0 });
      expect(response.status()).toBe(307);
      expect(response.headers().location).toMatch(/^\/login\?next=/);
    }
    for (const path of ["/seo-test-not-found", "/product-surfaces/creator"]) {
      expect((await request.get(origin + path, { maxRedirects: 0 })).status()).toBe(404);
    }
  }
});

test("이전 호스트의 공개 문서와 인증 진입은 다른 이동 정책을 사용한다", async ({ request }) => {
  const legacy = process.env.QA_LEGACY_CREATOR_URL;
  test.skip(!legacy, "격리된 이전 호스트 주소가 필요하다.");
  for (const path of ["/", "/pricing", "/terms", "/privacy"]) {
    const response = await request.get(legacy + path, { maxRedirects: 0 });
    expect(response.status()).toBe(308);
    expect(response.headers().location).toBe(main + path);
  }
  const response = await request.get(`${legacy}/connect?code=synthetic&state=synthetic`, {
    maxRedirects: 0,
  });
  expect(response.status()).toBe(307);
  expect(response.headers().location).toBe(`${main}/connect`);
});

test("두 호스트의 검색 아이콘은 현재 브랜드의 정사각 PNG를 공개한다", async ({ page, request }) => {
  for (const origin of [main, advertiser]) {
    await page.goto(`${origin}/pricing`);
    const icon = page.locator('link[rel="icon"][href="/brand/favicon-porturun.png"]');
    await expect(icon).toHaveAttribute("sizes", "96x96");
    await expect(icon).toHaveAttribute("type", "image/png");
    for (const [path, size] of [
      ["/brand/favicon-porturun.png", 96],
      ["/brand/logo-porturun.png", 512],
    ] as const) {
      const response = await request.get(origin + path);
      expect(response.status()).toBe(200);
      expect(response.headers()["content-type"]).toContain("image/png");
      const png = await response.body();
      expect(png.subarray(1, 4).toString()).toBe("PNG");
      expect(png.readUInt32BE(16)).toBe(size);
      expect(png.readUInt32BE(20)).toBe(size);
    }
  }
});

test("검색엔진 소유 확인 자료를 익명으로 제공한다", async ({ page, request }) => {
  for (const origin of [main, advertiser]) {
    await page.goto(origin);
    await expect(page.locator('head meta[name="msvalidate.01"]')).toHaveAttribute(
      "content",
      "B932122A166C44487766D962897728EB",
    );
    const file = "navera7790bbcb51aee17d9f6d7a5cdef0cc4.html";
    const response = await request.get(`${origin}/${file}`, { maxRedirects: 0 });
    expect(response.status()).toBe(200);
    expect(await response.text()).toBe(`naver-site-verification: ${file}`);
  }
});
