"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, BarChart3, Building2, Check, CheckCircle2, Clock3, Database, Link2, RefreshCw, Search, ShieldCheck, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { Campaign, IntegrationStatus } from "@/lib/meta-ads";

type Candidate = { external_id: string; masked_external_id: string; name: string; currency: string; timezone_name: string; account_status: string; supported: boolean };

export function MetaIntegration() {
  const router = useRouter(), params = useSearchParams();
  const experimentId = params.get("experiment_id");
  const [status, setStatus] = useState<IntegrationStatus | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [selectedAccount, setSelectedAccount] = useState("");
  const [selectedCampaign, setSelectedCampaign] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [search, setSearch] = useState("");
  const [campaignQuery, setCampaignQuery] = useState("");
  const [campaignReload, setCampaignReload] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const restoredCurrentCampaign = useRef(false);

  const load = useCallback(async () => {
    setError("");
    try { setStatus(await api<IntegrationStatus>("advertiser/integrations/meta/")); }
    catch (caught) { if (caught instanceof ApiError && [401, 403].includes(caught.status)) router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser/integrations/meta"); else setError(caught instanceof Error ? caught.message : "연결 상태를 불러오지 못했어요."); }
  }, [router]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const timeout = window.setTimeout(() => setCampaignQuery(search.trim()), 300);
    return () => window.clearTimeout(timeout);
  }, [search]);
  useEffect(() => {
    if (status?.status === "connected" && !status.ad_account) void api<{ results: Candidate[] }>("advertiser/integrations/meta/ad-accounts/").then(data => setCandidates(data.results)).catch(caught => setError(caught instanceof Error ? caught.message : "광고 계정을 불러오지 못했어요."));
    if (status?.ad_account) void api<{ results: Campaign[] }>(`advertiser/integrations/meta/campaigns/?search=${encodeURIComponent(campaignQuery)}`).then(data => {
      setCampaigns(data.results);
      const current = data.results.find(campaign => String(campaign.connected_experiment_id) === experimentId);
      if (current && !restoredCurrentCampaign.current) {
        restoredCurrentCampaign.current = true;
        setSelectedCampaign(current.id);
        setConfirmed(true);
      }
    }).catch(caught => setError(caught instanceof Error ? caught.message : "캠페인을 불러오지 못했어요."));
  }, [campaignQuery, campaignReload, experimentId, status]);

  const selectedCampaignData = campaigns.find(campaign => campaign.id === selectedCampaign);
  const alreadyConnected = Boolean(
    experimentId && String(selectedCampaignData?.connected_experiment_id) === experimentId
  );

  async function beginConnection() {
    setBusy(true); setError("");
    try { const result = await api<{ authorization_url: string }>("advertiser/integrations/meta/connect/", { intent: status?.status === "reauth_required" ? "reconnect" : "connect" }); window.location.assign(result.authorization_url); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Meta 연결을 시작하지 못했어요."); setBusy(false); }
  }
  async function chooseAccount() {
    if (!selectedAccount) return; setBusy(true); setError("");
    try { await api("advertiser/integrations/meta/ad-account/", { method: "POST", body: { external_id: selectedAccount }, headers: { "Idempotency-Key": crypto.randomUUID() } }); await load(); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "광고 계정을 선택하지 못했어요."); }
    finally { setBusy(false); }
  }
  async function connectCampaign() {
    if (!selectedCampaign || !experimentId || !confirmed) return; setBusy(true); setError("");
    try { await api(`advertiser/experiments/${experimentId}/meta-binding/`, { method: "POST", body: { campaign_id: selectedCampaign, confirm_exclusive: true }, headers: { "Idempotency-Key": crypto.randomUUID() } }); router.push(`/advertiser/experiments/${experimentId}`); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "캠페인을 연결하지 못했어요."); setBusy(false); }
  }
  async function disconnect() {
    setBusy(true); setError("");
    try { await api<void>("advertiser/integrations/meta/", { method: "DELETE", body: { confirm: true } }); dialog.current?.close(); await load(); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "연결을 해제하지 못했어요."); }
    finally { setBusy(false); }
  }

  if (!status && !error) return <p className="loading-message" role="status">Meta 연결 상태를 불러오는 중…</p>;
  return <>
    <nav className="breadcrumb" aria-label="현재 위치"><Link href="/advertiser">내 광고</Link><span>›</span><span aria-current="page">Meta 연결 설정</span></nav>
    <header className="integration-heading"><h1>Meta 광고 성과 연결</h1><p>광고 성과를 읽어와요. 광고 생성·예산 변경·중지는 Meta 광고 관리자에서 진행해주세요.</p></header>
    {error && <div className="notice" role="alert">{error}</div>}
    <div className="integration-layout"><div className="integration-main">
      {!status?.enabled ? <section className="connection-empty"><ShieldCheck aria-hidden="true"/><div><h2>Meta 연결을 준비하고 있어요</h2><p>기능 플래그와 운영 검증이 완료되면 이 화면에서 연결할 수 있어요.</p></div></section> : status.status !== "connected" ? <section className="connection-empty"><Link2 aria-hidden="true"/><div><h2>{status.status === "reauth_required" ? "접근 권한을 다시 확인해주세요" : "Meta 광고 계정을 연결하세요"}</h2><p>카카오 서비스 로그인은 그대로 유지되고, 광고 읽기 권한만 연결돼요.</p><button className="button" type="button" onClick={() => void beginConnection()} disabled={busy}>{busy ? "연결 준비 중…" : status.status === "reauth_required" ? "Meta 재연결" : "Meta 광고 성과 연결"}</button></div></section> : <section className="connection-summary"><span className="connection-rail" aria-hidden="true"/><div className="connected-state"><CheckCircle2 aria-hidden="true"/><div><h2>연결됨</h2><p>Meta 광고 계정이 정상적으로 연결되어 있어요.</p></div></div>{status.ad_account ? <div className="account-summary"><h3>{status.ad_account.name} · {status.ad_account.masked_external_id}</h3><p>{status.ad_account.currency} · {status.ad_account.timezone_name} · {status.ad_account.account_status === "1" ? "활성" : `상태 ${status.ad_account.account_status}`}</p><dl><div><dt>최근 검증</dt><dd>{formatTime(status.last_validated_at)}</dd></div><div><dt>최근 동기화</dt><dd>{formatTime(status.ad_account.last_success_at)}</dd></div></dl></div> : <div className="account-summary"><h3>광고 계정을 선택해주세요</h3><p>접근 가능한 계정 중 원화·한국 시간대 계정을 지원해요.</p></div>}<button className="quiet-button" type="button" onClick={() => void beginConnection()} disabled={busy}><ShieldCheck aria-hidden="true"/>접근 권한 다시 확인</button></section>}

      {status?.status === "connected" && !status.ad_account && <section className="account-picker report-section"><div className="section-heading"><div><h2>광고 계정 선택</h2><p>브라우저가 보낸 이름이 아니라 서버가 다시 확인한 계정 정보예요.</p></div></div><div className="selection-list">{candidates.map(account => <label key={account.external_id} className={!account.supported ? "unsupported" : ""}><input type="radio" name="account" value={account.external_id} checked={selectedAccount === account.external_id} disabled={!account.supported} onChange={() => setSelectedAccount(account.external_id)}/><span><strong>{account.name} · {account.masked_external_id}</strong><small>{account.currency} · {account.timezone_name}{!account.supported ? " · 현재 지원 예정" : ""}</small></span></label>)}</div>{candidates.length === 0 && <p className="empty-insight">읽을 수 있는 광고 계정이 없어요. Meta에서 광고 계정 접근 권한을 확인해주세요.</p>}<button className="button" type="button" onClick={() => void chooseAccount()} disabled={!selectedAccount || busy}>광고 계정 선택</button></section>}

      {status?.ad_account && <section className="campaign-picker"><div className="section-heading"><div><h2>연결할 캠페인</h2><p>{experimentId ? "실험에 사용할 기존 캠페인을 선택해주세요." : "제품 상세의 성장 실험에서 연결할 캠페인을 선택할 수 있어요."}</p></div></div><div className="campaign-tools"><label><Search aria-hidden="true"/><span className="sr-only">캠페인 검색</span><input value={search} onChange={event => setSearch(event.target.value)} placeholder="캠페인 이름으로 검색하세요"/></label><button className="quiet-button" type="button" onClick={() => setCampaignReload(value => value + 1)}><RefreshCw aria-hidden="true"/>목록 새로고침</button></div><div className="campaign-list" role="table" aria-label="Meta 캠페인"><div role="row" className="campaign-head"><span role="columnheader">캠페인</span><span role="columnheader">상태</span><span role="columnheader">목표</span><span role="columnheader">연결</span></div>{campaigns.map(campaign => <label key={campaign.id} role="row" className={selectedCampaign === campaign.id ? "selected" : ""}><span role="cell"><input type="radio" name="campaign" disabled={!experimentId || Boolean(campaign.connected_experiment_id && String(campaign.connected_experiment_id) !== experimentId)} checked={selectedCampaign === campaign.id} onChange={() => { setSelectedCampaign(campaign.id); setConfirmed(false); }}/><strong>{campaign.name} · {campaign.masked_external_id}</strong></span><span role="cell"><span className="mobile-cell-label">상태</span><i className={`state-dot ${campaign.effective_status.toLowerCase()}`} aria-hidden="true"/>{campaign.effective_status || "상태 없음"}</span><span role="cell"><span className="mobile-cell-label">목표</span>{campaign.objective || "—"}</span><span role="cell"><span className="mobile-cell-label">연결</span>{campaign.connected_experiment_id ? "연결됨" : selectedCampaign === campaign.id ? "선택됨" : "연결 안 됨"}</span></label>)}</div>{campaigns.length === 0 && <p className="empty-insight">연결할 캠페인이 없어요. Meta에서 캠페인을 만든 뒤 목록을 갱신해주세요.</p>}{experimentId && campaigns.length > 0 && <div className="campaign-confirm"><label><input type="checkbox" checked={alreadyConnected || confirmed} disabled={alreadyConnected} onChange={event => setConfirmed(event.target.checked)}/><span>{(alreadyConnected || confirmed) && <Check aria-hidden="true"/>}{alreadyConnected ? "현재 실험에 연결된 캠페인이며 모든 광고가 안내된 실험 링크로 이동합니다" : "이 캠페인은 이 제품 전용이며 모든 광고가 안내된 실험 링크로 이동합니다"}</span></label><button className="button small" type="button" onClick={() => void connectCampaign()} disabled={alreadyConnected || !selectedCampaignData || !confirmed || busy}>{alreadyConnected ? "연결 완료" : "캠페인 연결"}</button></div>}</section>}
    </div><aside className="integration-aside"><section><h2>연결 범위</h2><p>아래 범위 내에서만 데이터를 읽어와요.</p><ul><li><Building2 aria-hidden="true"/><span>작업 공간당 하나의 Meta 광고 계정</span></li><li><Database aria-hidden="true"/><span>통화 KRW · 시간대 Asia/Seoul</span></li><li><ShieldCheck aria-hidden="true"/><span>읽기 전용 권한 ads_read</span></li><li><BarChart3 aria-hidden="true"/><span>캠페인 단위 성과 데이터</span></li><li><Clock3 aria-hidden="true"/><span>과거 90일 데이터 수집</span></li></ul><div className="data-path"><Database aria-hidden="true"/><span/><BarChart3 aria-hidden="true"/><p>Meta 광고 계정에서 캠페인 성과만 포투런으로 가져와요.</p></div></section>{status?.status === "connected" && <section className="danger-panel"><h2>위험 영역</h2><div><AlertTriangle aria-hidden="true"/><span><strong>Meta 연결 해제</strong><small>성과 수집이 중단돼요. Meta에서 집행 중인 광고는 계속될 수 있어요. 수집된 데이터는 30일간 보관돼요.</small></span></div><button className="danger-button" type="button" onClick={() => dialog.current?.showModal()}>연결 해제</button></section>}</aside></div>
    <dialog ref={dialog} className="disconnect-dialog" onClose={() => setError("")}><button className="dialog-close" type="button" onClick={() => dialog.current?.close()} aria-label="닫기"><X aria-hidden="true"/></button><AlertTriangle aria-hidden="true"/><h2>Meta 연결을 해제할까요?</h2><p>성과 수집이 중단돼요. Meta에서 집행 중인 광고는 계속될 수 있어요.</p><p>영향받는 실험 {status?.affected_experiments || 0}개 · 과거 보고서는 30일간 보관돼요.</p><div><button className="button secondary" type="button" onClick={() => dialog.current?.close()}>취소</button><button className="danger-button solid" type="button" disabled={busy} onClick={() => void disconnect()}>연결 해제</button></div></dialog>
  </>;
}

function formatTime(value: string | null) { return value ? new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Seoul" }).format(new Date(value)) : "아직 없음"; }
