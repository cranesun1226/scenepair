import * as Sentry from "@sentry/nextjs";
import { startAnalytics } from "./lib/analytics-client";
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

startAnalytics();
