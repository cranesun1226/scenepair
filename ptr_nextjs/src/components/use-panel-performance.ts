"use client";

import { useEffect, useRef } from "react";
import { capture } from "@/lib/analytics-client";
import { panelTiming } from "@/lib/panel-performance";

export function usePanelPerformance(
  surface: "advertiser" | "influencer",
  panel: string,
  ready: boolean,
  stage: "painted" | "ready" = "ready",
) {
  const timing = panelTiming(["creators", "market"].includes(panel) ? "discovery" : panel);
  const current = useRef({ panel, ...timing, sent: false });
  if (current.current.panel !== panel || current.current.started !== timing.started)
    current.current = { panel, ...timing, sent: false };
  useEffect(() => {
    if (!ready || current.current.sent) return;
    const state = current.current;
    const frame = requestAnimationFrame(() => {
      if (state !== current.current || state.sent) return;
      state.sent = true;
      capture(`console_panel_${stage}`, {
        surface,
        panel,
        phase: state.phase,
        duration_ms: Math.round(performance.now() - state.started),
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [surface, panel, ready, stage]);
}
