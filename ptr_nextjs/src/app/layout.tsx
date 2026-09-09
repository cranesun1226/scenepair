import type { Metadata } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";
import { Footer, Header } from "@/components/shell";

export const metadata: Metadata = {
  title: { default: "포투런 · 만든 제품을, 필요한 사람에게", template: "%s · 포투런" },
  description: "제품 주소를 제출하고, 필요한 사용자와 연결될 기회를 만나보세요.",
  icons: { icon: "/brand/porturun-logo.png" },
  referrer: "same-origin",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="ko" data-scroll-behavior="smooth"><body><a href="#main" className="skip-link">본문으로 건너뛰기</a><Header />{children}<Footer /></body></html>;
}
