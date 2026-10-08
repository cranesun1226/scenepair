"use client";

import { useUnsavedChanges } from "./use-unsaved-changes";
import { useEffect, useState } from "react";
import { channelTitle, type Channel } from "@/lib/creator-api";
import { PPL_TYPES, feeWonLabel } from "@/lib/matching-options";
import { onboardingProfileReady } from "@/lib/creator-onboarding";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validatePplPrices } from "@/lib/safety";
import { LoadingState } from "./loading-state";
import { PplPriceRows } from "./fee-exact";
import { EnrollmentLayout } from "./enrollment-layout";
import { GateAccountActions } from "./gate-account";
import { IdentityAvatar } from "./identity-avatar";
import { Select } from "./ui";

/** 채널 연결 다음의 독립된 마지막 가입 단계. 저장 후 탐색으로 이어진다. */
export function CreatorOnboarding({
  channels,
  channelId,
  channelsLoading = false,
  channelError,
  onRetryChannels,
  csrf,
  busy,
  onChannelChange,
  onSaved,
  onLogout,
}: {
  channels: Channel[];
  channelId: string;
  channelsLoading?: boolean;
  channelError?: string;
  onRetryChannels?: () => void;
  csrf: string;
  busy: boolean;
  onChannelChange: (channelId: string) => void;
  onSaved: () => Promise<void>;
  onLogout: () => void;
}) {
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [savedPrices, setSavedPrices] = useState<Record<string, string>>({});
  const [profileChannelId, setProfileChannelId] = useState("");
  const [profileRetry, setProfileRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [analyticsConsented, setAnalyticsConsented] = useState(false);
  const [consentChecked, setConsentChecked] = useState(false);

  const protection = useUnsavedChanges(
    !loading && (JSON.stringify(prices) !== JSON.stringify(savedPrices) || consentChecked),
    saving,
  );

  // 이전에 등록한 확정가가 있으면 미리 채워 바로 수정할 수 있게 한다.
  useEffect(() => {
    if (!channelId) {
      setPrices({});
      setProfileChannelId("");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    // 채널이 바뀌는 동안 앞 채널의 가격을 감추고 현재 채널이 로드된 경우에만 제출한다.
    setLoading(true);
    setError("");
    setPrices({});
    setProfileChannelId("");
    void matchingApi<{ profile: Collaboration }>(
      `matching/channels/${channelId}/profile/`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) {
          const values = Object.fromEntries(
            Object.entries(result.profile.prices || {}).map(([code, amount]) => [
              code,
              String(amount),
            ]),
          );
          setPrices(values);
          setSavedPrices(values);
          setAnalyticsEnabled(result.profile.analytics_enabled);
          setAnalyticsConsented(result.profile.analytics_consented);
          setConsentChecked(false);
          setProfileChannelId(channelId);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError((e as Error).message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [channelId, profileRetry, csrf]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!onboardingProfileReady(channelId, profileChannelId) || loading || saving || busy) return;
    const payload: Record<string, number> = {};
    for (const [code, raw] of Object.entries(prices)) payload[code] = Number(raw);
    const invalid = validatePplPrices(payload);
    if (invalid) {
      setError(invalid);
      return;
    }
    setSaving(true);
    setError("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, {
        prices: payload,
        analytics_consent: analyticsEnabled && consentChecked,
      });
      setSavedPrices({ ...prices });
      setConsentChecked(false);
      await onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const options = channels
    .filter((channel) => channel.status === "CONNECTED")
    .map((channel) => ({ value: channel.id, label: channelTitle(channel) }));
  const profileReady = onboardingProfileReady(channelId, profileChannelId);
  return (
    <EnrollmentLayout
      role="creator"
      step={2}
      headline={["마지막 단계,", "단가는 내가 정해요"]}
      lead="하나만 등록해도 바로 시작할 수 있어요."
      aside={
        <PricePreview channel={channels.find((item) => item.id === channelId)} prices={prices} />
      }
    >
      <div className="ph-no-capture">
        <span className="enrollment-status enrollment-status--success">채널 연결 완료</span>
        <h1>PPL 형식별 단가를 정해 주세요</h1>
        <p className="enrollment-description">등록 후에도 언제든 바꿀 수 있어요.</p>
        {options.length > 1 ? (
          <Select
            id="onboarding-channel"
            label="조건을 등록할 채널"
            value={channelId}
            disabled={saving}
            onChange={onChannelChange}
            options={options}
          />
        ) : null}
        {error && profileReady ? (
          <div role="alert" className="notice">
            {error}
          </div>
        ) : null}
        {channelError ? (
          <div className="failure-state" role="alert">
            <p>{channelError}</p>
            <button type="button" className="button primary" onClick={onRetryChannels}>
              다시 불러오기
            </button>
          </div>
        ) : channelsLoading || loading || (channelId && !profileReady && !error) ? (
          <LoadingState label="협업 조건을 불러오고 있습니다…">
            <div className="enrollment-form">
              <PplPriceRows value={{}} onChange={() => {}} disabled variant="cards" />
              <button className="button primary enrollment-primary" disabled>
                저장하고 광고주 둘러보기
              </button>
            </div>
          </LoadingState>
        ) : !channelId ? (
          <div className="failure-state" role="alert">
            <p>연결된 채널을 확인하지 못했습니다.</p>
            <div className="empty-actions">
              <button
                type="button"
                className="button primary"
                onClick={() => window.location.reload()}
              >
                다시 불러오기
              </button>
            </div>
          </div>
        ) : !profileReady ? (
          <div className="failure-state" role="alert">
            <p>현재 채널의 조건을 불러오지 못했습니다. {error} 다시 시도해 주세요.</p>
            <div className="empty-actions">
              <button
                type="button"
                className="button primary"
                onClick={() => setProfileRetry((value) => value + 1)}
              >
                다시 불러오기
              </button>
            </div>
          </div>
        ) : (
          <form className="matching-form enrollment-form" onSubmit={save}>
            <PplPriceRows value={prices} onChange={setPrices} disabled={saving} variant="cards" />
            {analyticsEnabled && !analyticsConsented ? (
              <label className="consent analytics-optin">
                <input
                  type="checkbox"
                  className="check"
                  checked={consentChecked}
                  onChange={(event) => setConsentChecked(event.target.checked)}
                />
                <span>
                  인증된 광고주가 최근 성과와 90일 연령·성별·국가별 집계 통계를 탐색과 제안에서
                  확인하는 데 동의합니다. 협업 설정에서 언제든 중단할 수 있습니다.
                </span>
              </label>
            ) : null}
            <p className="field-hint">
              저장하면 채널명·이미지와 등록한 단가가 인증된 광고주의 탐색에 표시돼요.
            </p>
            <button
              className="button primary enrollment-primary"
              type="submit"
              disabled={saving || busy}
            >
              {saving ? "저장 중…" : "저장하고 광고주 둘러보기"}
            </button>
          </form>
        )}
        {protection.dialog}
        <GateAccountActions
          csrf={csrf}
          busy={busy || saving}
          onLogout={() => protection.request(onLogout)}
        />
      </div>
    </EnrollmentLayout>
  );
}

/** 입력 중인 단가가 광고주 탐색에서 어떻게 보이는지 미리 보여 준다. */
function PricePreview({ channel, prices }: { channel?: Channel; prices: Record<string, string> }) {
  const title = channel ? channelTitle(channel) : "내 채널";
  const rows = PPL_TYPES.filter((type) => Number(prices[type.value]) > 0);
  return (
    <div className="enrollment-preview">
      <p className="enrollment-preview-tag">광고주에게 이렇게 보여요</p>
      <div className="enrollment-preview-card">
        <p className="enrollment-preview-who">
          <IdentityAvatar src={channel?.metadata.thumbnail} name={title} variant="compact" />
          <span>{title}</span>
        </p>
        {rows.length ? (
          <ul>
            {rows.map((type) => (
              <li key={type.value}>
                <span>{type.label}</span>
                <b>{feeWonLabel(prices[type.value])}</b>
              </li>
            ))}
          </ul>
        ) : (
          <p className="enrollment-preview-empty">단가를 등록하면 여기에 보여요</p>
        )}
      </div>
    </div>
  );
}
