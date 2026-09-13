import type { Metadata } from "next";
import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";
import { KOREAN_DESCRIPTION, KOREAN_TITLE, SITE_NAME_EN, SITE_NAME_KO, absoluteUrl, serializeJsonLd } from "@/lib/site";

export const metadata: Metadata = {
  title: { absolute: KOREAN_TITLE },
  description: KOREAN_DESCRIPTION,
  alternates: {
    canonical: "/",
    languages: { "ko-KR": "/", "en-US": "/en", "x-default": "/" },
  },
  openGraph: {
    type: "website",
    locale: "ko_KR",
    alternateLocale: ["en_US"],
    url: "/",
    siteName: `${SITE_NAME_KO} · ${SITE_NAME_EN}`,
    title: KOREAN_TITLE,
    description: KOREAN_DESCRIPTION,
    images: [{ url: "/brand/social-card.png", width: 1200, height: 630, alt: "포투런 — 제품 URL로 시작하는 소액 광고" }],
  },
};

const structuredData = {
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "Organization",
      "@id": absoluteUrl("/#organization"),
      name: SITE_NAME_KO,
      alternateName: SITE_NAME_EN,
      url: absoluteUrl("/"),
      logo: { "@type": "ImageObject", url: absoluteUrl("/brand/icon-circle-512.png"), width: 512, height: 512 },
      description: KOREAN_DESCRIPTION,
    },
    {
      "@type": "WebSite",
      "@id": absoluteUrl("/#website"),
      url: absoluteUrl("/"),
      name: SITE_NAME_KO,
      alternateName: SITE_NAME_EN,
      inLanguage: ["ko-KR", "en-US"],
      publisher: { "@id": absoluteUrl("/#organization") },
    },
    {
      "@type": "Service",
      "@id": absoluteUrl("/#service"),
      name: "포투런 소액 광고 액셀러레이터",
      alternateName: "Porturun Small-Budget Advertising Accelerator",
      url: absoluteUrl("/"),
      description: KOREAN_DESCRIPTION,
      serviceType: ["AI 광고 소재 제작", "소액 Meta 광고 테스트", "시장 반응 검증"],
      areaServed: { "@type": "Country", name: "대한민국" },
      audience: { "@type": "Audience", audienceType: "소규모 사업자, 초기 창업자, 1인 사업자" },
      provider: { "@id": absoluteUrl("/#organization") },
    },
  ],
};

export default function Home() {
  return <>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serializeJsonLd(structuredData) }} />
    <Suspense fallback={<main id="main" role="status">내 광고 화면을 준비하고 있어요…</main>}><EntryFunnel /></Suspense>
  </>;
}
