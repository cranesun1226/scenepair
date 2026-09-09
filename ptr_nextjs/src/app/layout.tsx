import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";
import { Footer, Header } from "@/components/shell";

const siteUrl = new URL(process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3100");
const socialImage = { url: new URL("/brand/social-card.png", siteUrl).toString(), width: 1200, height: 630, alt: "포투런 — 좋은 제품과 필요한 사람 사이." };

export const metadata: Metadata = {
  title: { default: "포투런 · 만든 제품을, 필요한 사람에게", template: "%s · 포투런" },
  description: "제품 주소를 제출하고, 필요한 사용자와 연결될 기회를 만나보세요.",
  metadataBase: siteUrl,
  applicationName: "포투런",
  openGraph: { type: "website", locale: "ko_KR", siteName: "포투런", images: [socialImage] },
  twitter: { card: "summary_large_image", images: [socialImage] },
  referrer: "same-origin",
};

export const viewport: Viewport = { themeColor: "#ffffff", colorScheme: "light" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="ko" data-scroll-behavior="smooth"><body><a href="#main" className="skip-link">본문으로 건너뛰기</a><Header />{children}<Footer /></body></html>;
}
