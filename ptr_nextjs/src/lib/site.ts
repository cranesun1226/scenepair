export const SITE_NAME_KO = "포투런";
export const SITE_NAME_EN = "Porturun";
export const SITE_ORIGIN = new URL(process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3100");

export const KOREAN_TITLE = "포투런(Porturun) | 제품 URL로 시작하는 소액 Meta 광고";
export const KOREAN_DESCRIPTION =
  "포투런은 소규모 사업자와 초기 창업자를 위한 소액 광고 액셀러레이터입니다. 제품 URL을 분석해 AI 광고 소재를 만들고 Meta 광고로 시장 반응을 검증합니다.";
export const ENGLISH_TITLE = "Porturun | Small-budget Meta ad testing for your product";
export const ENGLISH_DESCRIPTION =
  "Porturun is a small-budget advertising accelerator that turns a product URL into reviewed AI ad creatives and a measurable Meta ad test.";

export const PRIVATE_ROUTES = [
  "/admin",
  "/api",
  "/s/",
  "/login",
  "/signup",
  "/consents",
  "/account",
  "/advertiser",
  "/meta/data-deletion",
];

export function absoluteUrl(path = "/") {
  return new URL(path, SITE_ORIGIN).toString();
}

export function serializeJsonLd(value: unknown) {
  return JSON.stringify(value).replace(/</g, "\\u003c");
}
