import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/static/pretendard.css";
import "./globals.css";

import { BrandLogo } from "@/components/brand-logo";
import { SITE_DESCRIPTION, SITE_NAME_KO, SITE_NAME_LATIN, SITE_ORIGIN } from "@/lib/site";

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

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body>
        <a href="#main" className="skip-link">본문으로 건너뛰기</a>
        <header className="site-header">
          <BrandLogo />
        </header>
        {children}
        <footer className="site-footer">
          <span>© {new Date().getFullYear()} Porturun</span>
        </footer>
      </body>
    </html>
  );
}
