import { ApiError, message, responseErrorCode } from "./creator-api.ts";

/** 시작 요청의 오류는 화면에 남기고, 성공한 Google 인증 주소만 반환한다. */
export async function startYouTubeConnection(data: FormData, csrf: string): Promise<string> {
  const response = await fetch("/api/auth/youtube/start/", {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers: { Accept: "application/json", "X-CSRFToken": csrf },
    body: data,
  }).catch(() => {
    throw new Error(message("REQUEST_FAILED"));
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const code = responseErrorCode(payload);
    throw new ApiError(
      code,
      code === "VALIDATION_ERROR" && typeof payload?.detail === "string"
        ? payload.detail
        : message(code),
    );
  }
  let url: URL;
  try {
    url = new URL(payload?.authorization_url);
  } catch {
    throw new Error(message("REQUEST_FAILED"));
  }
  if (
    url.origin !== "https://accounts.google.com" ||
    url.pathname !== "/o/oauth2/v2/auth" ||
    url.username ||
    url.password
  ) {
    throw new Error(message("REQUEST_FAILED"));
  }
  return url.href;
}
