import type { ErrorEvent, Event as SentryEvent } from "@sentry/nextjs";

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
  "code|state|token|access_token|refresh_token|id_token|client_secret|password|paymentKey|payment_key|orderId|client_key|secret_key";
const SENSITIVE_PARAM_RE = new RegExp(`([?&#](?:${SENSITIVE_PARAM_PATTERN})=)[^&#\\s"']*`, "gi");
const QUERY_RE = /\?[^#\s]*/;
const PAYMENT_PATH_RE =
  /(api\.tosspayments\.com\/v1\/payments\/)(?!orders\/|confirm(?:[/?\s]|$))[^/?#\s]+/g;
// `#section` 같은 앵커는 살리고 `#access_token=...` 같은 토큰 프래그먼트만 지운다.
const FRAGMENT_TOKEN_RE = /#[^#\s]*=[^#\s]*/;
const OBJECT_PATH_RE = /(?<=\/)(?:[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|\d+)(?=\/|[?\s]|$)/g;
const performanceRoute = (value: string) =>
  stripQuery(value).replace(OBJECT_PATH_RE, ":id").split("?")[0];

export function stripQuery(value: string): string {
  return value
    .replace(PAYMENT_PATH_RE, `$1${SENTRY_REDACTED}`)
    .replace(QUERY_RE, `?${SENTRY_REDACTED}`)
    .replace(FRAGMENT_TOKEN_RE, `#${SENTRY_REDACTED}`);
}

export function redactSensitiveParams(value: string): string {
  return value
    .replace(PAYMENT_PATH_RE, `$1${SENTRY_REDACTED}`)
    .replace(SENSITIVE_PARAM_RE, `$1${SENTRY_REDACTED}`);
}

/** @sentry/core의 TransactionEvent와 같은 구조. */
export interface TransactionLike extends SentryEvent {
  type: "transaction";
}

export function scrubSentryEvent<T extends SentryEvent>(event: T): T {
  const request = event.request;
  if (request) {
    if (typeof request.url === "string") request.url = stripQuery(request.url);
    if (request.query_string) request.query_string = SENTRY_REDACTED;
    if (request.data) request.data = SENTRY_REDACTED;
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
    for (const key of ["url", "http.url", "url.full", "http.target"]) {
      if (crumb.data && typeof crumb.data[key] === "string")
        crumb.data[key] = stripQuery(crumb.data[key]);
    }
  }
  if (event.user?.ip_address) delete event.user.ip_address;
  if (typeof event.transaction === "string") event.transaction = stripQuery(event.transaction);
  for (const span of event.spans ?? []) {
    if (span.op?.startsWith("db")) {
      span.description = "DB query";
      span.data = {};
    } else if (typeof span.description === "string")
      span.description =
        event.type === "transaction" ? span.op || "operation" : stripQuery(span.description);
    for (const key of ["url", "http.url", "url.full", "http.target"]) {
      const spanUrl = (span.data as Record<string, unknown> | undefined)?.[key];
      if (typeof spanUrl === "string" && span.data)
        (span.data as Record<string, unknown>)[key] = stripQuery(spanUrl);
    }
  }
  if (event.type === "transaction") {
    delete event.user;
    delete event.breadcrumbs;
    delete event.extra;
    delete event.tags;
    if (event.transaction) event.transaction = performanceRoute(event.transaction);
    if (event.request)
      event.request = {
        url: performanceRoute(event.request.url || ""),
        method: event.request.method,
      };
    event.spans = event.spans?.map((span) => {
      return {
        span_id: span.span_id,
        parent_span_id: span.parent_span_id,
        trace_id: span.trace_id,
        op: span.op,
        description: span.description,
        start_timestamp: span.start_timestamp,
        timestamp: span.timestamp,
        status: span.status,
        data: {},
      };
    });
    const trace = event.contexts?.trace;
    event.contexts = trace
      ? {
          trace: {
            trace_id: trace.trace_id,
            span_id: trace.span_id,
            parent_span_id: trace.parent_span_id,
            op: trace.op,
            status: trace.status,
          },
        }
      : undefined;
  }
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
    // @sentry/nextjs가 트랜잭션 타입을 직접 내보내지 않아 구조로 받는다.
    beforeSendTransaction: (event: TransactionLike): TransactionLike => scrubSentryEvent(event),
  };
}
