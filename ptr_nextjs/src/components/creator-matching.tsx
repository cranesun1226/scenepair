"use client";

import { useUnsavedChanges } from "./use-unsaved-changes";
import { useEffect, useState, type ReactNode } from "react";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validatePplPrices } from "@/lib/safety";
import { PplPriceRows } from "./fee-exact";
import { CollaborationSettingsLoading } from "./console-loading";
import { EmptyState, SectionHeader } from "./ui";

export function CreatorMatching({
  channelId,
  csrf,
  channelStatus,
  onChanged,
  onDirtyChange,
  reconnectAction,
}: {
  channelId?: string;
  csrf: string;
  channelStatus?: string;
  onChanged: () => Promise<void>;
  onDirtyChange?: (dirty: boolean) => void;
  reconnectAction?: ReactNode;
}) {
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [savedPrices, setSavedPrices] = useState<Record<string, string>>({});
  const [registered, setRegistered] = useState(false);
  const [analyticsConsented, setAnalyticsConsented] = useState(false);
  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [consentChecked, setConsentChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [retry, setRetry] = useState(0);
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
      setLoaded(true);
      setRegistered(conditions.profile.registered);
      setAnalyticsConsented(conditions.profile.analytics_consented);
      setAnalyticsEnabled(conditions.profile.analytics_enabled);
      setConsentChecked(false);
      const values = Object.fromEntries(
        Object.entries(conditions.profile.prices || {}).map(([code, amount]) => [
          code,
          String(amount),
        ]),
      );
      setPrices(values);
      setSavedPrices(values);
    }
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoaded(false);
    setRegistered(false);
    setPrices({});
    setSavedPrices({});
    setAnalyticsConsented(false);
    setConsentChecked(false);
    setError("");
    setSuccess("");
    void reload(controller.signal)
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [channelId, csrf, retry]);
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (busy || channelStatus !== "CONNECTED") return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const payload: Record<string, number> = {};
      for (const [code, raw] of Object.entries(prices)) payload[code] = Number(raw);
      const message = validatePplPrices(payload);
      if (message) throw new Error(message);
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, {
        prices: payload,
        analytics_consent: analyticsEnabled && consentChecked,
      });
      setSavedPrices({ ...prices });
      setConsentChecked(false);
      await reload();
      await onChanged();
      setSuccess("협업 조건을 저장했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function revokeAnalytics() {
    if (!channelId) return;
    setBusy(true);
    setError("");
    try {
      await matchingApi(
        `matching/channels/${channelId}/profile/analytics-consent/revoke/`,
        csrf,
        {},
      );
      await reload();
      await onChanged();
      setSuccess("시청자 통계 제공을 중단했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const connected = channelStatus === "CONNECTED";
  const profileForm = (
    <form className="matching-form" onSubmit={save}>
      <PplPriceRows
        reservePriceSpace
        value={prices}
        onChange={setPrices}
        disabled={busy || !connected}
      />
      {analyticsEnabled && !analyticsConsented ? (
        <label className="consent analytics-optin">
          <input
            type="checkbox"
            className="check"
            checked={consentChecked}
            disabled={busy || !connected}
            onChange={(event) => setConsentChecked(event.target.checked)}
          />
          <span>
            협업 참여 중 인증된 광고주에게 최근 성과와 90일 로그인 시청자의 연령·성별·국가 집계를
            제공하는 데 동의합니다. 공식 콘텐츠 유형별 공개 영상 평균 조회수와 시청자 비중으로
            포투런 CPV·타깃 CPV를 계산하며, 유료 채널 열람권을 가진 광고주의 탐색·제안에 제공할 수
            있습니다. 구독자 연령 분포나 보장된 광고 성과가 아닙니다. 설정에서 철회하면 최신 분석
            제공을 중단합니다. 인플루언서는 무료입니다.
          </span>
        </label>
      ) : null}
      <div className={`form-actions${dirty || consentChecked ? " sticky-form-actions" : ""}`}>
        {dirty || consentChecked ? (
          <button
            className="button quiet"
            type="button"
            disabled={busy}
            onClick={() => {
              setPrices({ ...savedPrices });
              setConsentChecked(false);
              setError("");
            }}
          >
            되돌리기
          </button>
        ) : null}
        <button
          className="button primary"
          type="submit"
          disabled={busy || !connected || (!dirty && registered && !consentChecked)}
        >
          {busy ? "저장 중…" : registered ? "변경사항 저장" : "조건 저장하기"}
        </button>
        {dirty ? (
          <span role="status" className="matching-dirty-status">
            저장되지 않은 변경사항
          </span>
        ) : null}
      </div>
    </form>
  );

  return (
    <section className="creator-matching ph-no-capture">
      {channelId && !connected ? (
        <div className="reconnect-notice" role="status">
          <p>
            {channelStatus === "PAUSED"
              ? "채널 연결이 해제되어 협업 조건을 변경할 수 없습니다."
              : "YouTube 연결 확인이 필요해 협업 조건을 변경할 수 없습니다."}{" "}
            조건을 수정하려면 채널을 다시 연결해 주세요.
          </p>
          {reconnectAction}
        </div>
      ) : null}
      {error ? (
        <div role="alert" className="notice">
          {error}
          {!loaded ? (
            <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
              다시 불러오기
            </button>
          ) : null}
        </div>
      ) : null}
      {success ? (
        <div role="status" className="success-notice">
          {success}
        </div>
      ) : null}
      {loading ? (
        <CollaborationSettingsLoading embedded />
      ) : channelId && !loaded ? null : channelId ? (
        <>
          <SectionHeader
            title="협업 설정"
            description="제공할 유형을 선택하고 확정가를 입력하세요."
          />
          <div className="collaboration-editor">
            {profileForm}
            {analyticsEnabled && analyticsConsented ? (
              <div className="analytics-consent-status">
                <span>시청자 통계 제공 중</span>
                <button
                  className="button quiet"
                  type="button"
                  disabled={busy || dirty}
                  onClick={() => void revokeAnalytics()}
                >
                  동의 철회
                </button>
              </div>
            ) : null}
          </div>
        </>
      ) : (
        <EmptyState
          title="아직 채널이 선택되지 않았습니다"
          description="위에서 채널을 선택해 주세요."
        />
      )}
      {protection.dialog}
    </section>
  );
}
