import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "포투런 · Porturun",
    short_name: "포투런",
    description: "좋은 제품과 필요한 사람 사이.",
    lang: "ko",
    start_url: "/",
    scope: "/",
    display: "minimal-ui",
    background_color: "#ffffff",
    theme_color: "#ffffff",
    icons: [
      { src: "/brand/icon-circle-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/brand/icon-circle-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/brand/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
