"use client";

import { useEffect, useState, type FormEvent } from "react";
import { isLoginRequired, message } from "@/lib/creator-api";
import { matchingApi, type BusinessSession, type Campaign, type Offer, type Inquiry } from "@/lib/matching-api";
import { needsBusinessVerification } from "@/lib/session-transfer";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { safeExternalUrl } from "@/lib/external-links";
import { AdvertiserWaitlistGate, AdvertiserWelcome, type WaitlistProfile } from "./advertiser-gate";
import { useWorkspaceRefresh } from "./use-workspace-refresh";
import { BusinessEntry } from "./business-entry";
import { BusinessLogoEditor } from "./business-logo-editor";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups, useBfcacheReload, useConsumeNotice } from "./app-shell";
import dynamic from "next/dynamic";
import { ChatMain, ChatPanelList, useChatWorkspace, useThreadId } from "./collaboration-workspace";
// 기본 탭이 아닌 무거운 패널·모달은 별도 청크로 나눠 초기 JS를 줄인다.
const CreatorChannelList = dynamic(() => import("./creator-channel-list").then(module => module.CreatorChannelList), { loading: () => <LoadingBlock label="탐색을 불러오고 있습니다…" /> });
const BusinessRequests = dynamic(() => import("./business-requests").then(module => module.BusinessRequests), { loading: () => <LoadingBlock label="내 의뢰를 불러오고 있습니다…" /> });
const CampaignComposerModal = dynamic(() => import("./campaign-composer").then(module => module.CampaignComposerModal));
import type { CampaignDraftPayload } from "./campaign-composer";
import { Badge, ConfirmDialog, LoadingBlock, LegalNotice, SectionHeader, Tabs, TabPanel } from "./ui";

import { notifyThreadChange, pushUrlOnce, useUrlTab } from "./use-url-tab";
import { PostHogSync } from "./posthog-sync";
import { pruneSelectionsForTab } from "@/lib/console-nav";

