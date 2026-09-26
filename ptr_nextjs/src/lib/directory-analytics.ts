import posthog from "posthog-js";

export function directoryExternalOpened(targetType: "creator" | "business") {
  if (posthog.__loaded) posthog.capture("directory_external_opened", { target_type: targetType });
}

export function directoryActionStarted(action: "propose" | "apply" | "pitch" | "chat") {
  if (posthog.__loaded) posthog.capture("directory_action_started", { action });
}
