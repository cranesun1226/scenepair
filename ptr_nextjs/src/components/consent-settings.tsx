"use client";

import { useEffect, useState } from "react";

import { readConsentChoice, type ConsentChoice } from "@/lib/posthog";
import { requestConsentReview } from "./consent-banner";

/** 개인정보 페이지의 수집 설정 표시와 재선택 버튼. */
export function ConsentSettings() {
  const [choice, setChoice] = useState<ConsentChoice | "undecided">("undecided");

  useEffect(() => {
    setChoice(readConsentChoice() ?? "undecided");
  }, []);

  const label = choice === "granted" ? "허용" : choice === "denied" ? "거부" : "미선택";
  return (
    <p>
      현재 분석 수집 설정: <strong>{label}</strong>{" "}
      <button
        type="button"
        className="button quiet"
        onClick={() => {
          requestConsentReview();
          window.location.reload();
        }}
      >
        다시 선택하기
      </button>
    </p>
  );
}
