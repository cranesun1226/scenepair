"use client";

import { useEffect } from "react";
import { onCLS, onINP, onLCP } from "web-vitals";
import { capture } from "@/lib/analytics-client";

let observing = false;
export function PerformanceMetrics() {
  useEffect(() => {
    if (observing) return;
    observing = true;
    const record = (metric: { name: string; value: number }) =>
      capture("web_vital", {
        metric: metric.name,
        value: Math.round(metric.value * 1000) / 1000,
        device: window.matchMedia("(max-width: 767px)").matches ? "mobile" : "desktop",
      });
    onCLS(record);
    onINP(record);
    onLCP(record);
  }, []);
  return null;
}
