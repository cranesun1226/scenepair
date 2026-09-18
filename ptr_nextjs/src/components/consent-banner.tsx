"use client";

import posthog from "posthog-js";
import { useEffect, useState } from "react";

import {
  POSTHOG_READY_EVENT,
  readConsentChoice,
  shouldShowConsentBanner,
  writeConsentChoice,
} from "@/lib/posthog";

const REOPEN_KEY = "porturun_consent_reopen";

export function requestConsentReview(): void {
  try {
    localStorage.setItem(REOPEN_KEY, "1");
  } catch {
    // 저장소 차단 시 배너를 다시 띄울 수 없다.
  }
}

function consumeReopenRequest(): boolean {
  try {
    if (typeof localStorage === "undefined") return false;
    if (localStorage.getItem(REOPEN_KEY) !== "1") return false;
    localStorage.removeItem(REOPEN_KEY);
    return true;
  } catch {
    return false;
  }
}

/** 분석 수집 동의 배너. 미선택 상태에서만 노출된다. */
export function ConsentBanner() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    let active = true;
    const revealIfReady = () => {
      if (!active || !posthog.__loaded) return;
      const reopen = consumeReopenRequest();
      if (shouldShowConsentBanner(reopen, readConsentChoice())) {
        setVisible(true);
      }
    };

    // instrumentation-client가 먼저 완료되거나 늦게 완료되는 두 경우를 모두 처리한다.
    window.addEventListener(POSTHOG_READY_EVENT, revealIfReady);
    revealIfReady();
    return () => {
      active = false;
      window.removeEventListener(POSTHOG_READY_EVENT, revealIfReady);
    };
  }, []);

  function choose(choice: "granted" | "denied") {
    writeConsentChoice(choice);
    if (choice === "granted") {
      posthog.opt_in_capturing();
      posthog.capture("consent_updated", { choice });
    } else {
      posthog.opt_out_capturing();
    }
    setVisible(false);
  }

  if (!visible) return null;
  return (
    <div className="consent-banner" role="dialog" aria-label="분석 수집 동의">
      <p>
        서비스 개선을 위해 익명 이용 분석을 수집합니다.
        선택은 언제든 <a href="/privacy">개인정보 처리 안내</a>에서 바꿀 수 있습니다.
      </p>
      <div className="consent-actions">
        <button type="button" className="button quiet" onClick={() => choose("denied")}>
          거부
        </button>
        <button type="button" className="button primary" onClick={() => choose("granted")}>
          허용
        </button>
      </div>
    </div>
  );
}
