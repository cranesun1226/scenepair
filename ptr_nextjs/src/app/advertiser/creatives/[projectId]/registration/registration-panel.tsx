"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft, Check, Download, ExternalLink, LoaderCircle, Megaphone, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { CreativeAsset, CreativeProject, CreativeRegistration, creativeStatusLabel, getCreativeProject, mutationHeaders } from "@/lib/creatives";
import { getPublicConfig } from "@/lib/config";
import { IntegrationStatus } from "@/lib/meta-ads";

type PublishAssets = { can_publish: boolean; missing_permissions: string[]; pages: { id: string; name: string; tasks: string[] }[]; preset_version: string };

function localInputDate(date: Date) {
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

export function CreativeRegistrationPanel({ projectId }: { projectId: string }) {
  const [project, setProject] = useState<CreativeProject | null>(null);
  const [integration, setIntegration] = useState<IntegrationStatus | null>(null);
  const [assets, setAssets] = useState<PublishAssets | null>(null);
  const [metaConfigured, setMetaConfigured] = useState(false);
  const [registration, setRegistration] = useState<CreativeRegistration | null>(null);
  const [pageId, setPageId] = useState("");
  const [campaignName, setCampaignName] = useState("");
  const [adsetName, setAdsetName] = useState("");
  const [adName, setAdName] = useState("");
  const [budget, setBudget] = useState("10000");
  const [startTime, setStartTime] = useState(() => localInputDate(new Date(Date.now() + 20 * 60_000)));
  const [endTime, setEndTime] = useState(() => localInputDate(new Date(Date.now() + 7 * 86_400_000)));
  const [specialCategoryNone, setSpecialCategoryNone] = useState(false);
  const [pausedConfirmed, setPausedConfirmed] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const current = await getCreativeProject(projectId);
      setProject(current);
      setRegistration(current.registration ?? null);
      const title = current.title || "포투런 AI 광고";
      setCampaignName(value => value || `${title} 캠페인`);
      setAdsetName(value => value || `${title} 광고 세트`);
      setAdName(value => value || `${title} 광고`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "등록 정보를 불러오지 못했어요."); }
  }, [projectId]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    void getPublicConfig().then(config => {
      setMetaConfigured(config.meta_publish_configured);
      if (!config.meta_publish_configured) return;
      void api<IntegrationStatus>("advertiser/integrations/meta/").then(setIntegration).catch(() => setIntegration(null));
    });
  }, []);
  useEffect(() => {
    if (!metaConfigured || integration?.status !== "connected" || !integration.can_publish) return;
    void api<PublishAssets>("advertiser/integrations/meta/publish-assets/").then(data => { setAssets(data); setPageId(value => value || data.pages[0]?.id || ""); }).catch(caught => setError(caught instanceof Error ? caught.message : "Meta Page를 불러오지 못했어요."));
  }, [integration, metaConfigured]);
  useEffect(() => {
    if (!registration || !["queued", "running", "retry"].includes(registration.status)) return;
    const timer = window.setTimeout(async () => {
      const next = await api<CreativeRegistration>(`advertiser/creative-registrations/${registration.id}/`);
      setRegistration(next);
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [registration]);

  const approval = project?.latest_approval ?? null;
  const selectedDraft = useMemo(() => project?.drafts?.find(item => item.current_revision?.id === approval?.revision_id), [approval?.revision_id, project?.drafts]);

  async function prepareManual() {
    if (!approval) return;
    setBusy("manual"); setError("");
    try {
      const created = await api<CreativeRegistration>(`advertiser/creative-approvals/${approval.id}/registrations/`, { method: "POST", headers: mutationHeaders(undefined, project?.lock_version), body: { channel: "manual", publish_config: null } });
      setRegistration(created);
      await exportPackage(created);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "다운로드를 준비하지 못했어요."); }
    finally { setBusy(""); }
  }

  async function exportPackage(target = registration) {
    if (!target) return;
    setBusy("export"); setError("");
    try {
      const result = await api<{ asset: CreativeAsset }>(`advertiser/creative-registrations/${target.id}/export/`, { method: "POST", headers: mutationHeaders(), body: {} });
      window.location.assign(result.asset.content_url);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "다운로드를 준비하지 못했어요."); }
    finally { setBusy(""); }
  }

  async function prepareMeta(event: FormEvent) {
    event.preventDefault();
    if (!approval || !integration?.ad_account) return;
    setBusy("prepare"); setError("");
    try {
      const created = await api<CreativeRegistration>(`advertiser/creative-approvals/${approval.id}/registrations/`, {
        method: "POST",
        headers: mutationHeaders(undefined, project?.lock_version),
        body: { channel: "meta_api", publish_config: { ad_account_id: integration.ad_account.id, page_id: pageId, campaign_name: campaignName, adset_name: adsetName, ad_name: adName, daily_budget_krw: Number(budget), start_time: new Date(startTime).toISOString(), end_time: endTime ? new Date(endTime).toISOString() : null, country: "KR", age_min: 18, age_max: 65, confirm_special_category_none: specialCategoryNone, objective: "OUTCOME_TRAFFIC", placement: "facebook_feed" } },
      });
      setRegistration(created);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Meta 등록 설정을 저장하지 못했어요."); }
    finally { setBusy(""); }
  }

  async function publish() {
    if (!registration) return;
    setBusy("publish"); setError("");
    try {
      const queued = await api<CreativeRegistration>(`advertiser/creative-registrations/${registration.id}/publish/`, { method: "POST", headers: mutationHeaders(), body: { confirm_paused_creation: pausedConfirmed, snapshot_hash: registration.snapshot_hash } });
      setRegistration(queued);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Meta 등록을 시작하지 못했어요."); }
    finally { setBusy(""); }
  }

  if (!project && !error) return <p className="loading-message" role="status">등록 화면을 준비하는 중…</p>;
  if (!project) return <div className="notice" role="alert"><p>{error}</p><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></div>;
  if (!approval) return <div className="notice"><h1>승인된 광고 소재가 필요해요</h1><p>초안 검토 화면에서 최종 소재를 먼저 승인해주세요.</p><Link className="text-link" href={`/advertiser/creatives/${project.id}`}><ArrowLeft aria-hidden="true"/>초안 검토로 돌아가기</Link></div>;

  return <>
    <div className="creative-breadcrumb"><Link href="/advertiser">내 광고</Link><span aria-hidden="true">/</span><Link href={`/advertiser/creatives/${project.id}`}>AI 광고 소재</Link><span aria-hidden="true">/</span><span>Meta 등록</span></div>
    <div className="account-heading creative-heading"><div><span className="creative-kicker"><Megaphone aria-hidden="true"/>META READY</span><h1>광고 등록 준비</h1><p>승인한 소재를 내려받거나 Meta에 안전하게 PAUSED 상태로 등록합니다.</p></div><span className="creative-step-badge">3 / 3 · Meta 등록</span></div>
    <ol className="creative-steps" aria-label="광고 소재 제작 단계"><li className="complete"><b><Check aria-hidden="true"/></b><span>제품 입력</span></li><li className="complete"><b><Check aria-hidden="true"/></b><span>초안 검토</span></li><li className="active"><b>3</b><span>Meta 등록</span></li></ol>

    <div className="registration-layout">
      <div className="registration-main">
        <section className="approved-creative"><div className="section-heading"><div><h2>승인된 광고 소재</h2><p>이 이미지와 문구가 변경 없이 등록됩니다.</p></div><span className="status status-selected">승인 완료</span></div>{selectedDraft?.current_revision?.final_asset && <img src={`${selectedDraft.current_revision.final_asset.content_url}?variant=thumbnail`} alt="승인된 광고 소재"/>}<div><h3>{selectedDraft?.current_revision?.payload.copy?.headline || project.title}</h3><p>{selectedDraft?.current_revision?.payload.copy?.primary_text}</p><small>승인 만료 {new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(approval.expires_at))}</small></div></section>

        <section className="manual-package"><div><Download aria-hidden="true"/><div><h2>수동 등록 패키지</h2><p>이미지, 문구, 캠페인 설정 안내가 포함된 ZIP 파일입니다.</p></div></div><button className="button secondary" type="button" onClick={() => registration?.channel === "manual" ? void exportPackage() : void prepareManual()} disabled={Boolean(busy)}>{busy === "manual" || busy === "export" ? "준비 중…" : "ZIP 다운로드"}</button></section>

        {metaConfigured ? <section className="meta-publish-form"><div className="section-heading"><div><h2>Meta에 직접 등록</h2><p>광고 계정과 Page를 다시 확인한 뒤 모든 객체를 PAUSED로 생성합니다.</p></div></div>
          {!integration ? <p className="loading-message">Meta 연결 상태를 확인하는 중…</p> : integration.status !== "connected" || !integration.can_publish ? <div className="creative-alert"><div><h3>Meta 쓰기 권한이 필요해요</h3><p>{integration.missing_permissions.length ? `필요 권한: ${integration.missing_permissions.join(", ")}` : "Meta 광고 계정과 Page 사용 권한을 연결해주세요."}</p></div><Link className="button small secondary" href={`/advertiser/integrations/meta?intent=upgrade_publish&return_to=${encodeURIComponent(`/advertiser/creatives/${project.id}/registration`)}`}>Meta 권한 연결</Link></div> : registration?.channel === "meta_api" ? <PreparedRegistration registration={registration} pausedConfirmed={pausedConfirmed} setPausedConfirmed={setPausedConfirmed} busy={busy} publish={publish}/> : <form className="registration-form" onSubmit={prepareMeta}>
            <div className="creative-two-columns"><div className="field"><label htmlFor="meta-account">광고 계정</label><input id="meta-account" value={`${integration.ad_account?.name ?? ""} · ${integration.ad_account?.masked_external_id ?? ""}`} disabled/></div><div className="field"><label htmlFor="meta-page">Facebook Page</label><select id="meta-page" value={pageId} onChange={event => setPageId(event.target.value)} required><option value="">Page 선택</option>{assets?.pages.map(page => <option value={page.id} key={page.id}>{page.name}</option>)}</select></div></div>
            <div className="field"><label htmlFor="campaign-name">캠페인 이름</label><input id="campaign-name" value={campaignName} onChange={event => setCampaignName(event.target.value)} maxLength={120} required/></div>
            <div className="creative-two-columns"><div className="field"><label htmlFor="adset-name">광고 세트 이름</label><input id="adset-name" value={adsetName} onChange={event => setAdsetName(event.target.value)} maxLength={120} required/></div><div className="field"><label htmlFor="ad-name">광고 이름</label><input id="ad-name" value={adName} onChange={event => setAdName(event.target.value)} maxLength={120} required/></div></div>
            <div className="creative-three-columns"><div className="field"><label htmlFor="daily-budget">일 예산</label><div className="input-suffix"><input id="daily-budget" type="number" min="1" max="1000000" step="1" value={budget} onChange={event => setBudget(event.target.value)} required/><span>원</span></div></div><div className="field"><label htmlFor="start-time">시작</label><input id="start-time" type="datetime-local" value={startTime} onChange={event => setStartTime(event.target.value)} required/></div><div className="field"><label htmlFor="end-time">종료</label><input id="end-time" type="datetime-local" value={endTime} onChange={event => setEndTime(event.target.value)}/></div></div>
            <dl className="publish-preset"><div><dt>목표</dt><dd>트래픽</dd></div><div><dt>타깃</dt><dd>대한민국 · 18–65세</dd></div><div><dt>노출 위치</dt><dd>Facebook 피드</dd></div><div><dt>목적지</dt><dd>{registration?.destination_url || String(project.destination_config.url ?? project.source_url)}</dd></div></dl>
            <label className="creative-check"><input type="checkbox" checked={specialCategoryNone} onChange={event => setSpecialCategoryNone(event.target.checked)}/><span>주택, 고용, 금융 상품·서비스, 사회 이슈·선거·정치 광고에 해당하지 않음을 확인합니다.</span></label>
            <button className="button" disabled={!pageId || !specialCategoryNone || busy === "prepare"}>{busy === "prepare" ? <>설정 저장 중 <LoaderCircle className="spin" aria-hidden="true"/></> : "등록 설정 검토"}</button>
          </form>}
        </section> : <section className="notice"><h2>Meta 직접 등록은 운영 검증 중이에요</h2><p>수동 등록 패키지는 지금 사용할 수 있습니다.</p></section>}
      </div>
      <aside className="registration-aside"><section><ShieldCheck aria-hidden="true"/><h2>집행 전 안전장치</h2><ul><li>Campaign, Ad Set, Ad를 모두 PAUSED로 생성</li><li>승인한 이미지 해시와 목적지를 서버에서 재검증</li><li>등록 상태가 불확실하면 자동 재전송 중지</li></ul></section><section><h2>승인 정보</h2><dl><div><dt>프로젝트</dt><dd>{project.title || "AI 광고 소재"}</dd></div><div><dt>선택 소재</dt><dd>소재 {selectedDraft?.slot ?? "—"}</dd></div><div><dt>등록 상태</dt><dd>{creativeStatusLabel(registration?.status)}</dd></div></dl>{registration?.external_objects?.campaign_id && <a className="text-link" href={`https://business.facebook.com/adsmanager/manage/campaigns?act=${integration?.ad_account?.masked_external_id?.replace(/\D/g, "") ?? ""}`} target="_blank" rel="noreferrer">Meta 광고 관리자 <ExternalLink aria-hidden="true"/></a>}</section></aside>
    </div>
    {error && <p className="error creative-page-error" role="alert">{error}</p>}
  </>;
}

function PreparedRegistration({ registration, pausedConfirmed, setPausedConfirmed, busy, publish }: { registration: CreativeRegistration; pausedConfirmed: boolean; setPausedConfirmed: (value: boolean) => void; busy: string; publish: () => Promise<void> }) {
  const terminal = ["registered", "failed", "partial", "unknown", "cancelled"].includes(registration.status);
  return <div className="prepared-registration"><div className={`registration-state registration-${registration.status}`}>{["queued", "running", "retry"].includes(registration.status) ? <LoaderCircle className="spin" aria-hidden="true"/> : <Check aria-hidden="true"/>}<div><h3>{creativeStatusLabel(registration.status)}</h3><p>{registration.status === "registered" ? "Meta 광고 관리자에서 검토 후 직접 활성화해주세요." : registration.status === "unknown" ? "중복 생성을 막기 위해 자동 재전송을 멈췄습니다. 운영자 확인이 필요합니다." : `현재 단계: ${registration.publish_step || "등록 준비"}`}</p></div></div>{registration.status === "prepared" && <><label className="creative-check emphasized"><input type="checkbox" checked={pausedConfirmed} onChange={event => setPausedConfirmed(event.target.checked)}/><span>모든 광고 객체가 PAUSED 상태로 생성되며 자동 집행되지 않음을 확인합니다.</span></label><button className="button" type="button" onClick={() => void publish()} disabled={!pausedConfirmed || busy === "publish"}>{busy === "publish" ? "등록 요청 중…" : "Meta에 PAUSED로 등록"}</button></>}{terminal && registration.error_code && <p className="error">확인 코드: {registration.error_code}</p>}</div>;
}
