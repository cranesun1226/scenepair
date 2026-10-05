"use client";

import { useEffect, useRef } from "react";
import { startWorkspaceRefresh } from "@/lib/workspace-refresh";

/** Refresh collaboration data across tabs without replacing editable profile state. */
export function useWorkspaceRefresh(
  enabled: boolean,
  refresh: (signal: AbortSignal) => Promise<void>,
) {
  const latest = useRef(refresh);
  useEffect(() => {
    latest.current = refresh;
  }, [refresh]);
  useEffect(() => {
    if (enabled) return startWorkspaceRefresh((signal) => latest.current(signal));
  }, [enabled]);
}
