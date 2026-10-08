import type { NextRequest } from "next/server";
import { productProxy } from "@/lib/product-proxy";
export const config = {
  matcher: ["/((?!_next/static|_next/image|api/|static/|phx-relay|sentry-tunnel).*)"],
};
export function proxy(request: NextRequest) {
  return productProxy(request, "advertiser");
}
