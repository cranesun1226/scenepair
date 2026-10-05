import type { MetadataRoute } from "next";
import { SITE_ORIGIN } from "@/lib/site";
import { currentSurface } from "@/lib/surface";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  if ((await currentSurface()) !== "main") return [];

  return ["/", "/terms", "/privacy"].map((path) => ({
    url: new URL(path, SITE_ORIGIN).toString(),
  }));
}
