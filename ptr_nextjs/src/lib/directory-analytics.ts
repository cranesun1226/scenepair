import { capture } from "./analytics-client";

export function directoryExternalOpened(targetType: "creator" | "business") {
  capture("directory_external_opened", { target_type: targetType });
}

export function directoryActionStarted(action: "propose" | "apply" | "pitch" | "chat") {
  capture("directory_action_started", { action });
}
