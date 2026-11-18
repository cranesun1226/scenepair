import type { Metadata } from "next";

import { scenePairRoutes } from "./scenepair-routes.ts";

export const SITE_NAME_KO = scenePairRoutes ? "씬페어" : "포투런";
export const SITE_NAME_LATIN = scenePairRoutes ? "ScenePair" : "Porturun";
export const SITE_DESCRIPTION = scenePairRoutes
  ? "PPL 사례를 탐색하고 브랜드와 크리에이터가 협업 상대를 찾는 씬페어입니다."
  : "PPL 하는 브랜드 찾기부터 제안·협의까지 포투런에 맡기세요. 인플루언서는 무료이고, PPL 단가는 내가 정해요.";
export const SITE_ORIGIN = new URL(
  process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
);

export function publicPageMetadata(
  title: string,
  description: string,
  path: string,
  origin: URL = SITE_ORIGIN,
): Metadata {
  const url = new URL(path, origin).toString();
  const image = new URL("/brand/social-card.png", origin).toString();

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
