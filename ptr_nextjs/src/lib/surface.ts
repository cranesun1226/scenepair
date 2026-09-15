import { headers } from "next/headers";

export const SURFACE_URLS = {
  main: process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
  influencer: process.env.INFLUENCER_SITE_URL || "http://localhost:3100",
  advertiser: process.env.ADVERTISER_SITE_URL || "http://localhost:3200",
};

export async function currentSurface() {
  const host = (await headers()).get("host")?.toLowerCase();
  return (Object.entries(SURFACE_URLS).find(([, url]) => new URL(url).host.toLowerCase() === host)?.[0] || "unknown") as "main" | "influencer" | "advertiser" | "unknown";
}
