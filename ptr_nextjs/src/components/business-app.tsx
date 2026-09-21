"use client";

import { useEffect, useState, type FormEvent } from "react";
import { isLoginRequired, message } from "@/lib/creator-api";
import { matchingApi, type BusinessSession, type Campaign, type MatchingNotification, type NotificationPage, type Offer } from "@/lib/matching-api";
import { needsBusinessVerification } from "@/lib/session-transfer";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { AdvertiserWaitlistGate, type WaitlistProfile } from "./advertiser-gate";
import { useWorkspaceRefresh } from "./use-workspace-refresh";
import { RoleEntry } from "./role-entry";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups, useBfcacheReload, useConsumeNotice } from "./app-shell";
import { CreatorDiscovery } from "./creator-discovery";
import { ChatMain, ChatPanelList, useThreadId } from "./collaboration-workspace";
import { BusinessRequests } from "./business-requests";
import { CampaignComposerModal, type CampaignDraftPayload } from "./campaign-composer";
import { Badge, ConfirmDialog, LoadingBlock, LegalNotice, SectionHeader, Tabs, TabPanel } from "./ui";

import { notifyThreadChange, pushUrlOnce, useUrlTab } from "./use-url-tab";
import { PostHogSync } from "./posthog-sync";
import { pruneSelectionsForTab } from "@/lib/console-nav";

