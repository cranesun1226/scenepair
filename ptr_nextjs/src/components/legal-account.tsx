"use client";
import { useEffect, useState } from "react";
import { legalContent, signupAcceptances, type LegalState } from "@/lib/legal";
import { matchingApi } from "@/lib/matching-api";
import { setAnalyticsConsent } from "@/lib/analytics-client";
export function LegalAccount({ csrf, initial, onChanged }: { csrf: string; initial?: LegalState; onChanged?: () => void }) {
  const [state, setState] = useState(initial);
  const [analytics, setAnalytics] = useState(initial?.analytics_consent ?? false);
  const [confirmed, setConfirmed] = useState(false);
  const [ageConfirmed, setAgeConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (!initial) void matchingApi<LegalState>("account/legal-acceptances/").then(value => { setState(value); setAnalytics(value.analytics_consent); }).catch(() => setError("동의 상태를 불러오지 못했습니다.")); }, [initial]);
  async function save(required: boolean) {
    setBusy(true); setError("");
    if (!analytics) setAnalyticsConsent(false);
    const doc = legalContent.documents.analytics;
    try {
      const result = await matchingApi<LegalState>("account/legal-acceptances/", csrf, { documents: required ? signupAcceptances() : { analytics: { version: doc.version, hash: doc.hash, accepted: analytics } } });
      setState(result); setAnalytics(result.analytics_consent); setAnalyticsConsent(result.analytics_allowed); onChanged?.();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <section className="legal-account"><h3>약관·이용 분석</h3>{state?.required.length ? <><p>신규 구매와 협업 확정 전에 <a href="/terms" target="_blank" rel="noreferrer">이용약관</a>을 확인해 주세요.</p><label><input type="checkbox" className="check" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> 이용약관을 수락합니다.</label><label><input type="checkbox" className="check" checked={ageConfirmed} onChange={e => setAgeConfirmed(e.target.checked)} /> 만 14세 이상입니다.</label><button className="button quiet" disabled={busy || !confirmed || !ageConfirmed} onClick={() => void save(true)}>수락 기록</button></> : <p className="small-muted">{state ? "현재 이용약관 확인 완료" : "동의 상태 확인 중…"}</p>}<label><input type="checkbox" className="check" checked={analytics} onChange={e => setAnalytics(e.target.checked)} /> 선택적 이용 분석</label><p className="small-muted">{legalContent.documents.analytics.sections[0].paragraphs.join(" ")} <a href="/privacy" target="_blank" rel="noreferrer">개인정보처리방침</a></p>{state?.analytics_consent && !state.analytics_allowed ? <p className="small-muted">선택은 저장되었으며, 현재 이용 분석 수집은 중지되어 있습니다.</p> : null}<button className="button quiet" disabled={busy || !state} onClick={() => void save(false)}>분석 선택 저장</button>{error ? <p role="alert">{error}</p> : null}</section>;
}
