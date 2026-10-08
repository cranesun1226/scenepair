import { SURFACE_URLS } from "@/lib/surface";
export default function sitemap() {
  return ["/"].map((path) => ({ url: new URL(path, SURFACE_URLS.advertiser).toString() }));
}
