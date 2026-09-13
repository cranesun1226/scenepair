import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  devIndicators: false,
  skipTrailingSlashRedirect: true,
  async rewrites() {
    const api = process.env.API_ORIGIN || "http://127.0.0.1:8100";
    return [
      { source: "/api/:path*/", destination: `${api}/api/:path*/` },
      { source: "/admin/:path*/", destination: `${api}/admin/:path*/` },
      { source: "/static/:path*", destination: `${api}/static/:path*` },
    ];
  },
  async headers() {
    const security = [{ source: "/:path*", headers: [
      { key: "Referrer-Policy", value: "same-origin" },
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
    ] }];
    const privatePages = ["/login", "/signup", "/consents", "/account/:path*", "/advertiser/:path*", "/meta/data-deletion/:path*"];
    return [...security, ...privatePages.map(source => ({ source, headers: [
      { key: "Cache-Control", value: "private, no-store" },
      { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
    ] }))];
  },
};
export default config;
