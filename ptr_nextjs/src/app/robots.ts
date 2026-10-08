import type { MetadataRoute } from "next";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";
import { publicRobots } from "@/lib/seo";

export default async function robots(): Promise<MetadataRoute.Robots> {
  const surface = await currentSurface();
  if (surface === "unknown") return { rules: { userAgent: "*", disallow: "/" } };

  return publicRobots(SURFACE_URLS[surface]);
}
