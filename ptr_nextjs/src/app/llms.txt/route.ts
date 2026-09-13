import { absoluteUrl } from "@/lib/site";

export const dynamic = "force-static";

const content = `# 포투런

> 포투런은 소규모 사업자와 초기 창업자를 위한 소액 광고 액셀러레이터입니다.

## 현재 서비스

- 제품 URL을 분석해 AI 광고 방향과 소재를 준비하고, 운영팀과 사용자가 검토·승인한 소재를 소액 Meta 광고 테스트로 연결합니다.
- 주요 대상은 공개된 디지털 제품이 있는 소규모 사업자, 초기 창업자, 1인 사업자입니다.
- SaaS, 앱, 웹 서비스, 디지털 콘텐츠를 우선 지원합니다.
- Meta 노출·클릭, 서버에서 확인한 제품 방문, 광고비와 방문 효율을 측정합니다. 이 지표를 매출 보장으로 안내하지 않습니다.

## 현재 서비스가 아닌 것

- 포투런은 AI 투자, 자동매매, 암호화폐 또는 금융 백테스트 플랫폼이 아닙니다.

## 핵심 흐름

1. 공개된 제품 URL과 제품 정보를 제출합니다.
2. 제품 분석, 예상 고객과 서로 다른 광고 방향을 검토합니다.
3. 실제 사용할 이미지와 문구를 확인하고 승인합니다. 승인하지 않은 소재는 게시하지 않습니다.
4. 필요한 검토와 결제 확인 후 소액 Meta 광고 테스트에 참가합니다.
5. 클릭과 서버에서 확인한 제품 방문을 바탕으로 개선, 재시도 또는 다음 단계를 판단합니다.

## 공식 공개 페이지

- 서비스 홈: ${absoluteUrl("/")}
- 제품 찾기: ${absoluteUrl("/find")}
- 이용약관: ${absoluteUrl("/terms")}
- 개인정보 처리방침: ${absoluteUrl("/privacy")}

최종 갱신: 2026-09-13
`;

export function GET() {
  return new Response(content, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600, stale-while-revalidate=86400",
    },
  });
}
