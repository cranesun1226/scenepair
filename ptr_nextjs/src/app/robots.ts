import type { MetadataRoute } from "next";
import { SITE_ORIGIN } from "@/lib/site";
import { currentSurface } from "@/lib/surface";

export default async function robots(): Promise<MetadataRoute.Robots> {
  const surface = await currentSurface();
  if (surface === "unknown") return { rules: { userAgent: "*", disallow: "/" } };

  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/api/", "/admin/"],
    },
    ...(surface === "main" ? { sitemap: new URL("/sitemap.xml", SITE_ORIGIN).toString() } : {}),
  };
}
