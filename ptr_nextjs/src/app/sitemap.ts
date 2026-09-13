import type { MetadataRoute } from "next";
import { absoluteUrl } from "@/lib/site";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    {
      url: absoluteUrl("/"),
      changeFrequency: "weekly",
      priority: 1,
      alternates: { languages: { "ko-KR": absoluteUrl("/"), "en-US": absoluteUrl("/en"), "x-default": absoluteUrl("/") } },
    },
    {
      url: absoluteUrl("/en"),
      changeFrequency: "weekly",
      priority: 0.8,
      alternates: { languages: { "ko-KR": absoluteUrl("/"), "en-US": absoluteUrl("/en"), "x-default": absoluteUrl("/") } },
    },
    { url: absoluteUrl("/find"), changeFrequency: "daily", priority: 0.7 },
    { url: absoluteUrl("/terms"), changeFrequency: "monthly", priority: 0.2 },
    { url: absoluteUrl("/privacy"), changeFrequency: "monthly", priority: 0.2 },
  ];
}
