import type { PostHogConfig } from "posthog-js";
import { posthogClientOptions } from "./posthog";
import { createAnalyticsQueue } from "./analytics-queue";

type PostHog = Parameters<NonNullable<PostHogConfig["loaded"]>>[0];

let started = false;
let allowed = false;
let client: PostHog | undefined;
const queue = createAnalyticsQueue<PostHog>();

export function setAnalyticsConsent(value: boolean) {
  allowed = value;
  if (!value) {
    queue.clear();
    client?.opt_out_capturing();
    client?.reset();
  } else {
    client?.opt_in_capturing();
    if (client) queue.ready(client);
    startAnalytics();
  }
}

export function withAnalytics(run: (loaded: PostHog) => void) {
  if (!allowed || !process.env.NEXT_PUBLIC_POSTHOG_KEY) return;
  queue.run((loaded) => {
    if (allowed) run(loaded);
  });
  startAnalytics();
}

export function capture(name: string, properties: Record<string, unknown>) {
  if (!allowed || !process.env.NEXT_PUBLIC_POSTHOG_KEY) return;
  queue.run((loaded) => {
    if (allowed) loaded.capture(name, properties);
  }, false);
  startAnalytics();
}

export function startAnalytics() {
  if (!allowed || started || !process.env.NEXT_PUBLIC_POSTHOG_KEY || typeof window === "undefined")
    return;
  started = true;
  const load = () => {
    if (!allowed) {
      started = false;
      return;
    }
    void import("posthog-js")
      .then(({ default: posthog }) => {
        if (!allowed) {
          started = false;
          return;
        }
        const options = posthogClientOptions({
          key: process.env.NEXT_PUBLIC_POSTHOG_KEY,
          uiHost: process.env.NEXT_PUBLIC_POSTHOG_UI_HOST,
          hostname: window.location.hostname,
          secure: window.location.protocol === "https:",
        });
        posthog.init(process.env.NEXT_PUBLIC_POSTHOG_KEY!, {
          ...options,
          loaded: (loaded) => {
            client = loaded;
            if (allowed) {
              loaded.opt_in_capturing();
              queue.ready(loaded);
            } else {
              loaded.opt_out_capturing();
              queue.clear();
            }
          },
        });
      })
      .catch(() => {
        if (!allowed) queue.clear();
        started = false;
      });
  };
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      if ("requestIdleCallback" in window) window.requestIdleCallback(load, { timeout: 2000 });
      else setTimeout(load, 0);
    }),
  );
}
