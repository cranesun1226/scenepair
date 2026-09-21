"use client";

import { useEffect, useRef, useState } from "react";
import { channelTitle, type Channel } from "@/lib/creator-api";
import { onboardingProfileReady } from "@/lib/creator-onboarding";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validatePplPrices } from "@/lib/safety";
import { PplPriceRows } from "./fee-exact";
import { Select } from "./ui";

/** YouTube 연결 직후 1회성 조건 온보딩. 닫을 수 없고 확정가 저장해야 콘솔이 열린다. */
export function CreatorOnboardingModal({ channels, channelId, csrf, busy, onChannelChange, onSaved }: {
  channels: Channel[];
  channelId: string;
  csrf: string;
  busy: boolean;
  onChannelChange: (channelId: string) => void;
  onSaved: () => Promise<void>;
}) {
  const card = useRef<HTMLDivElement>(null);
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [profileChannelId, setProfileChannelId] = useState("");
  const [profileRetry, setProfileRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // 기존 확정가가 있으면(노출 중단·구 조건) 미리 채워 바로 저장할 수 있게 한다.
  useEffect(() => {
    if (!channelId) {
      setPrices({}); setProfileChannelId(""); setLoading(false);
      return;
    }
    const controller = new AbortController();
    // 채널이 바뀌는 동안 앞 채널의 가격을 감추고 현재 채널이 로드된 경우에만 제출한다.
    setLoading(true); setError(""); setPrices({}); setProfileChannelId("");
    void matchingApi<{ profile: Collaboration }>(`matching/channels/${channelId}/profile/`, undefined, undefined, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setPrices(Object.fromEntries(Object.entries(result.profile.prices || {}).map(([code, amount]) => [code, String(amount)])));
          setProfileChannelId(channelId);
        }
      })
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId, profileRetry]);

  // 뒤 콘솔 스크롤을 잠그고 포커스를 다이얼로그 안에 가둔다. Esc·오버레이로 닫지 않는다.
  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    card.current?.querySelector<HTMLElement>("button:not([disabled]), input:not([disabled]), textarea, [tabindex]:not([tabindex='-1'])")?.focus({ preventScroll: true });
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Tab" || !card.current) return;
      const items = Array.from(card.current.querySelectorAll<HTMLElement>("a[href], button:not([disabled]), input:not([disabled]), textarea, [tabindex]:not([tabindex='-1'])"))
        .filter(item => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== "hidden");
      const first = items[0];
      const last = items.at(-1);
      if (!first || !last) return;
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("keydown", onKeyDown); document.body.style.overflow = previous; };
  }, []);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!onboardingProfileReady(channelId, profileChannelId) || loading) return;
    const payload: Record<string, number> = {};
    for (const [code, raw] of Object.entries(prices)) payload[code] = Number(raw);
    const invalid = validatePplPrices(payload);
    if (invalid) { setError(invalid); return; }
    setSaving(true); setError("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, { prices: payload });
      await onSaved();
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  const options = channels.filter(channel => channel.status === "CONNECTED").map(channel => ({ value: channel.id, label: channelTitle(channel) }));
  const profileReady = onboardingProfileReady(channelId, profileChannelId);
  return <div className="dialog-overlay dialog-overlay--centered">
    <div ref={card} className="dialog-card ph-no-capture" role="dialog" aria-modal="true" aria-label="매칭 조건 등록">
      <div className="dialog-head"><h2>매칭 조건을 등록해 주세요</h2></div>
      <div className="dialog-body">
        <p>콘솔을 열기 전 마지막 단계입니다. 제공하는 PPL 유형의 확정가를 1개 이상 저장하면 기업 탐색에 노출되고 캠페인을 둘러볼 수 있습니다.</p>
        {options.length > 1 ? <Select id="onboarding-channel" label="조건을 등록할 채널" value={channelId} disabled={saving} onChange={onChannelChange} options={options} /> : null}
        {error && profileReady ? <div role="alert" className="notice">{error}</div> : null}
        {!channelId ? <div className="failure-state" role="alert"><p>연결된 채널을 확인하지 못했습니다.</p><div className="empty-actions"><button type="button" className="button primary" onClick={() => window.location.reload()}>다시 불러오기</button></div></div>
          : loading || (!profileReady && !error) ? <p role="status">조건을 불러오고 있습니다…</p>
          : !profileReady ? <div className="failure-state" role="alert"><p>현재 채널의 조건을 불러오지 못했습니다. {error} 다시 시도해 주세요.</p><div className="empty-actions"><button type="button" className="button primary" onClick={() => setProfileRetry(value => value + 1)}>다시 불러오기</button></div></div>
          : <form className="matching-form" onSubmit={save}>
            <PplPriceRows value={prices} onChange={setPrices} disabled={saving} />
            <p className="action-consent">저장하면 기업 탐색에 바로 노출되고, 조건에 맞는 캠페인 제안을 받거나 원하는 캠페인에 직접 지원할 수 있습니다. 기업에는 개별 제안·지원에서 공유를 승인한 정보만 전달됩니다.</p>
            <button className="button primary" type="submit" disabled={saving || busy}>{saving ? "저장 중…" : "조건 저장하고 시작하기"}</button>
          </form>}
      </div>
    </div>
  </div>;
}
