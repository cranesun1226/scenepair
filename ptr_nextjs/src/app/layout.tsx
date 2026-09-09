import type { Metadata } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";
import { Footer, Header } from "@/components/shell";

export const metadata: Metadata = {
  title: { default: "Porturun — Just send us your URL.", template: "%s · Porturun" },
  description: "좋은 제품이 더 많은 사용자에게 닿을 수 있도록. 제품 URL을 제출하고 Porturun Growth Grant에 지원하세요.",
  referrer: "same-origin",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="ko" data-scroll-behavior="smooth"><body><a href="#main" className="skip-link">본문으로 건너뛰기</a><Header />{children}<Footer /></body></html>;
}
