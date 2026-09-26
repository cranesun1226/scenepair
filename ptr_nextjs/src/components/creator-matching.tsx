"use client";

import { useUnsavedChanges } from "./use-unsaved-changes";
import { useEffect, useState } from "react";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validatePplPrices } from "@/lib/safety";
import { PplPriceRows } from "./fee-exact";
import { ConfirmDialog, EmptyState, SectionHeader } from "./ui";

type Impact = { blocked: boolean; shared_offer_count: number; withdrawn_application_count: number; confirmation_token: string };

export function CreatorMatching({ channelId, csrf, channelStatus, onChanged, onDirtyChange }: { channelId?: string; csrf: string; channelStatus?: string; onChanged: () => Promise<void>; onDirtyChange?: (dirty: boolean) => void }) {
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [savedPrices, setSavedPrices] = useState<Record<string, string>>({});
  const [registered, setRegistered] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [impact, setImpact] = useState<Impact>();
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [analyticsConsented, setAnalyticsConsented] = useState(false);
  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [consentChecked, setConsentChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const dirty = JSON.stringify(prices) !== JSON.stringify(savedPrices);

  const protection = useUnsavedChanges(dirty || consentChecked, busy);

  async function reload(signal?: AbortSignal) {
    const conditions: { profile: Collaboration } | null = channelId
      ? await matchingApi(`matching/channels/${channelId}/profile/`, undefined, undefined, signal)
      : null;
    if (conditions && !signal?.aborted) {
      setRegistered(conditions.profile.registered);
      setHidden(!!conditions.profile.discovery_paused_at);
      setAnalyticsConsented(conditions.profile.analytics_consented);
      setAnalyticsEnabled(conditions.profile.analytics_enabled);
      setConsentChecked(false);
      const values = Object.fromEntries(Object.entries(conditions.profile.prices || {}).map(([code, amount]) => [code, String(amount)]));
      setPrices(values); setSavedPrices(values);
    }
    await onChanged();
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setRegistered(false); setHidden(false); setPrices({}); setSavedPrices({}); setAnalyticsConsented(false); setConsentChecked(false); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(""); setSuccess("");
    try {
      const payload: Record<string, number> = {};
      for (const [code, raw] of Object.entries(prices)) payload[code] = Number(raw);
      const message = validatePplPrices(payload);
      if (message) throw new Error(message);
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, { prices: payload, analytics_consent: analyticsEnabled && consentChecked });
      setSavedPrices({ ...prices }); setConsentChecked(false);
      await reload();
      setSuccess(hidden ? "협업 조건을 저장했습니다. 탐색에서는 계속 숨김 상태입니다." : "협업 조건을 저장했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function changeVisibility(visible: boolean) {
    if (dirty) { setError("변경한 조건을 먼저 저장하거나 되돌려 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/visibility/`, csrf, { visible });
      await reload();
      setSuccess(visible ? "광고주 탐색에 다시 공개했습니다." : "광고주 탐색에서 숨겼습니다. 진행 중인 협업은 유지됩니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function openClear() {
    if (!channelId) return;
    setBusy(true); setError("");
    try {
      setImpact(await matchingApi<Impact>(`matching/channels/${channelId}/profile/clear-impact/`));
      setConfirmingClear(true);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function clear() {
    setConfirmingClear(false);
    setBusy(true); setError(""); setSuccess("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/clear/`, csrf, { confirmation_token: impact?.confirmation_token });
      await reload();
      setSuccess("협업 조건을 삭제하고 미확정 정보 공유를 철회했습니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function revokeAnalytics() {
    if (!channelId) return;
    setBusy(true); setError("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/analytics-consent/revoke/`, csrf, {});
      await reload();
      setSuccess("시청자 통계 제공을 중단했습니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const connected = channelStatus === "CONNECTED";
  const profileForm = <form className="matching-form" onSubmit={save}>
    <PplPriceRows value={prices} onChange={setPrices} disabled={busy || !connected} />
    {analyticsEnabled && !analyticsConsented ? <label className="consent analytics-optin"><input type="checkbox" className="check" checked={consentChecked} onChange={event => setConsentChecked(event.target.checked)} /><span>협업 참여 중 인증된 광고주가 최근 성과와 90일 연령·성별·국가 집계를 탐색·제안에서 보는 데 동의합니다. 설정에서 철회할 수 있습니다.</span></label> : null}
    <div className={`form-actions${dirty || consentChecked ? " sticky-form-actions" : ""}`}>
      {dirty || consentChecked ? <button className="button quiet" type="button" disabled={busy} onClick={() => { setPrices({ ...savedPrices }); setConsentChecked(false); setError(""); }}>되돌리기</button> : null}
      <button className="button primary" type="submit" disabled={busy || !connected || (!dirty && registered && !consentChecked)}>{busy ? "저장 중…" : registered ? "변경사항 저장" : "조건 저장하기"}</button>
      {dirty ? <span role="status" className="matching-dirty-status">저장되지 않은 변경사항</span> : null}
    </div>
  </form>;

  return <section className="creator-matching ph-no-capture">{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">협업 설정을 불러오고 있습니다…</p> : channelId ? <>
    <SectionHeader title="협업 설정" description="제공할 유형을 선택하고 확정가를 입력하세요." />
    <div className="collaboration-visibility"><div><strong>{!connected ? "채널 재연결 필요" : !registered ? "조건 미등록" : hidden ? "광고주 탐색에서 숨김" : "광고주 탐색에 공개 중"}</strong><p className="small-muted">탐색에서 숨기면 새 제안 후보에서 제외됩니다. 가격과 진행 중인 협업은 유지됩니다.</p></div>{registered && connected ? <button className="button quiet" type="button" disabled={busy || dirty} onClick={() => void changeVisibility(hidden)}>{hidden ? "다시 공개" : "탐색에서 숨기기"}</button> : null}</div>
    <div className="collaboration-editor">
    {profileForm}
    {analyticsEnabled && analyticsConsented ? <div className="analytics-consent-status"><span>시청자 통계 제공 중</span><button className="button quiet" type="button" disabled={busy || dirty} onClick={() => void revokeAnalytics()}>동의 철회</button></div> : null}
    </div>
    {registered ? <details className="collaboration-danger"><summary>협업 조건 삭제·미확정 공유 철회</summary><p>가격을 삭제하고 새 제안 후보에서 제외합니다. 일부 지원과 정보 공유도 철회될 수 있습니다.</p><button className="button danger" type="button" disabled={busy || dirty} onClick={() => void openClear()}>영향 확인</button></details> : null}
  </> : <EmptyState title="아직 채널이 선택되지 않았습니다" description="위에서 채널을 선택해 주세요." />}
    {protection.dialog}
    <ConfirmDialog open={confirmingClear} danger busy={busy || !!impact?.blocked} title="협업 조건을 삭제하고 미확정 공유를 철회할까요?" description={impact?.blocked ? "협의 중인 직접 거래가 있어 지금은 삭제할 수 없습니다. 해당 제안을 먼저 확인해 주세요." : `유형별 확정가가 삭제됩니다. 미확정 공유 ${impact?.shared_offer_count ?? 0}건이 회수되고, 그중 지원·관심 표시 ${impact?.withdrawn_application_count ?? 0}건이 철회됩니다.`} confirmLabel="삭제·철회" onCancel={() => setConfirmingClear(false)} onConfirm={() => void clear()} />
  </section>;
}
