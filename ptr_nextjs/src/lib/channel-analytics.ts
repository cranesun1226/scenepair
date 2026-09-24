import posthog from "posthog-js";

export function channelEvent(name: "channel_section_viewed" | "channel_period_changed" | "channel_video_opened" | "channel_preview_opened", properties: Record<string, string | number>) {
  if (posthog.__loaded) posthog.capture(name, properties);
}
