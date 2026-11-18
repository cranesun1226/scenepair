import { NextResponse, type NextRequest } from "next/server";
import { publicBetaEnabled, betaEntryTarget } from "./lib/public-beta";
import { scenePairPath, splitScenePairPath } from "./lib/scenepair-routes";
import { productProxy } from "./lib/product-proxy";
import { hostMatchesUrl } from "./lib/surface-host";

export const config = {
  matcher: ["/((?!_next/static|_next/image|api/|static/|phx-relay|sentry-tunnel).*)"],
};

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (/^\/scenepair-surface(?:\/|$)/.test(pathname))
    return new NextResponse("페이지를 찾을 수 없습니다.", { status: 404 });

  const scenePairUrl = process.env.SCENEPAIR_SITE_URL;
  if (!scenePairUrl || !hostMatchesUrl(request.headers.get("host"), scenePairUrl))
    return productProxy(request);
  if (!publicBetaEnabled()) return new NextResponse("페이지를 찾을 수 없습니다.", { status: 404 });
  const base = new URL(scenePairUrl);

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
