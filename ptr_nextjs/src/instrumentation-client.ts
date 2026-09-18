import * as Sentry from "@sentry/nextjs";
import posthog from "posthog-js";

import { POSTHOG_READY_EVENT, posthogClientOptions } from "./lib/posthog";
import { sentryBaseOptions } from "./lib/sentry";

Sentry.init({
  ...sentryBaseOptions({
    dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
    environment: process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT || process.env.NODE_ENV,
    release: process.env.NEXT_PUBLIC_SENTRY_RELEASE,
    tracesSampleRate: process.env.NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE,
  }),
});

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;

// 키가 없으면 PostHog를 초기화하지 않는다. 동의 전에는 수집이 꺼져 있다.
const posthogOptions = posthogClientOptions({
  key: process.env.NEXT_PUBLIC_POSTHOG_KEY,
  uiHost: process.env.NEXT_PUBLIC_POSTHOG_UI_HOST,
  hostname: typeof window === "undefined" ? undefined : window.location.hostname,
  secure: typeof window !== "undefined" && window.location.protocol === "https:",
});
if (posthogOptions && process.env.NEXT_PUBLIC_POSTHOG_KEY) {
  posthog.init(process.env.NEXT_PUBLIC_POSTHOG_KEY, {
    ...posthogOptions,
    loaded: () => window.dispatchEvent(new Event(POSTHOG_READY_EVENT)),
  });
}
