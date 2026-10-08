import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  devIndicators: false,
  // Docker가 loopback 포트만 노출하므로 localhost와 127.0.0.1 모두에서 개발 화면을 점검할 수 있어야 한다.
  allowedDevOrigins: ["localhost", "127.0.0.1"],
  skipTrailingSlashRedirect: true,
  async rewrites() {
    const api = process.env.API_ORIGIN || "http://127.0.0.1:8100";
    // src/lib/posthog.ts의 POSTHOG_PROXY_PATH와 동일하게 유지한다(일치 테스트 있음).
    const posthogPath = "/phx-relay";
    // 리라이트 목적지는 빌드 시점에 고정되므로 운영 POSTHOG_HOST는 빌드 인자로 넘긴다.
    const posthogApi = (process.env.POSTHOG_HOST || "https://us.i.posthog.com").replace(/\/$/, "");
    const posthogAssets = posthogApi.includes(".i.posthog.com")
      ? posthogApi.replace(".i.posthog.com", "-assets.i.posthog.com")
      : posthogApi;
    return [
      { source: "/api/:path*/", destination: `${api}/api/:path*/` },
      { source: "/vhxnfjsqnwkehlwk!", destination: `${api}/vhxnfjsqnwkehlwk!` },
      { source: "/vhxnfjsqnwkehlwk!/:path*/", destination: `${api}/vhxnfjsqnwkehlwk!/:path*/` },
      { source: "/static/:path*", destination: `${api}/static/:path*` },
      { source: `${posthogPath}/static/:path*`, destination: `${posthogAssets}/static/:path*` },
      { source: `${posthogPath}/array/:path*`, destination: `${posthogAssets}/array/:path*` },
      { source: `${posthogPath}/:path*`, destination: `${posthogApi}/:path*` },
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
      // 콘솔 화면은 로그아웃 후 뒤로가기로 복원되지 않도록 저장하지 않는다.
      {
        source: "/",
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      },
      {
        source: "/connect",
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      },
      {
        source: "/signup/:path*",
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      },
      ...[
        "/console/:path*",
        "/settings/:path*",
        "/login",
        "/onboarding/:path*",
        "/product-surfaces/:path*",
      ].map((source) => ({
        source,
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      })),
      // 재설정 토큰이 주소에 실리므로 저장하지 않는다.
      {
        source: "/payments/:path*",
        headers: [
          { key: "Cache-Control", value: "private, no-store" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
      {
        source: "/reset-password",
        headers: [{ key: "Cache-Control", value: "private, no-store" }],
      },
    ];
  },
};

// SENTRY_AUTH_TOKEN이 없으면 소스맵 업로드만 건너뛰고 빌드는 그대로 통과한다.
export default withSentryConfig(config, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  silent: !process.env.CI,
  tunnelRoute: "/sentry-tunnel",
});
