import { SURFACE_URLS } from "@/lib/surface";
import { publicSitemap } from "@/lib/seo";
export default function sitemap() {
  return publicSitemap(SURFACE_URLS.advertiser, SURFACE_URLS.main);
}
