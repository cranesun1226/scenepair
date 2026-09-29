import type { PostHogConfig } from "posthog-js";
import { posthogClientOptions } from "./posthog";
import { createAnalyticsQueue } from "./analytics-queue";

type PostHog = Parameters<NonNullable<PostHogConfig["loaded"]>>[0];

let started = false;
const queue = createAnalyticsQueue<PostHog>();

export function withAnalytics(run: (loaded: PostHog) => void) {
  if (!process.env.NEXT_PUBLIC_POSTHOG_KEY) return;
  queue.run(run);
  startAnalytics();
}

export function capture(name: string, properties: Record<string, unknown>) {
  if (!process.env.NEXT_PUBLIC_POSTHOG_KEY) return;
  queue.run(loaded => loaded.capture(name, properties), false);
  startAnalytics();
}

export function startAnalytics() {
  if (started || !process.env.NEXT_PUBLIC_POSTHOG_KEY || typeof window === "undefined") return;
  started = true;
  const load = () => {
    void import("posthog-js").then(({ default: posthog }) => {
      const options = posthogClientOptions({ key: process.env.NEXT_PUBLIC_POSTHOG_KEY, uiHost: process.env.NEXT_PUBLIC_POSTHOG_UI_HOST, hostname: window.location.hostname, secure: window.location.protocol === "https:" });
      posthog.init(process.env.NEXT_PUBLIC_POSTHOG_KEY!, {
        ...options,
        loaded: loaded => {
          loaded.opt_in_capturing();
          queue.ready(loaded);
        },
      });
    }).catch(() => { started = false; });
  };
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if ("requestIdleCallback" in window) window.requestIdleCallback(load, { timeout: 2000 });
    else setTimeout(load, 0);
  }));
}
