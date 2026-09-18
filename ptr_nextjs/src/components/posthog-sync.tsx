"use client";

import posthog from "posthog-js";
import { useEffect } from "react";

import { identifyTransition, readConsentChoice } from "@/lib/posthog";

const IDENTIFIED_MARK = "porturun_posthog_identified";

function wasIdentified(): boolean {
  try {
    return typeof sessionStorage !== "undefined" && sessionStorage.getItem(IDENTIFIED_MARK) === "1";
  } catch {
    return false;
  }
}

function markIdentified(identified: boolean): void {
  try {
    if (typeof sessionStorage === "undefined") return;
    if (identified) sessionStorage.setItem(IDENTIFIED_MARK, "1");
    else sessionStorage.removeItem(IDENTIFIED_MARK);
  } catch {
    // 프라이빗 모드 등 저장소 차단 시 표식 없이 동작한다.
  }
}

export function PostHogSync({ analyticsId, surface, role }: {
  analyticsId: string | null;
  surface: "main" | "influencer" | "advertiser";
  role: "creator" | "business" | null;
}) {
  useEffect(() => {
    if (!posthog.__loaded) return;
    const id = typeof analyticsId === "string" && analyticsId ? analyticsId : null;
    const transition = identifyTransition(id, wasIdentified(), posthog.get_distinct_id());
    if (transition === "identify" && id) {
      posthog.identify(id, role ? { role } : {}, { initial_surface: surface });
      markIdentified(true);
    } else if (transition === "reset") {
      // reset()은 동의 상태도 지우므로 저장된 선택을 다시 적용한다.
      posthog.reset();
      if (readConsentChoice() === "granted") posthog.opt_in_capturing();
      markIdentified(false);
    }
    posthog.register({
      surface,
      ...(role ? { role } : {}),
      ...(process.env.NEXT_PUBLIC_SENTRY_RELEASE
        ? { app_version: process.env.NEXT_PUBLIC_SENTRY_RELEASE }
        : {}),
    });
  }, [analyticsId, surface, role]);
  return null;
}
