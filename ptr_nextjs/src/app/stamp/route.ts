import { NextResponse, type NextRequest } from "next/server";
import { hostMatchesUrl } from "@/lib/surface-host";

import { STAMP_COOKIE, STAMP_MAX_AGE, applyStampAction, isStampTarget } from "@/lib/stamp";
import { SURFACE_URLS } from "@/lib/surface";

/** 메인 전용 역할 스탬프. 쿠키를 갱신하고 콘솔로 복귀한다. */
export async function GET(request: NextRequest) {
  if (!hostMatchesUrl(request.headers.get("host"), SURFACE_URLS.main)) {
    return NextResponse.json({ error: "NOT_FOUND" }, { status: 404 });
  }
  const params = request.nextUrl.searchParams;
  const roles = applyStampAction(
    request.cookies.get(STAMP_COOKIE)?.value,
    params.get("role") || "",
    params.get("action") || "",
  );
  const next = params.get("next") || "";
  const destination =
    roles !== null && isStampTarget(next, SURFACE_URLS) ? next : `${SURFACE_URLS.main}/`;
  const response = NextResponse.redirect(destination, 302);
  response.headers.set("Cache-Control", "private, no-store");
  if (roles === null) return response;
  if (roles.length === 0) response.cookies.set(STAMP_COOKIE, "", { path: "/", maxAge: 0 });
  else {
    response.cookies.set(STAMP_COOKIE, roles.join("+"), {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: STAMP_MAX_AGE,
    });
  }
  return response;
}
