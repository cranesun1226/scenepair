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
    ] }, { source: "/s/:path*", headers: [{ key: "Referrer-Policy", value: "no-referrer" }] }];
    const privatePages = ["/login", "/signup", "/consents", "/account/:path*", "/advertiser/:path*", "/s/:path*"];
    return [...security, ...privatePages.map(source => ({ source, headers: [{ key: "Cache-Control", value: "private, no-store" }] }))];
  },
};
export default config;
