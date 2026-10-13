"use client";

import { useEffect, useRef } from "react";
import { capture } from "@/lib/analytics-client";
import { panelTiming } from "@/lib/panel-performance";

/** Record rendered results, not background feed completion. Never include search text or IDs. */
export function useHomeLoadPerformance(
  filter: { q: string; topic: string },
  offset: number,
  loading: boolean,
  ready: boolean,
  error: string,
) {
  const previous = useRef<{ filter: typeof filter; offset: number } | null>(null);
  const attempt = useRef({ started: 0, sent: false });
  useEffect(() => {
    if (previous.current?.filter === filter && previous.current.offset === offset) return;
    attempt.current = {
      started: previous.current ? performance.now() : panelTiming("home").started,
      sent: false,
    };
    previous.current = { filter, offset };
  }, [filter, offset]);
  useEffect(() => {
    if (loading) {
      if (attempt.current.sent) attempt.current = { started: performance.now(), sent: false };
      return;
    }
    if ((!ready && !error) || attempt.current.sent) return;
    const state = attempt.current;
    let painted = 0;
    const frame = requestAnimationFrame(() => {
      painted = requestAnimationFrame(() => {
        if (state !== attempt.current || state.sent) return;
        state.sent = true;
        const outcome = error ? "error" : "ready";
        const name = `porturun:home-videos-${outcome}`;
        performance.clearMeasures(name);
        const measurement = performance.measure(name, {
          start: state.started,
          end: performance.now(),
        });
        capture("home_videos_loaded", {
          outcome,
          filtered: !!filter.q || !!filter.topic,
          page: offset ? "more" : "first",
          duration_ms: Math.round(measurement.duration),
        });
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(painted);
    };
  }, [filter, offset, loading, ready, error]);
}
