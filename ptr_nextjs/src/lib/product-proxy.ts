import { NextResponse, type NextRequest } from "next/server";
import { productForSurface, productPagePath, type Product } from "./product-routing";
import { unifiedAuthEnabled } from "./auth-config";
import { betaEntryTarget, publicBetaEnabled } from "./public-beta";
import { legacyPublicRedirectStatus } from "./seo";

import { fetchUpstreamSession } from "./upstream-session";

import { legacySurfaceRedirect, surfaceForHost, type Surface } from "./surface-host";
import {
  SESSION_HEADER,
  encodeSessionHeader,
  parseSetCookie,
  requestHeadersWithoutSession,
  sessionEndpointForSurface,
} from "./session-transfer";

const SURFACE_URLS: Record<Surface, string> = {
  main: process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
  influencer:
    process.env.INFLUENCER_SITE_URL ||
    process.env.PUBLIC_SITE_URL ||
    process.env.NEXT_PUBLIC_SITE_URL ||
    "http://localhost:3000",
  advertiser: process.env.ADVERTISER_SITE_URL || "http://localhost:3200",
};

/**
 * 역할 진입점의 첫 화면을 SSR로 완성하기 위해 세션을 미리 조회한다.
 * 원래 Host를 그대로 전달해야 Django의 진입점 판별·쿠키 분리 로직이 동작한다.
 * 조회에 실패하면 내부 헤더를 제거하고 클라이언트에서 세션을 확인한다.
 */
export async function productProxy(request: NextRequest, product?: Product) {
  const headers = requestHeadersWithoutSession(request.headers);
  const host = request.headers.get("host");
  const surface = host ? surfaceForHost(host, SURFACE_URLS) : "unknown";
  const resolvedProduct = productForSurface(surface);
  if (product && resolvedProduct !== product)
    return new NextResponse("페이지를 찾을 수 없습니다.", { status: 404 });
  if (
    request.nextUrl.pathname === "/product-surfaces" ||
    request.nextUrl.pathname.startsWith("/product-surfaces/")
  )
    return new NextResponse("페이지를 찾을 수 없습니다.", { status: 404 });
  const path =
    !product &&
    resolvedProduct &&
    (publicBetaEnabled() || unifiedAuthEnabled() || request.nextUrl.pathname !== "/")
      ? productPagePath(resolvedProduct, request.nextUrl.pathname)
      : null;
  const next = () => {
    if (!path) return NextResponse.next({ request: { headers } });
    const target = request.nextUrl.clone();
    target.pathname = path;
    return NextResponse.rewrite(target, { request: { headers } });
  };
  if (request.method !== "GET") return next();
  const legacyTarget = legacySurfaceRedirect(
    host,
    request.nextUrl.pathname + request.nextUrl.search,
    SURFACE_URLS,
    process.env.LEGACY_INFLUENCER_SITE_URL || "http://localhost:3100",
  );
  if (legacyTarget) {
    const response = NextResponse.redirect(
      legacyTarget,
      legacyPublicRedirectStatus(request.nextUrl.pathname + request.nextUrl.search),
    );
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("Referrer-Policy", "no-referrer");
    return response;
  }
  const pathname = request.nextUrl.pathname;
  if (publicBetaEnabled()) {
    const target = betaEntryTarget(pathname);
    const appPath =
      pathname === "/" || pathname.startsWith("/console") || pathname === "/settings" || target;
    if (resolvedProduct === "advertiser" && appPath) {
      const publicTarget =
        pathname === "/"
          ? "/"
          : ["/console/discover", "/console/review"].includes(pathname)
            ? pathname
            : target || "/console/chat";
      const response = NextResponse.redirect(new URL(publicTarget, SURFACE_URLS.influencer));
      response.headers.set("Cache-Control", "private, no-store");
      response.headers.set("Referrer-Policy", "no-referrer");
      return response;
    }
    if (target) {
      const response = NextResponse.redirect(new URL(target, request.url));
      response.headers.set("Cache-Control", "private, no-store");
      response.headers.set("Referrer-Policy", "no-referrer");
      return response;
    }
    // Public preview does not depend on OAuth/session availability or transfer user data.
    const response = next();
    response.headers.set("Cache-Control", "private, no-store");
    return response;
  }
  if (
    !["/", "/connect", "/signup/complete", "/login", "/signup", "/settings"].includes(pathname) &&
    !pathname.startsWith("/console") &&
    !pathname.startsWith("/onboarding")
  )
    return next();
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
    const response = next();
    for (const line of upstream.setCookies) {
      const parsed = parseSetCookie(line);
      if (parsed) response.cookies.set(parsed.name, parsed.value, parsed.options);
    }
    return timed(response);
  } catch {
    return timed(next());
  }
}
