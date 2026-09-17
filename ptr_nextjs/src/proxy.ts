import { NextResponse, type NextRequest } from "next/server";

import { surfaceForHost, type Surface } from "./lib/surface-host";
import {
  SESSION_HEADER,
  encodeSessionHeader,
  parseSetCookie,
  sessionEndpointForSurface,
} from "./lib/session-transfer";

const SURFACE_URLS: Record<Surface, string> = {
  main: process.env.PUBLIC_SITE_URL || process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000",
  influencer: process.env.INFLUENCER_SITE_URL || "http://localhost:3100",
  advertiser: process.env.ADVERTISER_SITE_URL || "http://localhost:3200",
};

export const config = { matcher: ["/", "/connect"] };

/**
 * 역할 진입점의 첫 화면을 SSR로 완성하기 위해 세션을 미리 조회한다.
 * 원래 Host를 그대로 전달해야 Django의 진입점 판별·쿠키 분리 로직이 동작한다.
 * 조회에 실패하면 응답을 그대로 통과시켜 기존 클라이언트 로딩 경로를 쓴다.
 */
export async function proxy(request: NextRequest) {
  if (request.method !== "GET") return NextResponse.next();
  const host = request.headers.get("host");
  const endpoint = host ? sessionEndpointForSurface(surfaceForHost(host, SURFACE_URLS)) : null;
  if (!endpoint || !host) return NextResponse.next();

  const apiOrigin = (process.env.API_ORIGIN || "http://127.0.0.1:8100").replace(/\/$/, "");
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 2500);
  try {
    const upstream = await fetch(`${apiOrigin}/api/${endpoint}`, {
      headers: { host, cookie: request.headers.get("cookie") || "", accept: "application/json" },
      cache: "no-store",
      signal: controller.signal,
    });
    if (!upstream.ok) return NextResponse.next();
    const session = await upstream.json();
    const headers = new Headers(request.headers);
    headers.set(SESSION_HEADER, encodeSessionHeader(session));
    const response = NextResponse.next({ request: { headers } });
    const setCookies =
      typeof upstream.headers.getSetCookie === "function"
        ? upstream.headers.getSetCookie()
        : [upstream.headers.get("set-cookie") || ""].filter(Boolean);
    for (const line of setCookies) {
      const parsed = parseSetCookie(line);
      if (parsed) response.cookies.set(parsed.name, parsed.value, parsed.options);
    }
    return response;
  } catch {
    return NextResponse.next();
  } finally {
    clearTimeout(timeout);
  }
}
