import type { Metadata } from "next";

export const SITE_NAME_KO = "포투런";
export const SITE_NAME_LATIN = "Porturun";
export const SITE_DESCRIPTION =
  "인플루언서와 광고주의 협업을 연결하는 포투런. 채널 성과를 확인하고 광고주에 역제안하고 협업을 진행하세요.";
export const SITE_ORIGIN = new URL(
  process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
);

export function publicPageMetadata(title: string, description: string, path: string): Metadata {
  const url = new URL(path, SITE_ORIGIN).toString();
  const image = new URL("/brand/social-card.png", SITE_ORIGIN).toString();

  return {
    title,
    description,
    alternates: { canonical: url },
    robots: { index: true, follow: true },
    openGraph: {
      title,
      description,
      url,
      siteName: `${SITE_NAME_KO} · ${SITE_NAME_LATIN}`,
      locale: "ko_KR",
      type: "website",
      images: [{ url: image, width: 1200, height: 630, alt: "포투런" }],
    },
    twitter: { card: "summary_large_image", title, description, images: [image] },
  };
}
