import type { MetadataRoute } from "next";
import { SITE_ORIGIN } from "@/lib/site";
import { currentSurface, isPublicSurface } from "@/lib/surface";

export default async function robots(): Promise<MetadataRoute.Robots> {
  const surface = await currentSurface();
  if (surface === "unknown") return { rules: { userAgent: "*", disallow: "/" } };

  // 법률 문서는 정적이라 호스트별 메타를 둘 수 없다. 역할 호스트에서는
  // 크롤러 차단을 걸어 기존 noindex와 같은 효과를 유지한다.
  const disallow = (await isPublicSurface())
    ? [
        "/api/",
        "/admin/",
        "/console",
        "/settings",
        "/login",
        "/signup",
        "/onboarding",
        "/product-surfaces/",
      ]
    : [
        "/api/",
        "/admin/",
        "/console",
        "/settings",
        "/login",
        "/signup",
        "/onboarding",
        "/product-surfaces/",
        "/privacy",
        "/terms",
      ];
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow,
    },
    ...((await isPublicSurface())
      ? { sitemap: new URL("/sitemap.xml", SITE_ORIGIN).toString() }
      : {}),
  };
}
