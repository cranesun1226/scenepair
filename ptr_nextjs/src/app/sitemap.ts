import type { MetadataRoute } from "next";
import { currentSurface, isPublicSurface, SURFACE_URLS } from "@/lib/surface";
import { unifiedAuthEnabled } from "@/lib/auth-config";
import { publicSitemap } from "@/lib/seo";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  if (await isPublicSurface()) return publicSitemap(SURFACE_URLS.main, SURFACE_URLS.main);
  const surface = await currentSurface();
  // 구형 역할 홈은 로그인 화면이다. 공개 광고주 랜딩이 활성화된 경우만 포함한다.
  if (surface !== "advertiser" || !unifiedAuthEnabled()) return [];
  return publicSitemap(SURFACE_URLS.advertiser, SURFACE_URLS.main);
}