export function BusinessApp({ notice, initialSession, mainHomeUrl }: { notice?: string; initialSession?: BusinessSession; mainHomeUrl: string }) {
  const [session, setSession] = useState<BusinessSession | undefined>(initialSession);
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.business, CONSOLE_DEFAULT_TAB.business, { pruneSelections: "business" });
  const [companySub, setCompanySub] = useUrlTab("companyTab", ["info", "requests"], "info");
  /** 레거시 ?tab=requests는 광고주 탭의 "내 의뢰" 서브뷰로 정규화한다. */
  const displayTab = tab === "requests" ? "company" : tab;
  const companyView = tab === "requests" ? "requests" : companySub;
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [inquiries, setInquiries] = useState<Inquiry[]>([]);
  const [error, setError] = useState(notice && notice !== "EMAIL_VERIFIED" ? message(notice) : "");
  const [success, setSuccess] = useState(notice === "EMAIL_VERIFIED" ? "이메일 확인을 완료했습니다. 로그인하면 신청한 단계로 이어집니다." : "");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [composer, setComposer] = useState<{ campaignId?: string } | null>(null);
  const [lastRequestId, setLastRequestId] = useState("");
  const [closing, setClosing] = useState<Campaign>();
  useBfcacheReload();
  useConsumeNotice(notice);

  async function reload(signal?: AbortSignal, knownSession?: BusinessSession) {
    // 승인된 세션은 내 정보와 작업 목록을 병렬로 읽어 왕복을 줄인다.
    // 미승인 세션의 콘솔 API는 403이므로 대기 퍼널에서는 미리 조회하지 않는다.
    const speculative = (knownSession ?? session)?.business?.verified;
    const workspaceTask = speculative ? loadWorkspace(signal).then(
      () => ({ ok: true as const }),
      (error: unknown) => ({ ok: false as const, error }),
    ) : null;
    const me = knownSession || await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    if (me.business?.status !== session?.business?.status) { setError(""); setSuccess(""); }
    if (!knownSession) setSession(me);
    if (me.user && me.business && me.business.verified) {
      if (workspaceTask) {
        const settled = await workspaceTask;
        if (!settled.ok) throw settled.error;
      } else {
        await loadWorkspace(signal);
      }
    }
  }

  async function loadWorkspace(signal?: AbortSignal) {
      const [requests, proposals, conversations] = await Promise.all([
        matchingApi<{ campaigns: Campaign[] }>("business/campaigns/", undefined, undefined, signal),
        matchingApi<{ offers: Offer[] }>("business/offers/", undefined, undefined, signal),
        matchingApi<{ inquiries: Inquiry[] }>("business/inquiries/", undefined, undefined, signal),
      ]);
      if (!signal?.aborted) { setCampaigns(requests.campaigns); setOffers(proposals.offers); setInquiries(conversations.inquiries); }
  }

  useWorkspaceRefresh(workspaceReady && !!session?.business?.verified && !busy, loadWorkspace);

  useEffect(() => {
    const controller = new AbortController();
    void reload(controller.signal, initialSession).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) { setLoading(false); setWorkspaceReady(true); } });
    return () => controller.abort();
  }, [initialSession]);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.pending_website || session.business.website); setRepresentative(session.business.representative);
    setContactPhone(session.business.contact_phone); setContactEmail(session.business.contact_email);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return false;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); return true; }
    catch (e) {
      // 세션이 이미 끝난 상태의 로그아웃은 성공으로 보고 홈으로 이동한다.
      if (isLoginRequired(e)) { window.location.assign("/"); return false; }
      setError((e as Error).message); return false;
    }
    finally { setBusy(false); }
  }

  async function logout() {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ unstamp_url: string }>("business/auth/logout/", session.csrf_token, {});
      window.location.assign(result.unstamp_url);
    } catch (e) {
      // 세션이 이미 끝난 상태의 로그아웃은 성공으로 보고 홈으로 이동한다.
      if (isLoginRequired(e)) { window.location.assign("/"); return; }
      setError((e as Error).message);
    } finally { setBusy(false); }
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const websiteChanged = !!session?.business?.verified && website.trim() !== session.business.website;
    await act("profile/", { name, website, representative, contact_phone: contactPhone, contact_email: contactEmail }, websiteChanged ? "광고주 정보를 저장했습니다. 새 사이트 주소는 운영진 확인 후 탐색 목록에 반영됩니다." : "광고주 정보를 저장했습니다.");
  }

  async function submitWaitlist(profile: WaitlistProfile) {
    return await act("waitlist/", profile, "신청 정보를 저장했습니다. 등록한 담당자 번호로 운영진이 연락드립니다.");
  }

  async function submitComposer(payload: CampaignDraftPayload, submit: boolean): Promise<string> {
    if (!session) return "로그인 상태를 확인해 주세요.";
    const target = composer;
    setBusy(true); setError(""); setSuccess("");
    try {
      const saved = await matchingApi<{ campaign: Campaign }>(`business/campaigns/${target?.campaignId ? `${target.campaignId}/` : ""}save/`, session.csrf_token, { ...payload, submit });
      const url = new URL(window.location.href);
      url.searchParams.delete("thread"); url.searchParams.set("request", saved.campaign.id); url.searchParams.set("companyTab", "requests"); setLastRequestId(saved.campaign.id);
      window.history.replaceState(null, "", url); notifyThreadChange();
      await reload(); setComposer(null);
      if (saved.campaign.origin === "PITCH") { setTab("company"); setCompanySub("requests"); setSuccess("역제안 조건을 저장했습니다."); }
      else { setTab("company"); setCompanySub("requests"); setSuccess(submit ? (saved.campaign.mode === "DIRECT" ? "캠페인을 공개했습니다. 지원이 도착하면 검토해 주세요." : "매칭 요청을 접수했습니다. 포투런 상담방에서 진행 안내를 확인하세요.") : "요청 초안을 저장했습니다."); }
      return "";
    } catch (e) { return (e as Error).message; }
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
    try { const result = await matchingApi<{ unstamp_url: string }>("account/withdraw/", session.csrf_token, { confirm: true }); window.location.assign(result.unstamp_url); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function logoutEverywhere() {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { const result = await matchingApi<{ unstamp_url: string }>("account/logout-everywhere/", session.csrf_token, {}); window.location.assign(result.unstamp_url); }
    catch (e) {
      if (isLoginRequired(e)) { window.location.assign("/"); return; }
      setError((e as Error).message);
    }
    finally { setBusy(false); }
  }

  function openCompose(campaign?: Campaign) {
    setComposer({ campaignId: campaign?.id });
    setError(""); setSuccess("");
  }

  const threadId = useThreadId();
  const chatWorkspace = useChatWorkspace("business", offers, workspaceReady && session?.user && session.business?.verified ? session.csrf_token : "", campaigns, inquiries);

  function selectNavigation(key: string) {
    if (key === "workspace" && displayTab === "workspace") {
      const url = new URL(window.location.href);
      url.searchParams.delete("thread"); url.searchParams.delete("chatView");
      window.history.replaceState(null, "", url);
      notifyThreadChange();
    }
    setTab(key); setError(""); setSuccess("");
  }

  function openThread(id: string) {
    setError(""); setSuccess("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = url.searchParams.get("tab") === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id); url.searchParams.set("tab", "workspace");
    pruneSelectionsForTab(url, "business", "workspace");
    if (roomSwitch) window.history.replaceState(window.history.state, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  const business = session?.business;
  const businessWebsite = safeExternalUrl(business?.website);
  const gated = session ? needsBusinessVerification(session) : false;
  const welcoming = Boolean(session?.user && business?.verified && business.needs_onboarding);

  async function start(compose: boolean) {
    if (!session || busy) return;
    const ok = await act("onboarding/complete/", {}, "");
    if (!ok) return;
    if (compose) { setTab("company"); setCompanySub("requests"); openCompose(); }
    else setTab("creators");
  }

  const infoForm = (after: string) => <form className="matching-form profile-form" onSubmit={saveBusiness}><div className="form-grid"><label>광고주명<input required maxLength={120} value={name} disabled={busy} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} disabled={busy} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">광고주 사이트 URL<input type="url" required value={website} disabled={busy} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label>{business?.pending_website ? <p className="small-muted full-width">현재 공개 주소: {business.website}<br />변경 검토 중: {business.pending_website}</p> : null}{business?.verified && !business.pending_website ? <p className="small-muted full-width">사이트 주소를 변경하면 운영진 확인 후 탐색 목록에 반영됩니다.</p> : null}<label>담당자 전화번호<input required inputMode="tel" maxLength={16} value={contactPhone} disabled={busy} onChange={e => setContactPhone(e.target.value)} placeholder="010-1234-5678" /></label><label>담당자 이메일<input type="email" required maxLength={254} value={contactEmail} disabled={busy} onChange={e => setContactEmail(e.target.value)} /></label></div><div className="form-actions"><button className="button primary" disabled={busy} type="submit">{after}</button></div></form>;


  if (!session) return <><PostHogSync analyticsId={null} surface="advertiser" role={null} /><SessionLoading error={loading ? undefined : error} label="로그인 상태를 확인하고 있습니다…" /></>;
  return <AppShell mobileHeader={displayTab === "workspace" && threadId ? false : undefined} mainHomeUrl={mainHomeUrl} alert={error} status={success} chrome={session.user && !gated && !welcoming ? {
    role: "business", userName: session.user.name, identityName: business?.name || undefined, busy,
    onLogout: () => { void logout(); },
    navigation: { value: displayTab, onChange: selectNavigation },
  } : undefined} panel={workspaceReady ? <ChatPanelList workspace={chatWorkspace} currentId={threadId} onOpenThread={openThread} /> : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="advertiser" role={session.user ? "business" : null} />
    {!session.user ? <BusinessEntry csrf={session.csrf_token} enrollment={session.pending_enrollment} notice={notice} /> : loading ? <LoadingBlock tall label="콘솔을 불러오고 있습니다…" /> : gated && business ? <AdvertiserWaitlistGate key={business.status} business={business} csrf={session.csrf_token} busy={busy} onSubmit={submitWaitlist} onRefresh={reload} onLogout={() => { void logout(); }} /> : welcoming && business ? <AdvertiserWelcome business={business} busy={busy} onStart={compose => void start(compose)} onLogout={() => void logout()} /> : <>
      {displayTab === "workspace" ? (!workspaceReady && !offers.length && !campaigns.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <ChatMain side="business" workspace={chatWorkspace} csrf={session.csrf_token} onChanged={reload} onOpenThread={openThread} onNew={() => { setTab("company"); setCompanySub("requests"); openCompose(); }} onProfile={() => { setTab("company"); setCompanySub("info"); }} onDiscover={() => setTab("creators")} onOpenRequest={(id, action) => { setLastRequestId(id); setTab("company"); setCompanySub("requests"); const campaign = campaigns.find(item => item.id === id); if (action && campaign?.status === "NEEDS_INFO") openCompose(campaign); }} />) : null}
      {displayTab === "creators" ? <CreatorChannelList campaigns={campaigns} csrf={session.csrf_token} onChanged={reload} onOpenThread={openThread} /> : null}
      {displayTab === "company" && business ? <div className="business-channel-view">
        <section className="channel-summary business-summary">
          <div><h2>{business.name}</h2><p className="channel-meta"><Badge tone="success">{business.status_label}</Badge></p></div>
          {businessWebsite ? <a className="button quiet" href={businessWebsite} target="_blank" rel="noopener noreferrer">광고주 사이트 열기 ↗</a> : null}
        </section>
        <div className="channel-navigation">
          <Tabs label="광고주 메뉴" value={companyView} onChange={setCompanySub} items={[{ key: "info", label: "광고주 정보" }, { key: "requests", label: "내 의뢰" }]} />
        </div>
        <TabPanel label="광고주 메뉴" value={companyView}>
          {companyView === "info" ? <div className="settings-groups">
            <section className="report-section settings">
              <SectionHeader title="기본 정보" />
              <BusinessLogoEditor business={business} csrf={session.csrf_token} onChanged={reload} />
              <p className="small-muted business-verification-note">승인은 거래 이행이나 지급 능력을 보증하지 않습니다.</p>
              {infoForm("광고주 저장")}
              <LegalNotice />
            </section>
          </div> : null}
          {companyView === "requests" ? <BusinessRequests campaigns={campaigns} offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => openCompose()} onEdit={openCompose} onClose={setClosing} onPublish={(campaign, publish) => void act(`campaigns/${campaign.id}/publish/`, { publish }, publish ? "캠페인을 공개했습니다." : "캠페인을 비공개로 전환했습니다.")} onOpenThread={openThread} highlightRequestId={lastRequestId} /> : null}
        </TabPanel>
      </div> : null}
      {displayTab === "settings" ? <SettingsGroups side="business" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => { void logout(); }} onLogoutEverywhere={() => void logoutEverywhere()} onWithdraw={() => void withdraw()} /> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
      {composer ? (() => {
        const editing = composer.campaignId ? campaigns.find(campaign => campaign.id === composer.campaignId) : undefined;
        return <CampaignComposerModal campaign={editing} busy={busy} onSubmit={submitComposer} onClose={() => setComposer(null)} saveOnly={editing?.origin === "PITCH"} />;
      })() : null}
    </>}
  </AppShell>;
}
