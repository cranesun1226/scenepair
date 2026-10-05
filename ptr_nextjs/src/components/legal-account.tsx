"use client";
import { useEffect, useState } from "react";
import { legalContent, type LegalState } from "@/lib/legal";
import { matchingApi } from "@/lib/matching-api";
import { setAnalyticsConsent } from "@/lib/analytics-client";
import { LoadingState, PlaceholderLines } from "./loading-state";
import { DisclosureSummary } from "./ui";
import { RequiredLegalForm } from "./legal-required";
export function LegalAccount({
  csrf,
  initial,
  onChanged,
  compact = false,
}: {
  csrf: string;
  initial?: LegalState;
  onChanged?: () => void;
  compact?: boolean;
}) {
  const [state, setState] = useState(initial);
  const [analytics, setAnalytics] = useState(initial?.analytics_consent ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    if (initial) {
      setState(initial);
      setAnalytics(initial.analytics_consent);
    } else
      void matchingApi<LegalState>(
        "account/legal-acceptances/",
        undefined,
        undefined,
        controller.signal,
      )
        .then((value) => {
          if (!controller.signal.aborted) {
            setState(value);
            setAnalytics(value.analytics_consent);
          }
        })
        .catch(() => {
          if (!controller.signal.aborted) setError("동의 상태를 불러오지 못했습니다.");
        });
    return () => controller.abort();
  }, [initial, csrf, retry]);
  async function save() {
    setBusy(true);
    setError("");
    if (!analytics) setAnalyticsConsent(false);
    const doc = legalContent.documents.analytics;
    try {
      const result = await matchingApi<LegalState>("account/legal-acceptances/", csrf, {
        documents: { analytics: { version: doc.version, hash: doc.hash, accepted: analytics } },
      });
      setState(result);
      setAnalytics(result.analytics_consent);
      setAnalyticsConsent(result.analytics_allowed);
      onChanged?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className={`legal-account${compact ? " legal-account--compact" : ""}`}>
      <details open={!compact}>
        <DisclosureSummary>
          <span className="legal-account-summary">
            <strong>약관·이용 분석</strong>
            <span className="small-muted">
              {state?.required.length
                ? "이용약관 확인이 필요합니다"
                : state
                  ? "현재 이용약관 확인 완료"
                  : "동의 상태 확인 중…"}
            </span>
          </span>
        </DisclosureSummary>
        {!state ? (
          !error ? (
            <LoadingState label="동의 상태를 불러오고 있습니다…">
              <div className="legal-account-content">
                <h4>선택적 이용 분석</h4>
                <PlaceholderLines count={4} />
                <button className="button quiet" disabled>
                  분석 선택 저장
                </button>
              </div>
            </LoadingState>
          ) : null
        ) : (
          <div className="legal-account-content">
            {state?.required.length ? (
              <section className="legal-account-required">
                <RequiredLegalForm
                  csrf={csrf}
                  state={state}
                  onChanged={(result) => {
                    setState(result);
                    onChanged?.();
                  }}
                />
              </section>
            ) : null}
            <section className="legal-account-analytics">
              <h4>선택적 이용 분석</h4>
              <p className="small-muted">동의하지 않아도 서비스를 이용할 수 있습니다.</p>
              <label>
                <input
                  type="checkbox"
                  className="check"
                  checked={analytics}
                  disabled={busy || !state}
                  onChange={(e) => setAnalytics(e.target.checked)}
                />{" "}
                선택적 이용 분석
              </label>
              <p className="small-muted">
                {legalContent.documents.analytics.sections[0].paragraphs.join(" ")}{" "}
                <a href="/privacy" target="_blank" rel="noreferrer">
                  개인정보처리방침
                </a>
              </p>
              {state?.analytics_consent && !state.analytics_allowed ? (
                <p className="small-muted">
                  선택은 저장되었으며, 현재 이용 분석 수집은 중지되어 있습니다.
                </p>
              ) : null}
              <button
                className="button quiet"
                disabled={busy || !state}
                onClick={() => void save()}
              >
                분석 선택 저장
              </button>
            </section>
          </div>
        )}
      </details>
      {error ? (
        <p role="alert">
          {error}{" "}
          {!state ? (
            <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
              다시 불러오기
            </button>
          ) : null}
        </p>
      ) : null}
    </section>
  );
}
