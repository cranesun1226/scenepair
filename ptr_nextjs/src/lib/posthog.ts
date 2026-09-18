import type { CapturedNetworkRequest, CaptureResult, PostHogConfig } from "posthog-js";

/** 수집 프록시 경로. 광고 차단 목록의 일반명(analytics 등)을 피했다. */
export const POSTHOG_PROXY_PATH = "/phx-relay";

/** PostHog 비동기 초기화가 끝났음을 동의 UI에 알리는 브라우저 이벤트. */
export const POSTHOG_READY_EVENT = "porturun:posthog-loaded";

/** Django 서버 수집 게이트와 공유하는 동의 미러 쿠키. */
export const POSTHOG_CONSENT_COOKIE = "porturun_analytics_consent";

export const POSTHOG_REDACTED = "[REDACTED]";

const QUERY_RE = /\?[^#\s]*/;
// `#section` 같은 앵커는 살리고 `#access_token=...` 같은 토큰 프래그먼트만 지운다.
const FRAGMENT_TOKEN_RE = /#[^#\s]*=[^#\s]*/;

export type ConsentChoice = "granted" | "denied";

/** PostHog의 기본 opt-out 상태와 무관하게 명시적인 동의 선택만으로 배너 노출을 결정한다. */
export function shouldShowConsentBanner(reopen: boolean, choice: ConsentChoice | null): boolean {
  return reopen || choice === null;
}

export function stripPostHogQuery(value: string): string {
  return value.replace(QUERY_RE, `?${POSTHOG_REDACTED}`).replace(FRAGMENT_TOKEN_RE, `#${POSTHOG_REDACTED}`);
}

function sanitizeUrlProperty(value: unknown): unknown {
  return typeof value === "string" ? stripPostHogQuery(value) : value;
}

/**
 * 전송 직전에 URL 쿼리를 치환한다. OAuth code가 이벤트에 남지 않는다.
 * UTM은 캡처 시점에 별도 속성($utm_*)으로 파싱되므로 유지된다.
 */
export function sanitizePostHogEvent(event: CaptureResult | null): CaptureResult | null {
  if (!event) return event;
  if (!event.properties) event.properties = {};
  const properties = event.properties as Record<string, unknown>;
  properties.$current_url = sanitizeUrlProperty(properties.$current_url);
  properties.$referrer = sanitizeUrlProperty(properties.$referrer);
  const elements = properties.$elements;
  if (Array.isArray(elements)) {
    for (const element of elements) {
      if (element && typeof element === "object" && "href" in element) {
        const target = element as Record<string, unknown>;
        target.href = sanitizeUrlProperty(target.href);
      }
    }
  }
  return event;
}

/**
 * 리플레이 네트워크 기록과 스냅샷 페이지 URL을 정제한다.
 * 본문은 버리고 URL(쿼리 제거)과 상태·성능 정보만 남긴다.
 */
export function sanitizePostHogNetworkRequest(request: CapturedNetworkRequest): CapturedNetworkRequest {
  request.name = stripPostHogQuery(request.name);
  request.requestBody = undefined;
  request.responseBody = undefined;
  return request;
}

export interface PostHogClientEnv {
  key: string | undefined;
  uiHost: string | undefined;
  proxyPath?: string;
  hostname?: string;
  secure?: boolean;
}

/** 브라우저 초기화 옵션을 만든다. 키가 없으면 null을 돌려준다. */
export function posthogClientOptions(env: PostHogClientEnv): Partial<PostHogConfig> | null {
  if (!env.key) return null;
  return {
    api_host: env.proxyPath || POSTHOG_PROXY_PATH,
    ui_host: env.uiHost || "https://us.posthog.com",
    defaults: "2026-08-30",
    capture_pageview: "history_change",
    person_profiles: "identified_only",
    capture_exceptions: false,
    opt_out_capturing_by_default: true,
    secure_cookie: env.secure ?? false,
    cross_subdomain_cookie: true,
    tracing_headers: env.hostname ? [env.hostname] : [],
    before_send: sanitizePostHogEvent,
    session_recording: {
      maskAllInputs: true,
      maskCapturedNetworkRequestFn: sanitizePostHogNetworkRequest,
    },
  };
}

export function parseConsentChoice(cookieHeader: string): ConsentChoice | null {
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator <= 0) continue;
    const name = part.slice(0, separator).trim();
    const value = part.slice(separator + 1).trim();
    if (name === POSTHOG_CONSENT_COOKIE && (value === "granted" || value === "denied")) {
      return value;
    }
  }
  return null;
}

export function consentCookieHeader(choice: ConsentChoice, secure: boolean): string {
  const securePart = secure ? "; Secure" : "";
  return `${POSTHOG_CONSENT_COOKIE}=${choice}; Max-Age=31536000; Path=/; SameSite=Lax${securePart}`;
}

export function readConsentChoice(): ConsentChoice | null {
  if (typeof document === "undefined") return null;
  return parseConsentChoice(document.cookie);
}

export function writeConsentChoice(choice: ConsentChoice): void {
  if (typeof document === "undefined") return;
  const secure = typeof window !== "undefined" && window.location.protocol === "https:";
  document.cookie = consentCookieHeader(choice, secure);
}

export type IdentifyTransition = "identify" | "reset" | "none";

/**
 * 로그인 식별·로그아웃 리셋 전이를 정한다.
 * - 식별 ID가 있고 현재 distinct ID와 다르면 identify
 * - 식별 ID가 없는데 예전에 식별됐었으면 reset (새로고침 뒤 로그아웃 감지용)
 * - 그 외에는 none
 */
export function identifyTransition(
  analyticsId: string | null,
  wasIdentified: boolean,
  currentDistinctId: string | null,
): IdentifyTransition {
  if (analyticsId) {
    return currentDistinctId === analyticsId ? "none" : "identify";
  }
  return wasIdentified ? "reset" : "none";
}
