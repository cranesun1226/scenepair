"use client";

import { useEffect, useState } from "react";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validateFeeRange } from "@/lib/safety";
import { FeeRangePicker, type FeeRange } from "./fee-range";

export function CreatorMatching({ channelId, csrf, channelStatus, onChanged }: { channelId?: string; csrf: string; channelStatus?: string; onChanged: () => Promise<void> }) {
  const [available, setAvailable] = useState(false);
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function reload(signal?: AbortSignal) {
    const conditions: { profile: Collaboration } | null = channelId
      ? await matchingApi(`matching/channels/${channelId}/profile/`, undefined, undefined, signal)
      : null;
    if (conditions && !signal?.aborted) {
      setAvailable(conditions.profile.available);
      setRange({
        min: conditions.profile.minimum_fee ? String(conditions.profile.minimum_fee) : "",
        max: conditions.profile.maximum_fee ? String(conditions.profile.maximum_fee) : "",
      });
    }
    await onChanged();
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setAvailable(false); setRange({ min: "", max: "" }); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setSuccess("");
    try {
      if (available) {
        const message = validateFeeRange(range.min === "" ? NaN : Number(range.min), range.max === "" ? null : Number(range.max), "희망 보수");
        if (message) throw new Error(message);
      }
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, {
        available,
        minimum_fee: range.min === "" ? 0 : Number(range.min),
        maximum_fee: range.max === "" ? null : Number(range.max),
      });
      await reload();
      setSuccess("조건을 저장했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const profileForm = <form className="matching-form" onSubmit={save}>
    <div className="switch-field">
      <button type="button" role="switch" aria-checked={available} aria-label="이 채널로 브랜드 매칭에 참여" className={available ? "switch active" : "switch"} disabled={channelStatus !== "CONNECTED"} onClick={() => setAvailable(previous => !previous)}>
        <span className="switch-knob" aria-hidden="true" />
      </button>
      <span className="switch-text">이 채널로 브랜드 매칭에 참여합니다.
        {channelStatus !== "CONNECTED" ? <small>채널이 연결된 상태에서만 참여할 수 있습니다.</small> : null}
      </span>
    </div>
    {available ? <>
      <FeeRangePicker label="희망 보수 범위 (필수)" value={range} onChange={setRange} disabled={busy} />
      <p className="action-consent">저장하면 조건에 맞는 캠페인 제안을 받거나 원하는 캠페인에 직접 지원할 수 있습니다. 기업에는 개별 제안·지원에서 공유를 승인한 정보만 전달됩니다.</p>
    </> : null}
    <button className="button primary" type="submit" disabled={busy}>{busy ? "저장 중…" : "조건 저장"}</button>
  </form>;

  return <section className="creator-matching">{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">조건을 불러오고 있습니다…</p> : channelId ? <><p className="section-description">채널 분석과 별도로 조건을 등록해 주세요. 조건에 맞는 제안이 오거나 탐색 탭에서 캠페인을 골라 직접 지원할 수 있습니다.</p>{profileForm}</> : <p className="empty-report">위에서 채널을 선택해 주세요.</p>}</section>;
}
