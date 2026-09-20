import * as Sentry from "@sentry/nextjs";
import posthog from "posthog-js";

import { posthogClientOptions } from "./lib/posthog";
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

// 키가 있으면 PostHog 수집을 항상 활성화한다.
const posthogOptions = posthogClientOptions({
  key: process.env.NEXT_PUBLIC_POSTHOG_KEY,
  uiHost: process.env.NEXT_PUBLIC_POSTHOG_UI_HOST,
  hostname: typeof window === "undefined" ? undefined : window.location.hostname,
  secure: typeof window !== "undefined" && window.location.protocol === "https:",
});
if (posthogOptions && process.env.NEXT_PUBLIC_POSTHOG_KEY) {
  posthog.init(process.env.NEXT_PUBLIC_POSTHOG_KEY, {
    ...posthogOptions,
    loaded: (client) => client.opt_in_capturing(),
  });
}
