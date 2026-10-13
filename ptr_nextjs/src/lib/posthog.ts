import type { CapturedNetworkRequest, CaptureResult, PostHogConfig } from "posthog-js";

/** 수집 프록시 경로. 광고 차단 목록의 일반명(analytics 등)을 피했다. */
export const POSTHOG_PROXY_PATH = "/phx-relay";

export const POSTHOG_REDACTED = "[REDACTED]";

const QUERY_RE = /\?[^#\s]*/;
// `#section` 같은 앵커는 살리고 `#access_token=...` 같은 토큰 프래그먼트만 지운다.
const FRAGMENT_TOKEN_RE = /#[^#\s]*=[^#\s]*/;

export function stripPostHogQuery(value: string): string {
  return value
    .replace(QUERY_RE, `?${POSTHOG_REDACTED}`)
    .replace(FRAGMENT_TOKEN_RE, `#${POSTHOG_REDACTED}`);
}

function sanitizeUrlProperty(value: unknown): unknown {
  return typeof value === "string" ? stripPostHogQuery(value) : value;
}

/**
 * 전송 직전에 URL 쿼리를 치환한다. OAuth code가 이벤트에 남지 않는다.
 * 입력·문서 제목·자동 요소·UTM과 임의 속성은 허용 목록 밖에서 버린다.
 */
export function sanitizePostHogEvent(event: CaptureResult | null): CaptureResult | null {
  if (!event) return event;
  if (!event.properties) event.properties = {};
  const properties = event.properties as Record<string, unknown>;
  if (
    ["web_vital", "console_panel_ready", "console_panel_painted", "home_videos_loaded"].includes(
      event.event,
    )
  ) {
    const safe: Record<string, unknown> = {
      distinct_id: "porturun.performance",
      $process_person_profile: false,
    };
    const classifications: Record<string, readonly string[]> = {
      metric: ["LCP", "INP", "CLS"],
      surface: ["advertiser", "influencer"],
      panel: [
        "home",
        "workspace",
        "company",
        "creators",
        "market",
        "discovery",
        "channel",
        "overview",
        "audience",
        "videos",
        "profile",
        "manage",
        "settings",
        "credits",
      ],
      phase: ["initial", "navigation"],
      device: ["mobile", "desktop"],
      outcome: ["ready", "error"],
      page: ["first", "more"],
    };
    for (const [key, allowed] of Object.entries(classifications))
      if (typeof properties[key] === "string" && allowed.includes(properties[key] as string))
        safe[key] = properties[key];
    for (const key of ["value", "duration_ms"])
      if (typeof properties[key] === "number" && Number.isFinite(properties[key]))
        safe[key] = properties[key];
    if (event.event === "home_videos_loaded" && typeof properties.filtered === "boolean")
      safe.filtered = properties.filtered;
    event.properties = safe;
    return event;
  }
  const safe: Record<string, unknown> = {};
  for (const key of ["$current_url", "$referrer"])
    if (typeof properties[key] === "string") safe[key] = sanitizeUrlProperty(properties[key]);
  for (const key of ["distinct_id", "$anon_distinct_id"]) {
    const value = properties[key];
    if (
      typeof value === "string" &&
      /^(u-[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i.test(value)
    )
      safe[key] = value;
  }
  for (const key of [
    "$browser",
    "$browser_version",
    "$os",
    "$os_version",
    "$device_type",
    "$lib",
    "$lib_version",
    "section",
    "entry",
    "source",
    "scope",
    "target_type",
    "action",
  ]) {
    const value = properties[key];
    if (typeof value === "string" && /^[a-z0-9_. -]{1,64}$/i.test(value)) safe[key] = value;
  }
  for (const key of [
    "period",
    "$screen_height",
    "$screen_width",
    "$viewport_height",
    "$viewport_width",
  ])
    if (typeof properties[key] === "number" && Number.isFinite(properties[key]))
      safe[key] = properties[key];
  event.properties = safe;
  return event;
}

/**
 * 리플레이 네트워크 기록과 스냅샷 페이지 URL을 정제한다.
 * 본문은 버리고 URL(쿼리 제거)과 상태·성능 정보만 남긴다.
 */
export function sanitizePostHogNetworkRequest(
  request: CapturedNetworkRequest,
): CapturedNetworkRequest {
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
    disable_session_recording: true,
    autocapture: false,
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

export type IdentifyTransition = "identify" | "reset" | "none";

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
