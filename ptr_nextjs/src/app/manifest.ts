import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "포투런 · Porturun",
    short_name: "포투런",
    description: "새로운 서비스를 준비 중인 포투런입니다.",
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
