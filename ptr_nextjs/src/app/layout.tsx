import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";
import { Footer, Header } from "@/components/shell";
import { KOREAN_DESCRIPTION, KOREAN_TITLE, SITE_NAME_KO, SITE_NAME_LATIN, SITE_ORIGIN, absoluteUrl } from "@/lib/site";

const socialImage = { url: absoluteUrl("/brand/social-card.png"), width: 1200, height: 630, alt: "포투런 — 제품 URL로 시작하는 소액 광고" };

export const metadata: Metadata = {
  title: { default: KOREAN_TITLE, template: `%s | ${SITE_NAME_KO}(${SITE_NAME_LATIN})` },
  description: KOREAN_DESCRIPTION,
  metadataBase: SITE_ORIGIN,
  applicationName: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
  creator: SITE_NAME_KO,
  publisher: SITE_NAME_KO,
  category: "advertising",
  keywords: ["포투런", "Porturun", "소액 광고", "Meta 광고", "AI 광고 소재", "광고 소재 제작", "광고 테스트", "시장 반응 검증", "스타트업 광고", "초기 창업자 광고", "1인 사업자 광고", "SaaS 광고"],
  openGraph: {
    type: "website",
    locale: "ko_KR",
    siteName: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
    title: KOREAN_TITLE,
    description: KOREAN_DESCRIPTION,
    images: [socialImage],
  },
  twitter: { card: "summary_large_image", title: KOREAN_TITLE, description: KOREAN_DESCRIPTION, images: [socialImage] },
  robots: {
    index: true,
    follow: true,
    googleBot: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1, "max-video-preview": -1 },
  },
  verification: {
    other: {
      "naver-site-verification": "abe41eb45cb47ede91dde4e5b089042df8ea64ee",
    },
  },
  icons: { icon: "/favicon.ico", apple: "/apple-icon.png" },
  referrer: "same-origin",
};

export const viewport: Viewport = { themeColor: "#ffffff", colorScheme: "light" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="ko" data-scroll-behavior="smooth"><body><a href="#main" className="skip-link">본문으로 건너뛰기</a><Header />{children}<Footer /></body></html>;
}
