import { absoluteUrl } from "@/lib/site";

export const dynamic = "force-static";

const content = `# Porturun (포투런)

> Porturun is a small-budget advertising accelerator for small businesses and early-stage founders. 포투런은 소규모 사업자와 초기 창업자를 위한 소액 광고 액셀러레이터입니다.

## Current service / 현재 서비스

- Korean: 제품 URL을 분석해 AI 광고 방향과 소재를 준비하고, 운영팀과 사용자가 검토·승인한 소재를 소액 Meta 광고 테스트로 연결합니다.
- English: Porturun turns a public product URL into reviewed AI-assisted ad creatives and a small, measurable Meta advertising test.
- Primary audience: small businesses, early-stage founders, and solo founders with a publicly accessible digital product.
- Initial product focus: SaaS, apps, web services, and digital content.
- Primary measurement: Meta impressions and clicks, verified product visits, spend, and visit efficiency. Porturun does not present these signals as guaranteed sales.

## What Porturun is not / 현재 서비스가 아닌 것

- Porturun is not an AI trading, automated trading, investment, cryptocurrency, or financial backtesting platform.
- 포투런은 AI 투자, 자동매매, 암호화폐 또는 금융 백테스트 플랫폼이 아닙니다.

## Core workflow / 핵심 흐름

1. Submit a public product URL and supporting facts.
2. Review product analysis, audience hypotheses, and distinct advertising directions.
3. Review and approve the exact images and copy. Unapproved creatives are not published.
4. Join a small-budget Meta ad test after the applicable review and payment confirmation.
5. Use click and verified product-visit signals to decide whether to improve, retry, or advance.

## Canonical public pages

- Korean homepage: ${absoluteUrl("/")}
- English overview: ${absoluteUrl("/en")}
- Product discovery: ${absoluteUrl("/find")}
- Terms: ${absoluteUrl("/terms")}
- Privacy policy: ${absoluteUrl("/privacy")}

Last updated: 2026-09-13
`;

export function GET() {
  return new Response(content, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600, stale-while-revalidate=86400",
    },
  });
}