export function BusinessApp({ notice, initialSession }: { notice?: string; initialSession?: BusinessSession }) {
  const [session, setSession] = useState<BusinessSession | undefined>(initialSession);
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.business, CONSOLE_DEFAULT_TAB.business, { pruneSelections: "business" });
  const [companySub, setCompanySub] = useUrlTab("companyTab", ["info", "requests"], "info");
  /** 레거시 ?tab=requests는 기업 탭의 "내 의뢰" 서브뷰로 정규화한다. */
  const displayTab = tab === "requests" ? "company" : tab;
  const companyView = tab === "requests" ? "requests" : companySub;
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [notificationsHasMore, setNotificationsHasMore] = useState(false);
  const [notificationsLoadingMore, setNotificationsLoadingMore] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [bellOpen, setBellOpen] = useState(false);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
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
    const me = knownSession || await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    if (!knownSession) setSession(me);
    // 미승인 세션의 콘솔 API는 403이므로 대기 퍼널에서는 조회하지 않는다.
    if (me.user && me.business && me.business.verified) {
      await loadWorkspace(signal);
    }
  }

  async function loadWorkspace(signal?: AbortSignal) {
      const [requests, proposals, alerts] = await Promise.all([
        matchingApi<{ campaigns: Campaign[] }>("business/campaigns/", undefined, undefined, signal),
        matchingApi<{ offers: Offer[] }>("business/offers/", undefined, undefined, signal),
        matchingApi<NotificationPage>("business/notifications/", undefined, undefined, signal),
      ]);
      if (!signal?.aborted) { setCampaigns(requests.campaigns); setOffers(proposals.offers); setNotifications(alerts.notifications); setNotificationsHasMore(alerts.has_more); setUnreadCount(alerts.unread_count); }
  }

  useWorkspaceRefresh(workspaceReady && !!session?.business?.verified && !busy && !bellOpen, loadWorkspace);

  useEffect(() => {
    const controller = new AbortController();
    void reload(controller.signal, initialSession).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) { setLoading(false); setWorkspaceReady(true); } });
    return () => controller.abort();
  }, [initialSession]);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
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

  async function loadMoreNotifications() {
    const last = notifications[notifications.length - 1];
    if (!last || notificationsLoadingMore) return;
    setNotificationsLoadingMore(true); setError("");
    try {
      const page = await matchingApi<NotificationPage>(`business/notifications/?before=${last.id}`);
      setNotifications(previous => [...previous, ...page.notifications.filter(item => !previous.some(known => known.id === item.id))]);
      setNotificationsHasMore(page.has_more);
      setUnreadCount(page.unread_count);
    } catch (e) { setError((e as Error).message); }
    finally { setNotificationsLoadingMore(false); }
  }

  async function logout() {
    if (await act("auth/logout/", {}, "")) window.location.assign("/");
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await act("profile/", { name, website, representative, contact_phone: contactPhone, contact_email: contactEmail }, "기업 정보를 저장했습니다.");
  }

  async function submitWaitlist(profile: WaitlistProfile) {
    return await act("waitlist/", profile, "상담 신청이 접수되었습니다. 운영진이 담당자 연락처로 연락드립니다.");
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
    try { await matchingApi("account/withdraw/", session.csrf_token, { confirm: true }); window.location.assign("/"); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function logoutEverywhere() {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi("account/logout-everywhere/", session.csrf_token, {}); window.location.assign("/"); }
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

  function openCampaignRequest(id: string) {
    setError(""); setSuccess("");
    setLastRequestId(id);
    const url = new URL(window.location.href);
    url.searchParams.set("request", id); url.searchParams.set("tab", "company"); url.searchParams.set("companyTab", "requests");
    pruneSelectionsForTab(url, "business", "company");
    pushUrlOnce(url);
    setTab("company"); setCompanySub("requests");
  }

  function openNotification(target: string) {
    setBellOpen(false); setError(""); setSuccess("");
    if (target.startsWith("campaign:")) { openCampaignRequest(target.slice("campaign:".length)); return; }
    const url = new URL(window.location.href);
    const nextTab = target === "profile" ? "company" : target === "settings" ? "settings" : "workspace";
    if (target.startsWith("offer:")) url.searchParams.set("thread", target);
    if (target === "profile") url.searchParams.set("companyTab", "info");
    url.searchParams.set("tab", nextTab);
    pruneSelectionsForTab(url, "business", nextTab);
    pushUrlOnce(url);
    if (target.startsWith("offer:")) notifyThreadChange();
    if (target === "profile") setCompanySub("info");
    setTab(nextTab);
  }

  const threadId = useThreadId();

  function openThread(id: string) {
    setError(""); setSuccess("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = url.searchParams.get("tab") === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id); url.searchParams.set("tab", "workspace");
    pruneSelectionsForTab(url, "business", "workspace");
    if (roomSwitch) window.history.replaceState(null, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  const business = session?.business;
  const gated = session ? needsBusinessVerification(session) : false;

  const infoForm = (after: string) => <form className="matching-form profile-form" onSubmit={saveBusiness}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} disabled={busy} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} disabled={busy} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} disabled={busy} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label><label>담당자 전화번호<input required inputMode="tel" maxLength={16} value={contactPhone} disabled={busy} onChange={e => setContactPhone(e.target.value)} placeholder="010-1234-5678" /></label><label>담당자 이메일<input type="email" required maxLength={254} value={contactEmail} disabled={busy} onChange={e => setContactEmail(e.target.value)} /></label></div><div className="form-actions"><button className="button primary" disabled={busy} type="submit">{after}</button></div></form>;


  if (!session) return <><PostHogSync analyticsId={null} surface="advertiser" role={null} /><SessionLoading error={loading ? undefined : error} label="로그인 상태를 확인하고 있습니다…" /></>;
  return <AppShell wide={!!session.user && displayTab === "workspace"} alert={error} status={success} chrome={session.user && !gated ? {
    role: "business", userName: session.user.name, identityName: business?.name || undefined, notifications, unread: unreadCount, notificationsHasMore, notificationsLoadingMore, onLoadMoreNotifications: () => void loadMoreNotifications(), busy, bellOpen,
    onBellOpenChange: setBellOpen,
    onReadNotification: async id => { await act(`notifications/${id}/read/`, {}, ""); },
    onOpenNotification: item => openNotification(item.target),
    onLogout: () => { void logout(); },
    navigation: { value: displayTab, onChange: key => { setTab(key); setError(""); setSuccess(""); } },
  } : undefined} panel={workspaceReady ? <ChatPanelList side="business" offers={offers} currentId={threadId} onOpenThread={openThread} /> : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="advertiser" role={session.user ? "business" : null} />
    {!session.user ? <RoleEntry csrf={session.csrf_token} configured={session.oauth_configured} business /> : loading ? <LoadingBlock tall label="콘솔을 불러오고 있습니다…" /> : gated && business ? <AdvertiserWaitlistGate key={business.status} business={business} csrf={session.csrf_token} busy={busy} onSubmit={submitWaitlist} onLogout={() => { void logout(); }} /> : <>
      {displayTab === "workspace" ? (!workspaceReady && !offers.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <ChatMain side="business" offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => { setTab("company"); setCompanySub("requests"); openCompose(); }} onProfile={() => { setTab("company"); setCompanySub("info"); }} onDiscover={() => setTab("creators")} />) : null}
      {displayTab === "creators" ? <CreatorDiscovery campaigns={campaigns} csrf={session.csrf_token} onChanged={reload} onOpenThread={openThread} /> : null}
      {displayTab === "company" && business ? <>
        <div className="channel-navigation">
          <Tabs variant="pill" label="기업 메뉴" value={companyView} onChange={setCompanySub} items={[{ key: "info", label: "기업 정보" }, { key: "requests", label: "내 의뢰" }]} />
          <Badge tone="success">{business.status_label}</Badge>
        </div>
        <TabPanel label="기업 메뉴" value={companyView}>
          {companyView === "info" ? <div className="settings-groups">
            <section className="report-section settings">
              <SectionHeader title="기업 정보" description="승인은 거래 이행이나 지급 능력을 보증하지 않습니다." />
              {infoForm("기업 저장")}
              <LegalNotice />
            </section>
          </div> : null}
          {companyView === "requests" ? <BusinessRequests campaigns={campaigns} offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => openCompose()} onEdit={openCompose} onClose={setClosing} onPublish={(campaign, publish) => void act(`campaigns/${campaign.id}/publish/`, { publish }, publish ? "캠페인을 공개했습니다." : "캠페인을 비공개로 전환했습니다.")} onOpenThread={openThread} highlightRequestId={lastRequestId} /> : null}
        </TabPanel>
      </> : null}
      {displayTab === "settings" ? <SettingsGroups side="business" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => { void logout(); }} onLogoutEverywhere={() => void logoutEverywhere()} onWithdraw={() => void withdraw()} /> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
      {composer ? (() => {
        const editing = composer.campaignId ? campaigns.find(campaign => campaign.id === composer.campaignId) : undefined;
        return <CampaignComposerModal campaign={editing} busy={busy} onSubmit={submitComposer} onClose={() => setComposer(null)} saveOnly={editing?.origin === "PITCH"} />;
      })() : null}
    </>}
  </AppShell>;
}
