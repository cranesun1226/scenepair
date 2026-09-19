"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, timestamp } from "@/lib/creator-api";
import { matchingApi, type Business, type BusinessSession, type Campaign, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { RoleEntry } from "./role-entry";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups } from "./app-shell";
import { BusinessOverview } from "./overview";
import { CreatorDiscovery } from "./creator-discovery";
import { CollaborationWorkspace } from "./collaboration-workspace";
import { BusinessRequests } from "./business-requests";
import { CampaignComposerModal, type CampaignDraftPayload } from "./campaign-composer";
import { Badge, ConfirmDialog, FileField, LoadingBlock, LegalNotice } from "./ui";

import { notifyThreadChange, useUrlTab } from "./use-url-tab";
import { PostHogSync } from "./posthog-sync";

export function BusinessApp({ notice, mainSiteUrl, initialSession }: { notice?: string; mainSiteUrl: string; initialSession?: BusinessSession }) {
  const [session, setSession] = useState<BusinessSession | undefined>(initialSession);
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.business, CONSOLE_DEFAULT_TAB);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [email, setEmail] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [composer, setComposer] = useState<{ campaignId?: string; returnTo: "creators" | null } | null>(null);
  const [lastRequestId, setLastRequestId] = useState("");
  const [closing, setClosing] = useState<Campaign>();
  const [lastCampaignId, setLastCampaignId] = useState("");
  const uploadRef = useRef<HTMLFormElement>(null);

  async function reload(signal?: AbortSignal, knownSession?: BusinessSession) {
    const me = knownSession || await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    if (!knownSession) setSession(me);
    if (me.user) {
      const [requests, proposals, alerts] = await Promise.all([
        matchingApi<{ campaigns: Campaign[] }>("business/campaigns/", undefined, undefined, signal),
        matchingApi<{ offers: Offer[] }>("business/offers/", undefined, undefined, signal),
        matchingApi<{ notifications: MatchingNotification[] }>("business/notifications/", undefined, undefined, signal),
      ]);
      if (!signal?.aborted) { setCampaigns(requests.campaigns); setOffers(proposals.offers); setNotifications(alerts.notifications); }
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const fragment = new URLSearchParams(window.location.search).has("verify_email") ? window.location.hash.slice(1) : "";
    const token = fragment || sessionStorage.getItem("porturun_company_proof") || "";
    if (token) { setVerificationToken(token); sessionStorage.setItem("porturun_company_proof", token); window.history.replaceState(null, "", "/?verify_email=1"); }
    void reload(controller.signal, initialSession).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) { setLoading(false); setWorkspaceReady(true); } });
    return () => controller.abort();
  }, [initialSession]);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
    setEmail(session.business.corporate_email || session.business.login_email);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return false;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  async function logout() {
    if (await act("auth/logout/", {}, "")) window.location.assign("/");
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await act("profile/", { name, website, representative }, "기업 정보를 저장했습니다. 정보가 변경되면 다시 인증해 주세요.");
  }

  async function submitComposer(payload: CampaignDraftPayload, submit: boolean): Promise<string> {
    if (!session) return "로그인 상태를 확인해 주세요.";
    const target = composer;
    setBusy(true); setError(""); setSuccess("");
    try {
      const saved = await matchingApi<{ campaign: Campaign }>(`business/campaigns/${target?.campaignId ? `${target.campaignId}/` : ""}save/`, session.csrf_token, { ...payload, submit });
      // 섭외 탭에서 시작한 의뢰는 접수 후 섭외로 복귀해 바로 제안으로 잇는다.
      const backToCreators = target?.returnTo === "creators" && submit;
      const url = new URL(window.location.href);
      if (backToCreators) { url.searchParams.delete("thread"); setLastCampaignId(saved.campaign.id); }
      else { url.searchParams.delete("thread"); url.searchParams.set("request", saved.campaign.id); setLastRequestId(saved.campaign.id); }
      window.history.replaceState(null, "", url); notifyThreadChange();
      await reload(); setComposer(null);
      if (backToCreators) { setTab("creators"); setSuccess("캠페인을 공개했습니다. 제안할 크리에이터를 선택해 주세요."); }
      else { setTab("requests"); setSuccess(submit ? (saved.campaign.mode === "DIRECT" ? "캠페인을 공개했습니다. 지원이 도착하면 검토해 주세요." : "매칭 요청을 접수했습니다. 포투런 상담방에서 진행 안내를 확인하세요.") : "요청 초안을 저장했습니다."); }
      return "";
    } catch (e) { return (e as Error).message; }
    finally { setBusy(false); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi("business/verification/documents/", session.csrf_token, form); await reload(); uploadRef.current?.reset(); setSuccess("자료가 접수되었습니다. 검수 후 결과 또는 보완 요청을 안내드립니다."); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleEmail(enabled: boolean) {
    if (!session) return;
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>("account/email-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, email_enabled: result.email_enabled } });
    } catch (e) { setError((e as Error).message); }
  }

  async function withdraw() {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi("account/withdraw/", session.csrf_token, { confirm: true }); window.location.assign("/"); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function openCompose(campaign?: Campaign, returnTo: "creators" | null = null) {
    const profile = session?.business;
    if (!campaign && profile && (!(profile.name && profile.website && profile.representative) || !profile.verified)) {
      setTab("company");
      setSuccess("의뢰 작성 전에 기업 정보를 저장하고 인증을 완료해 주세요.");
      return;
    }
    setComposer({ campaignId: campaign?.id, returnTo });
    setError(""); setSuccess("");
  }

  function openCampaignRequest(id: string) {
    setError(""); setSuccess("");
    setLastRequestId(id);
    const url = new URL(window.location.href); url.searchParams.set("request", id);
    window.history.pushState(null, "", url);
    setTab("requests");
  }

  function openNotification(target: string) {
    setBellOpen(false); setError(""); setSuccess("");
    if (target.startsWith("campaign:")) { openCampaignRequest(target.slice("campaign:".length)); return; }
    if (target.startsWith("offer:")) {
      const url = new URL(window.location.href); url.searchParams.set("thread", target);
      window.history.pushState(null, "", url);
      notifyThreadChange();
    }
    setTab(target === "profile" ? "company" : target === "settings" ? "settings" : "workspace");
  }

  function openThread(id: string) {
    setError(""); setSuccess("");
    const url = new URL(window.location.href); url.searchParams.set("thread", id);
    window.history.pushState(null, "", url);
    notifyThreadChange();
    setTab("workspace");
  }

  const business = session?.business;
  const needsVerification = !!business && !business.verified;

  const infoForm = (after: string) => <form className="matching-form profile-form" onSubmit={saveBusiness}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label></div><button className="button primary" disabled={busy} type="submit">{after}</button></form>;

  const verification = (business: Business) => <div className="verification-grid"><section className="matching-card"><h3>회사 이메일로 인증</h3><p>기업 사이트와 같은 도메인의 이메일을 사용해 주세요. 해당 주소로 받은 인증 링크를 확인합니다.</p><form className="matching-form" onSubmit={e => { e.preventDefault(); void act("verification/email/", { email }, "인증 메일을 보냈습니다. 요청한 계정으로 로그인한 브라우저에서 링크를 열어주세요."); }}><label>회사 이메일<input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label><button className="button primary" disabled={busy} type="submit">인증 메일 받기</button></form></section><section className="matching-card"><h3>회사 이메일이 없나요?</h3><p>재직증명서, 사업자등록증 또는 기업과 담당자의 관계를 확인할 수 있는 자료를 제출해 주세요. 검수 후 연락드리겠습니다.</p><p className="small-muted">주민등록번호·개인 주소 등 불필요한 개인정보는 가려주세요. PDF·PNG·JPG, 파일당 5MB 이하, 최대 3개. 자료는 운영자만 열람하며 검수 처리 후 30일이 지나면 삭제합니다.</p><form ref={uploadRef} className="matching-form" onSubmit={upload}><div className="matching-label"><span>인증자료 첨부</span><FileField name="document" accept=".pdf,.png,.jpg,.jpeg" required /></div><p className="action-consent">제출하면 기업 인증 검수를 위한 자료 처리에 동의하는 것으로 처리됩니다.</p><LegalNotice /><button className="button quiet" disabled={busy} type="submit">자료 제출·검수 요청</button></form>{business.documents.map(document => <div className="document-row ph-no-capture" key={document.id}><span>{document.filename} · {timestamp(document.uploaded_at)}</span><button className="button quiet" disabled={busy} onClick={() => void act(`verification/documents/${document.id}/delete/`, {}, "자료를 삭제했습니다.")}>삭제</button></div>)}</section></div>;

  if (!session) return <><PostHogSync analyticsId={null} surface="advertiser" role={null} /><SessionLoading error={loading ? undefined : error} label="로그인 상태를 확인하고 있습니다…" homeUrl={mainSiteUrl} /></>;
  return <AppShell homeUrl={mainSiteUrl} wide={!!session.user && tab === "workspace"} alert={error} status={success} chrome={session.user ? {
    role: "business", userName: session.user.name, identityName: business?.name || undefined, notifications, unread: notifications.filter(item => !item.read_at).length, busy, bellOpen,
    onBellOpenChange: setBellOpen,
    onReadNotification: async id => { await act(`notifications/${id}/read/`, {}, ""); },
    onOpenNotification: item => openNotification(item.target),
    onLogout: () => { void logout(); },
    navigation: { value: tab, onChange: key => { setTab(key); setError(""); setSuccess(""); } },
  } : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="advertiser" role={session.user ? "business" : null} />
    {!session.user ? <RoleEntry csrf={session.csrf_token} configured={session.oauth_configured} business /> : loading ? <LoadingBlock tall label="대시보드를 불러오고 있습니다…" /> : <>
      {verificationToken ? <section className="setup-notice"><p>요청한 회사 이메일의 인증 링크를 확인합니다.</p><button className="button primary" disabled={busy} onClick={async () => { const ok = await act("verification/email/confirm/", { token: verificationToken }, "회사 이메일 확인이 완료되었습니다."); if (ok) { setVerificationToken(""); sessionStorage.removeItem("porturun_company_proof"); window.history.replaceState(null, "", "/"); openCompose(); } }}>회사 이메일 인증 완료하기</button></section> : null}
      {tab === "overview" ? <BusinessOverview campaigns={campaigns} offers={offers} unread={notifications.filter(item => !item.read_at).length} verified={!!business?.verified} onWorkspace={() => setTab("workspace")} onOpenThread={openThread} onOpenCampaign={openCampaignRequest} onCompose={() => openCompose()} onDiscover={() => setTab("creators")} onRequests={() => setTab("requests")} onCompany={() => setTab("company")} onOpenAlerts={() => setBellOpen(true)} /> : null}
      {tab === "workspace" ? (!workspaceReady && !offers.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <CollaborationWorkspace side="business" offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => openCompose()} onProfile={() => setTab("company")} onDiscover={() => setTab("creators")} />) : null}
      {tab === "requests" ? <BusinessRequests campaigns={campaigns} offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => openCompose()} onEdit={openCompose} onClose={setClosing} onPublish={(campaign, publish) => void act(`campaigns/${campaign.id}/publish/`, { publish }, publish ? "캠페인을 공개했습니다." : "캠페인을 비공개로 전환했습니다.")} onOpenThread={openThread} highlightRequestId={lastRequestId} /> : null}
      {tab === "creators" ? <CreatorDiscovery campaigns={campaigns} csrf={session.csrf_token} onChanged={reload} onOpenThread={openThread} onNew={() => openCompose(undefined, "creators")} highlightCampaignId={lastCampaignId} /> : null}
      {tab === "company" && business ? <div className="settings-groups">
        <div className="page-header"><div><h2>기업</h2></div><div className="page-header-actions"><Badge tone={business.verified ? "success" : "warn"}>{business.status_label}</Badge></div></div>
        <section className="report-section settings">
          <p className="section-description">인증은 거래 이행이나 지급 능력을 보증하지 않습니다. 기업 정보가 변경되면 인증을 다시 진행합니다.</p>
          {business.review_note ? <p className="small-muted">{business.review_note}</p> : null}
          {infoForm("기업 저장")}
          {needsVerification ? verification(business) : <LegalNotice />}
        </section>
      </div> : null}
      {tab === "settings" ? <SettingsGroups side="business" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => { void logout(); }} onWithdraw={() => void withdraw()} /> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
      {composer ? <CampaignComposerModal campaign={composer.campaignId ? campaigns.find(campaign => campaign.id === composer.campaignId) : undefined} verified={!!business?.verified} busy={busy} onSubmit={submitComposer} onClose={() => setComposer(null)} /> : null}
    </>}
  </AppShell>;
}
