import type { ErrorEvent } from "@sentry/nextjs";

/** OAuth code·토큰은 URL 쿼리에 담겨 오가므로 Sentry 전송 직전에 지운다. */
export const SENTRY_REDACTED = "[REDACTED]";

const SENSITIVE_HEADERS = new Set([
  "cookie",
  "set-cookie",
  "authorization",
  "proxy-authorization",
  "x-csrftoken",
]);

const SENSITIVE_PARAM_PATTERN =
  "code|state|token|access_token|refresh_token|id_token|client_secret|password";
const SENSITIVE_PARAM_RE = new RegExp(`([?&](?:${SENSITIVE_PARAM_PATTERN})=)[^&\\s"']*`, "gi");
const QUERY_RE = /\?[^#\s]*/;

export function stripQuery(value: string): string {
  return value.replace(QUERY_RE, `?${SENTRY_REDACTED}`);
}

export function redactSensitiveParams(value: string): string {
  return value.replace(SENSITIVE_PARAM_RE, `$1${SENTRY_REDACTED}`);
}

export function scrubSentryEvent(event: ErrorEvent): ErrorEvent {
  const request = event.request;
  if (request) {
    if (typeof request.url === "string") request.url = stripQuery(request.url);
    if (request.query_string) request.query_string = SENTRY_REDACTED;
    if (request.headers) {
      for (const name of Object.keys(request.headers)) {
        if (SENSITIVE_HEADERS.has(name.toLowerCase())) request.headers[name] = SENTRY_REDACTED;
      }
    }
    if (request.cookies) {
      for (const name of Object.keys(request.cookies)) {
        request.cookies[name] = SENTRY_REDACTED;
      }
    }
  }
  for (const entry of event.exception?.values ?? []) {
    if (typeof entry.value === "string") entry.value = redactSensitiveParams(entry.value);
  }
  for (const crumb of event.breadcrumbs ?? []) {
    if (typeof crumb.message === "string") crumb.message = redactSensitiveParams(crumb.message);
    if (crumb.data && typeof crumb.data.url === "string") {
      crumb.data.url = stripQuery(crumb.data.url);
    }
  }
  if (event.user?.ip_address) delete event.user.ip_address;
  return event;
}

export interface SentryRuntimeOptions {
  dsn: string | undefined;
  environment: string | undefined;
  release: string | undefined;
  tracesSampleRate: string | undefined;
}

/** 샘플율은 환경변수로 조절하고, 없으면 개발 100%·운영 10%를 쓴다. */
export function resolveTracesSampleRate(raw: string | undefined): number {
  if (raw !== undefined && raw !== "") {
    const parsed = Number.parseFloat(raw);
    if (Number.isFinite(parsed) && parsed >= 0 && parsed <= 1) return parsed;
  }
  return process.env.NODE_ENV === "development" ? 1.0 : 0.1;
}

export function sentryBaseOptions(options: SentryRuntimeOptions) {
  return {
    dsn: options.dsn || undefined,
    environment: options.environment,
    release: options.release || undefined,
    tracesSampleRate: resolveTracesSampleRate(options.tracesSampleRate),
    sendDefaultPii: false,
    beforeSend: (event: ErrorEvent): ErrorEvent => scrubSentryEvent(event),
  };
}
