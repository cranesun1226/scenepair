import type { MetadataRoute } from "next";
import { PRIVATE_ROUTES, absoluteUrl } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  const publicCrawlerRule = { allow: "/", disallow: PRIVATE_ROUTES };

  return {
    rules: [
      { userAgent: "*", ...publicCrawlerRule },
      { userAgent: ["Yeti", "OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "Google-Extended"], ...publicCrawlerRule },
    ],
    sitemap: absoluteUrl("/sitemap.xml"),
    host: absoluteUrl("/"),
  };
}
