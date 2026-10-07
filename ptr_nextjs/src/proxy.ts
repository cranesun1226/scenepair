import { NextResponse, type NextRequest } from "next/server";

import { fetchUpstreamSession } from "./lib/upstream-session";

import { legacySurfaceRedirect, surfaceForHost, type Surface } from "./lib/surface-host";
import {
  SESSION_HEADER,
  encodeSessionHeader,
  parseSetCookie,
  requestHeadersWithoutSession,
  sessionEndpointForSurface,
} from "./lib/session-transfer";

const SURFACE_URLS: Record<Surface, string> = {
  main: process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
  influencer:
    process.env.INFLUENCER_SITE_URL ||
    process.env.PUBLIC_SITE_URL ||
    process.env.NEXT_PUBLIC_SITE_URL ||
    "http://localhost:3000",
  advertiser: process.env.ADVERTISER_SITE_URL || "http://localhost:3200",
};

export const config = {
  matcher: ["/((?!_next/static|_next/image|api/|static/|phx-relay/|sentry-tunnel).*)"],
};

/**
 * 역할 진입점의 첫 화면을 SSR로 완성하기 위해 세션을 미리 조회한다.
 * 원래 Host를 그대로 전달해야 Django의 진입점 판별·쿠키 분리 로직이 동작한다.
 * 조회에 실패하면 내부 헤더를 제거하고 클라이언트에서 세션을 확인한다.
 */
export async function proxy(request: NextRequest) {
  const headers = requestHeadersWithoutSession(request.headers);
  const next = () => NextResponse.next({ request: { headers } });
  if (request.method !== "GET") return next();
  const host = request.headers.get("host");
  const legacyTarget = legacySurfaceRedirect(
    host,
    request.nextUrl.pathname + request.nextUrl.search,
    SURFACE_URLS,
    process.env.LEGACY_INFLUENCER_SITE_URL || "http://localhost:3100",
  );
  if (legacyTarget) {
    const response = NextResponse.redirect(legacyTarget, 307);
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("Referrer-Policy", "no-referrer");
    return response;
  }
  if (!["/", "/connect", "/signup/complete"].includes(request.nextUrl.pathname)) return next();
  const surface = host ? surfaceForHost(host, SURFACE_URLS) : "unknown";
  const endpoint = sessionEndpointForSurface(surface);
  if (!endpoint || !host || surface === "unknown") return next();

  const apiOrigin = (process.env.API_ORIGIN || "http://127.0.0.1:8100").replace(/\/$/, "");
  const started = performance.now();
  const timed = (response: NextResponse) => {
    response.headers.append(
      "Server-Timing",
      `auth;dur=${(performance.now() - started).toFixed(2)}`,
    );
    return response;
  };
  try {
    const upstream = await fetchUpstreamSession(
      new URL(`${apiOrigin}/api/${endpoint}`),
      host,
      request.headers.get("cookie") || "",
      2500,
      new URL(SURFACE_URLS[surface]).protocol === "https:" ? "https" : "http",
    );
    if (!upstream) return timed(next());
    headers.set(SESSION_HEADER, encodeSessionHeader(upstream.session));
    const response = NextResponse.next({ request: { headers } });
    for (const line of upstream.setCookies) {
      const parsed = parseSetCookie(line);
      if (parsed) response.cookies.set(parsed.name, parsed.value, parsed.options);
    }
    return timed(response);
  } catch {
    return timed(next());
  }
}
