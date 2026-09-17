import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  devIndicators: false,
  // Docker가 loopback 포트만 노출하므로 localhost와 127.0.0.1 모두에서 개발 화면을 점검할 수 있어야 한다.
  allowedDevOrigins: ["localhost", "127.0.0.1"],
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
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default config;
