import { capture } from "./analytics-client";

export type ChannelEventProperties = {
  channel_section_viewed: {
    section: "performance" | "audience" | "collaboration" | "manage" | "videos";
    entry: "sidebar" | "internal";
  };
  channel_period_changed: { period: 28 | 90 | 365 };
  channel_video_opened: { source: "top" | "recent" };
  channel_preview_opened: { scope: "directory" };
};

export function channelEvent<Name extends keyof ChannelEventProperties>(
  name: Name,
  properties: ChannelEventProperties[Name],
) {
  capture(name, properties);
}
