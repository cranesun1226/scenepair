import type { Metadata } from "next";

export const SITE_NAME_KO = "포투런";
export const SITE_NAME_LATIN = "Porturun";
export const SITE_DESCRIPTION =
  "인플루언서를 위한 광고 협업 플랫폼 포투런. YouTube 채널과 협업 조건을 등록하고 광고주 탐색부터 제안, 대화와 진행 관리까지 이어가세요.";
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
