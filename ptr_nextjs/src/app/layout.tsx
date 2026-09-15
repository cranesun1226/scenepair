import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";

import { SITE_DESCRIPTION, SITE_NAME_KO, SITE_NAME_LATIN, SITE_ORIGIN } from "@/lib/site";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

// 실행 환경의 역할별 URL을 정적 빌드의 로컬 주소로 고정하지 않는다.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
  description: SITE_DESCRIPTION,
  metadataBase: SITE_ORIGIN,
  applicationName: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
  robots: { index: false, follow: false },
  icons: { icon: "/favicon.ico", apple: "/apple-icon.png" },
  referrer: "same-origin",
};

export const viewport: Viewport = {
  themeColor: "#ffffff",
  colorScheme: "light",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const surface = await currentSurface();
  return (
    <html lang="ko">
      <body>
        <a href="#main" className="skip-link">본문으로 건너뛰기</a>
        {surface !== "main" ? <nav className="surface-back" aria-label="홈 이동"><a href={SURFACE_URLS.main} aria-label="홈화면으로 이동"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z" /></svg></a></nav> : null}
        {children}
        <footer className="site-footer">
          <span>© {new Date().getFullYear()} Porturun</span>
          <nav aria-label="서비스 안내"><a href="/privacy">개인정보 처리 안내</a><a href="/terms">이용 안내</a></nav>
        </footer>
      </body>
    </html>
  );
}
