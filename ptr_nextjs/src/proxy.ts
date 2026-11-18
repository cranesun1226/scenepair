import { NextResponse, type NextRequest } from "next/server";
import { publicBetaEnabled, betaEntryTarget } from "./lib/public-beta";
import { scenePairPath, scenePairRoutes, splitScenePairPath } from "./lib/scenepair-routes";
import { productProxy } from "./lib/product-proxy";
import { hostMatchesUrl } from "./lib/surface-host";

export const config = {
  matcher: ["/((?!_next/static|_next/image|api/|static/|phx-relay|sentry-tunnel).*)"],
};

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (/^\/scenepair-surface(?:\/|$)/.test(pathname))
    return new NextResponse("페이지를 찾을 수 없습니다.", { status: 404 });

  if (!scenePairRoutes || !publicBetaEnabled()) return productProxy(request);
  const base = new URL(process.env.PUBLIC_SITE_URL || "http://localhost:4330");
  if (!hostMatchesUrl(request.headers.get("host"), base.href)) return productProxy(request);

  const role = splitScenePairPath(pathname);
  if (!role.product && pathname !== "/") return productProxy(request);
  if (request.method !== "GET" && request.method !== "HEAD")
    return new NextResponse(null, { status: 405, headers: { Allow: "GET, HEAD" } });

  const betaTarget = role.product && betaEntryTarget(role.pathname);
  if (role.product && betaTarget) {
    const destination = new URL(scenePairPath(role.product, betaTarget), base);
    const response = NextResponse.redirect(destination);
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("Referrer-Policy", "no-referrer");
    return response;
  }

  const destination = request.nextUrl.clone();
  const surface = role.product ?? "main";
  const view = role.pathname.replace(/\/$/, "");
  destination.pathname = `/scenepair-surface/${surface}${view}`;
  const response = NextResponse.rewrite(destination);
  response.headers.set("Cache-Control", "private, no-store");
  response.headers.set("X-Robots-Tag", "noindex, nofollow");
  return response;
}
