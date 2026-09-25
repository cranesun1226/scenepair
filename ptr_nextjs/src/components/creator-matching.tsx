"use client";

import { useEffect, useState } from "react";
import { matchingApi, type Collaboration, type CreatorChannel } from "@/lib/matching-api";
import { number, timestamp } from "@/lib/creator-api";
import { validatePplPrices } from "@/lib/safety";
import { PplPriceRows } from "./fee-exact";
import { ConfirmDialog, EmptyState, SectionHeader } from "./ui";
import { channelEvent } from "@/lib/channel-analytics";

type Impact = { blocked: boolean; shared_offer_count: number; withdrawn_application_count: number; confirmation_token: string };
type Preview = { creator: CreatorChannel; visible: boolean };

export function CreatorMatching({ channelId, csrf, channelStatus, onChanged, onDirtyChange }: { channelId?: string; csrf: string; channelStatus?: string; onChanged: () => Promise<void>; onDirtyChange?: (dirty: boolean) => void }) {
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [savedPrices, setSavedPrices] = useState<Record<string, string>>({});
  const [registered, setRegistered] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [preview, setPreview] = useState<Preview>();
  const [impact, setImpact] = useState<Impact>();
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [confirmingClear, setConfirmingClear] = useState(false);
  const [error, setError] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [success, setSuccess] = useState("");
  const dirty = JSON.stringify(prices) !== JSON.stringify(savedPrices);

  async function reload(signal?: AbortSignal) {
    const conditions: { profile: Collaboration } | null = channelId
      ? await matchingApi(`matching/channels/${channelId}/profile/`, undefined, undefined, signal)
      : null;
    if (conditions && !signal?.aborted) {
      setRegistered(conditions.profile.registered);
      setHidden(!!conditions.profile.discovery_paused_at);
      const values = Object.fromEntries(Object.entries(conditions.profile.prices || {}).map(([code, amount]) => [code, String(amount)]));
      setPrices(values); setSavedPrices(values);
    }
    if (channelId) {
      try {
        const savedPreview = await matchingApi<Preview>(`matching/channels/${channelId}/profile/preview/`, undefined, undefined, signal);
        if (!signal?.aborted) { setPreview(savedPreview); setPreviewError(""); }
      } catch {
        if (!signal?.aborted) { setPreview(undefined); setPreviewError("미리보기를 불러오지 못했습니다."); }
      }
    }
    await onChanged();
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setRegistered(false); setHidden(false); setPrices({}); setSavedPrices({}); setPreview(undefined); setPreviewError(""); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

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
      setSuccess(hidden ? "조건을 저장했습니다. 광고주 탐색에서는 계속 숨김 상태입니다." : "조건을 저장했습니다. 광고주 탐색에 반영됩니다.");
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
      setSuccess(visible ? "광고주 탐색에 다시 공개했습니다." : "광고주 탐색에서 숨겼습니다. 가격과 진행 중인 협업은 유지됩니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function openPreview() {
    if (!channelId) return;
    setBusy(true); setPreviewError("");
    try { setPreview(await matchingApi<Preview>(`matching/channels/${channelId}/profile/preview/`)); channelEvent("channel_preview_opened", { scope: "directory" }); }
    catch { setPreviewError(preview ? "새로고침하지 못했습니다. 이전 조회 결과를 표시합니다." : "미리보기를 불러오지 못했습니다."); }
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
      setSuccess("조건을 삭제하고 미확정 정보 공유를 철회했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const connected = channelStatus === "CONNECTED";
  const status = !connected ? "채널 재연결 필요" : !registered ? "조건 미등록" : hidden ? "광고주 탐색에서 숨김" : "광고주 탐색에 공개 중";
  const profileForm = <form className="matching-form" onSubmit={save}>
    <SectionHeader title="유형별 확정가" description="저장된 가격은 광고주 탐색에 반영됩니다. 숨김 상태라면 다시 공개할 때 적용됩니다." />
    <PplPriceRows value={prices} onChange={setPrices} disabled={busy || !connected} />
    <div className="form-actions">
      <button className="button primary" type="submit" disabled={busy || !connected || (!dirty && registered)}>{busy ? "저장 중…" : registered ? "변경사항 저장" : "조건 저장하고 공개"}</button>
      {dirty ? <span role="status" className="matching-dirty-status">저장되지 않은 변경사항</span> : null}
    </div>
  </form>;

  return <section className="creator-matching ph-no-capture">{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">협업 설정을 불러오고 있습니다…</p> : channelId ? <>
    <SectionHeader title="협업 설정" description="광고주에게 보이는 유형별 확정가와 탐색 공개 상태를 관리합니다." />
    <div className="collaboration-layout">
    <div className="collaboration-editor">
    <div className="collaboration-visibility"><div><strong>{status}</strong><p>숨기면 새 직접 제안과 후보 탐색에서 제외됩니다. 가격과 이미 진행 중인 협업은 유지됩니다.</p></div>{registered && connected ? <button className="button quiet" type="button" disabled={busy || dirty} onClick={() => void changeVisibility(hidden)}>{hidden ? "다시 공개" : "탐색에서 숨기기"}</button> : null}</div>
    {profileForm}
    {registered ? <section className="collaboration-danger"><h3>조건 삭제·미확정 공유 철회</h3><p>가격을 삭제하고 미확정 정보 공유를 철회합니다. 일부 지원·관심 표시도 철회될 수 있습니다. 이 작업은 탐색에서 숨기기와 다릅니다.</p><button className="button danger" type="button" disabled={busy} onClick={() => void openClear()}>삭제 영향 확인</button></section> : null}
    </div>
    <section className="report-section collaboration-preview-panel"><SectionHeader title="광고주 화면 미리보기" description={dirty ? "현재 저장된 가격을 표시합니다. 변경사항을 저장하면 업데이트됩니다." : "현재 저장된 공개 정보입니다."} actions={<button className="button quiet" type="button" disabled={busy} onClick={() => void openPreview()}>새로고침</button>} />
      <div className="collaboration-sharing-scope"><div><strong>탐색 공개 시 표시</strong><span>채널 정보 · 유형별 확정가 · 최근 영상 평균 조회수</span></div><div><strong>제안별 동의 후 공유</strong><span>최근 성과와 시청자 정보는 동의한 해당 광고주에게만 공유</span></div></div>
      {previewError ? <p className="report-note" role="alert">{previewError}</p> : null}
      {preview ? <div className="collaboration-preview"><p className="collaboration-preview-status">{preview.visible ? "현재 광고주 탐색에 공개 중" : "현재 탐색에서 보이지 않음"}</p><h3>{preview.creator.title}</h3><p>구독자 {number(preview.creator.subscriber_count)}명 · 공개 영상 {number(preview.creator.video_count)}개</p><p>최근 영상 평균 조회수 {preview.creator.avg_views == null ? "—" : `${number(preview.creator.avg_views)}회`}{preview.creator.avg_views_at ? ` · 기준 ${timestamp(preview.creator.avg_views_at)}` : ""}</p>{preview.creator.prices.length ? <div className="collaboration-preview-prices"><p>참고 CPV = 확정가 ÷ 최근 영상 평균 조회수 · 광고 성과를 보장하지 않습니다.</p><ul>{preview.creator.prices.map(item => <li key={item.ppl_type}><strong>{item.ppl_type_label} · {number(item.price)}원</strong><span>참고 CPV {item.cpv == null ? "—" : `${number(item.cpv, 1)}원/회`}</span></li>)}</ul></div> : null}{preview.creator.youtube_id ? <a className="button quiet" href={`https://www.youtube.com/channel/${encodeURIComponent(preview.creator.youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 열기 ↗</a> : null}</div> : null}
      {!preview && !previewError ? <p className="report-note">저장된 공개 정보를 확인할 수 없습니다.</p> : null}
    </section>
    </div>
  </> : <EmptyState title="아직 채널이 선택되지 않았습니다" description="위에서 채널을 선택해 주세요." />}
    <ConfirmDialog open={confirmingClear} danger busy={busy || !!impact?.blocked} title="조건을 삭제하고 미확정 공유를 철회할까요?" description={impact?.blocked ? "협의 중인 직접 거래가 있어 지금은 삭제할 수 없습니다. 해당 제안을 먼저 확인해 주세요." : `유형별 확정가가 삭제됩니다. 미확정 공유 ${impact?.shared_offer_count ?? 0}건이 회수되고, 그중 지원·관심 표시 ${impact?.withdrawn_application_count ?? 0}건이 철회됩니다. 삭제한 가격은 복원되지 않습니다.`} confirmLabel="삭제·철회" onCancel={() => setConfirmingClear(false)} onConfirm={() => void clear()} />
  </section>;
}
