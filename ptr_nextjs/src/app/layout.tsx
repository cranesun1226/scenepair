import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./globals.css";
import "./chat.css";
import "./console.css";
import "./enrollment.css";
import "./refactor.css";
import "./console-loading.css";
import "./proposal.css";
import "./interaction.css";
import "./credits.css";
import "./legal.css";
import "./context-panel.css";
import "./home.css";
import "./channel.css";
import "./video-review.css";

import { SITE_DESCRIPTION, SITE_NAME_KO, SITE_NAME_LATIN, SITE_ORIGIN } from "@/lib/site";
import { PerformanceMetrics } from "@/components/performance-metrics";

// 루트 레이아웃은 정적으로 둔다. 호스트별 분기는 각 경로에서만 읽어
// 문서·메타 경로가 정적 캐시를 타도록 한다.
export const metadata: Metadata = {
  title: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
  description: SITE_DESCRIPTION,
  metadataBase: SITE_ORIGIN,
  applicationName: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
  robots: { index: false, follow: false },
  icons: {
    icon: { url: "/brand/favicon-porturun.png", sizes: "96x96", type: "image/png" },
    apple: "/apple-icon.png",
  },
  verification: { other: { "msvalidate.01": "B932122A166C44487766D962897728EB" } },
  referrer: "same-origin",
};

export const viewport: Viewport = {
  themeColor: "#ffffff",
  colorScheme: "light",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body>
        <a href="#main" className="skip-link">
          본문으로 건너뛰기
        </a>
        {children}
        <PerformanceMetrics />
      </body>
    </html>
  );
}
