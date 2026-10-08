import { headers } from "next/headers";
import { hostMatchesUrl, surfaceForHost, type Surface } from "./surface-host";

export const SURFACE_URLS = {
  main: process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
  influencer:
    process.env.INFLUENCER_SITE_URL ||
    process.env.PUBLIC_SITE_URL ||
    process.env.NEXT_PUBLIC_SITE_URL ||
    "http://localhost:3000",
  advertiser: process.env.ADVERTISER_SITE_URL || "http://localhost:3200",
};

export { surfaceForHost } from "./surface-host";

export async function currentSurface() {
  return surfaceForHost((await headers()).get("host"), SURFACE_URLS as Record<Surface, string>);
}

export async function isPublicSurface() {
  const host = (await headers()).get("host");
  return hostMatchesUrl(host, SURFACE_URLS.main);
}

export const influencerMain = hostMatchesUrl(
  new URL(SURFACE_URLS.main).host,
  SURFACE_URLS.influencer,
);
