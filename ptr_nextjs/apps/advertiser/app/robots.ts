import { SURFACE_URLS } from "@/lib/surface";
import { publicRobots } from "@/lib/seo";
export default function robots() {
  return publicRobots(SURFACE_URLS.advertiser);
}
