"use client";

import { useEffect, useState } from "react";
import { matchingApi, type Collaboration } from "@/lib/matching-api";
import { validatePplPrices } from "@/lib/safety";
import { PplPriceRows } from "./fee-exact";
import { ConfirmDialog, EmptyState, SectionHeader } from "./ui";

export function CreatorMatching({ channelId, csrf, channelStatus, onChanged }: { channelId?: string; csrf: string; channelStatus?: string; onChanged: () => Promise<void> }) {
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [eligible, setEligible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  async function reload(signal?: AbortSignal) {
    const conditions: { profile: Collaboration } | null = channelId
      ? await matchingApi(`matching/channels/${channelId}/profile/`, undefined, undefined, signal)
      : null;
    if (conditions && !signal?.aborted) {
      setEligible(conditions.profile.eligible);
      setPrices(Object.fromEntries(Object.entries(conditions.profile.prices || {}).map(([code, amount]) => [code, String(amount)])));
    }
    await onChanged();
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setEligible(false); setPrices({}); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setSuccess("");
    try {
      const payload: Record<string, number> = {};
      for (const [code, raw] of Object.entries(prices)) payload[code] = Number(raw);
      const message = validatePplPrices(payload);
      if (message) throw new Error(message);
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, { prices: payload });
      await reload();
      setSuccess("조건을 저장했습니다. 기업 탐색에 노출됩니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    setConfirmingClear(false);
    setBusy(true); setError(""); setSuccess("");
    try {
      await matchingApi(`matching/channels/${channelId}/profile/clear/`, csrf, {});
      await reload();
      setSuccess("노출을 중단했습니다. 조건을 다시 저장하면 기업 탐색에 노출됩니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const connected = channelStatus === "CONNECTED";
  const profileForm = <form className="matching-form" onSubmit={save}>
    {!connected ? <p role="status" className="setup-notice">채널이 연결된 상태에서만 조건을 저장할 수 있습니다.</p>
      : eligible ? <p role="status" className="success-notice">기업 탐색에 노출 중입니다. 확정가를 바꾸면 바로 반영됩니다.</p>
        : <p role="status" className="setup-notice">확정가를 1개 이상 저장하면 기업 탐색에 노출됩니다.</p>}
    <PplPriceRows value={prices} onChange={setPrices} disabled={busy || !connected} />
    <p className="action-consent">저장하면 조건에 맞는 캠페인 제안을 받거나 원하는 캠페인에 직접 지원할 수 있습니다. 기업에는 개별 제안·지원에서 공유를 승인한 정보만 전달됩니다.</p>
    <div className="form-actions">
      <button className="button primary" type="submit" disabled={busy || !connected}>{busy ? "저장 중…" : "조건 저장"}</button>
      {eligible ? <button className="button danger" type="button" disabled={busy} onClick={() => setConfirmingClear(true)}>노출 중단</button> : null}
    </div>
  </form>;

  return <section className="creator-matching">{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">조건을 불러오고 있습니다…</p> : channelId ? <><SectionHeader title="매칭 조건" description="채널 분석과 별도로 조건을 등록해 주세요. 확정가를 저장하면 기업 탐색에 노출되고, 조건에 맞는 제안을 받거나 탐색 탭에서 캠페인을 골라 직접 지원할 수 있습니다." />{profileForm}</> : <EmptyState title="아직 채널이 선택되지 않았습니다" description="위에서 채널을 선택해 주세요." />}
    <ConfirmDialog open={confirmingClear} danger busy={busy} title="기업 노출을 중단할까요?" description="확정가가 모두 삭제되고 기업 탐색에서 내려갑니다. 직접 거래의 미확정 지원·관심 표시는 철회되고, 운영 협업은 포투런이 진행 여부를 확인합니다. 삭제한 가격은 복원되지 않습니다." confirmLabel="노출 중단" onCancel={() => setConfirmingClear(false)} onConfirm={() => void clear()} />
  </section>;
}
