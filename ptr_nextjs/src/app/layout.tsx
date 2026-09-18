import type { Metadata, Viewport } from "next";
import Image from "next/image";
import logo from "../../public/brand/logo-color.webp";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";
import "./console.css";

import { SITE_DESCRIPTION, SITE_NAME_KO, SITE_NAME_LATIN, SITE_ORIGIN } from "@/lib/site";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";
import { hasSessionUser } from "@/lib/server-session";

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
  const loggedIn = surface === "main" ? false : await hasSessionUser();
  const showBack = surface !== "main" && !loggedIn;
  return (
    <html lang="ko">
      <body>
        <a href="#main" className="skip-link">본문으로 건너뛰기</a>
        {showBack ? <nav className="surface-back" aria-label="홈 이동"><a href={SURFACE_URLS.main} aria-label="포투런 홈으로 이동"><Image src={logo} alt="" className="surface-back-logo" /></a></nav> : null}
        {children}
        {surface === "main" ? <footer className="site-footer">
          <span>© {new Date().getFullYear()} Porturun</span>
          <nav aria-label="서비스 안내"><a href="/privacy">개인정보 처리 안내</a><a href="/terms">이용 안내</a></nav>
        </footer> : null}
      </body>
    </html>
  );
}
