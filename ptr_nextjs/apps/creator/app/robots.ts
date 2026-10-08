import { SURFACE_URLS } from "@/lib/surface";
export default function robots() {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: [
        "/api/",
        "/console",
        "/settings",
        "/onboarding",
        "/login",
        "/signup",
        "/connect",
        "/payments",
        "/reset-password",
      ],
    },
    sitemap: new URL("/sitemap.xml", SURFACE_URLS.influencer).toString(),
  };
}
