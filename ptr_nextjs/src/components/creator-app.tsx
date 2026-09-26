"use client";

import { useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { api, channelTitle, dateLabel, identityChannel, isLoginRequired, message, needsCreatorVerification, number, type Channel, type CreatorSession, type Dashboard, type Video } from "@/lib/creator-api";
import { matchingApi, type Offer, type Inquiry } from "@/lib/matching-api";
import { AudienceReports } from "./creator-reports";
import { PerformanceReports } from "./creator-channel-performance";
import { PublicVideos } from "./creator-channel-videos";
import { CreatorOnboarding } from "./creator-onboarding";
// 기본 탭이 아닌 무거운 패널은 별도 청크로 나눠 초기 JS를 줄인다.
const CompanyList = dynamic(() => import("./company-list").then(module => module.CompanyList), { loading: () => <LoadingBlock label="탐색을 불러오고 있습니다…" /> });
const CreatorMatching = dynamic(() => import("./creator-matching").then(module => module.CreatorMatching), { loading: () => <LoadingBlock label="협업 조건을 불러오고 있습니다…" /> });
import { EnrollmentLayout } from "./enrollment-layout";
import { ChatMain, ChatPanelList, useChatWorkspace, useThreadId } from "./collaboration-workspace";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { needsMatchingOnboarding, onboardingChannelId } from "@/lib/creator-onboarding";
import { parseCreatorPeriod, readCreatorChannel } from "@/lib/creator-preferences";
import { CreatorVerificationGate } from "./creator-gate";
import { guardNavigation } from "./use-unsaved-changes";
import { useWorkspaceRefresh } from "./use-workspace-refresh";
import { RoleEntry } from "./role-entry";
import { OAuthForm } from "./youtube-connect";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups, useBfcacheReload, useConsumeNotice } from "./app-shell";
import { ConfirmDialog, EmptyState, LoadingBlock, Modal, Segmented, Select, Tabs, TabPanel } from "./ui";

import { notifyThreadChange, pushUrlOnce, useUrlTab } from "./use-url-tab";
import { IdentityAvatar } from "./identity-avatar";
import { PostHogSync } from "./posthog-sync";
import { pruneSelectionsForTab } from "@/lib/console-nav";
import { channelEvent, type ChannelEventProperties } from "@/lib/channel-analytics";

type Session = CreatorSession;
type SyncStatus = { status: string; error_code: string; next_manual_sync_at?: string | null; next_auto_sync_at?: string | null };
type ChannelSection = ChannelEventProperties["channel_section_viewed"]["section"];

function analyticsChannelSection(next: string): ChannelSection | null {
  switch (next) {
    case "overview": return "performance";
    case "profile": return "collaboration";
    case "audience":
    case "manage":
    case "videos": return next;
    default: return null;
  }
}

export function CreatorApp({ notice, connecting = false, initialSession, mainHomeUrl }: { notice?: string; connecting?: boolean; initialSession?: Session; mainHomeUrl: string }) {
  const [session, setSession] = useState<Session | undefined>(initialSession);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selected, setSelected] = useState("");
  const [period, setPeriod] = useState(() => {
    if (typeof window === "undefined") return 28;
    return parseCreatorPeriod(new URLSearchParams(window.location.search).get("period"));
  });
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.creator, CONSOLE_DEFAULT_TAB.creator, { pruneSelections: "creator" });
  const [sub, setSub, replaceSub] = useUrlTab("channelTab", ["profile", "overview", "audience", "videos", "manage"], "overview", { preserveScroll: true });
  const detailReturn = useRef("overview");
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [videos, setVideos] = useState<Video[]>([]);
  const [videosHasMore, setVideosHasMore] = useState(false);
  const [videosLoadingMore, setVideosLoadingMore] = useState(false);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [inquiries, setInquiries] = useState<Inquiry[]>([]);
  const [sync, setSync] = useState<SyncStatus>({ status: "IDLE", error_code: "" });
  const [pending, setPending] = useState<{ youtube_id: string; title: string; thumbnail?: string }[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [busy, setBusy] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ready, setReady] = useState(false);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [confirming, setConfirming] = useState<{ type: "disconnect" | "delete"; id: string } | null>(null);
  useBfcacheReload();
  useConsumeNotice(notice);

  async function loadWorkspace(signal?: AbortSignal) {
    const [proposals, conversations] = await Promise.all([matchingApi<{ offers: Offer[] }>("matching/offers/", undefined, undefined, signal), matchingApi<{ inquiries: Inquiry[] }>("matching/inquiries/", undefined, undefined, signal)]);
    if (!signal?.aborted) { setOffers(proposals.offers); setInquiries(conversations.inquiries); }
  }

  useWorkspaceRefresh(workspaceReady && !!session?.verified && !busy, loadWorkspace);

  async function loadMoreVideos() {
    const last = videos[videos.length - 1];
    if (!last || !videosHasMore || videosLoadingMore) return;
    setVideosLoadingMore(true); setError("");
    try {
      const page = await api<{ videos: Video[]; has_more: boolean }>(`channels/${selected}/videos/?before=${encodeURIComponent(last.youtube_id)}`);
      setVideos(previous => [...previous, ...page.videos.filter(item => !previous.some(known => known.youtube_id === item.youtube_id))]);
      setVideosHasMore(page.has_more);
    } catch (e) { setError((e as Error).message); }
    finally { setVideosLoadingMore(false); }
  }

  useEffect(() => {
    const controller = new AbortController();
    async function initialize() {
      try {
        const me = initialSession || await api<Session>("auth/me/", undefined, undefined, controller.signal);
        if (!initialSession) setSession(me);
        if (me.user) {
          await Promise.all([
            api<{ channels: Channel[] }>("channels/", undefined, undefined, controller.signal).then(list => {
              if (!controller.signal.aborted) {
                setChannels(list.channels);
                setSelected(readCreatorChannel(new URLSearchParams(window.location.search), list.channels));
              }
            }),
            // 미인증 세션의 협업 API는 403이므로 인증 퍼널에서는 조회하지 않는다.
            me.verified ? loadWorkspace(controller.signal).catch(err => {
              if (!controller.signal.aborted) setError(message((err as Error).message));
            }).finally(() => { if (!controller.signal.aborted) setWorkspaceReady(true); }) : Promise.resolve(),
            connecting ? api<{ channels: typeof pending }>("channels/connection/", undefined, undefined, controller.signal).then(connection => {
              if (!controller.signal.aborted) { setPending(connection.channels); setChecked(connection.channels.map(c => c.youtube_id)); }
            }) : Promise.resolve(),
          ]);
        }
      } catch (err) { if (!controller.signal.aborted) setError(message((err as Error).message)); }
      finally { if (!controller.signal.aborted) setReady(true); }
    }
    void initialize();
    return () => controller.abort();
  }, [connecting, initialSession]);

  // 브라우저 뒤로·앞으로 이동으로 복원된 선호를 UI에도 반영한다.
  useEffect(() => {
    function syncPreferencesFromUrl() {
      const search = new URLSearchParams(window.location.search);
      setPeriod(parseCreatorPeriod(search.get("period")));
      if (channels.length) setSelected(readCreatorChannel(search, channels));
    }
    window.addEventListener("popstate", syncPreferencesFromUrl);
    return () => window.removeEventListener("popstate", syncPreferencesFromUrl);
  }, [channels]);

  // 선택 채널·분석 기간을 URL에 둔다. 선호라 탭을 옮겨도 유지한다.
  // 채널 목록이 오기 전에는 쓰지 않는다. 빈 선택으로 URL을 지워버린다.
  useEffect(() => {
    if (!channels.length) return;
    const url = new URL(window.location.href);
    const nextChannel = selected || null;
    const nextPeriod = period === 28 ? null : String(period);
    if ((url.searchParams.get("channel") || null) === nextChannel && (url.searchParams.get("period") || null) === nextPeriod) return;
    if (nextChannel) url.searchParams.set("channel", nextChannel);
    else url.searchParams.delete("channel");
    if (nextPeriod) url.searchParams.set("period", nextPeriod);
    else url.searchParams.delete("period");
    window.history.replaceState(null, "", url);
  }, [selected, period, channels.length]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel") return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    setDashboard(undefined); setLoading(true);
    async function load() {
      try {
        const [data, status] = await Promise.all([
          api<Dashboard>(`channels/${selected}/dashboard/?period=${period}`, undefined, undefined, controller.signal),
          api<SyncStatus>(`channels/${selected}/sync/status/`, undefined, undefined, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setDashboard(data); setSync(status); setLoading(false);
        setChannels(previous => previous.map(c => c.id === data.channel.id ? data.channel : c));
        if (["PENDING", "RUNNING"].includes(status.status)) timer = setTimeout(load, 5000);
      } catch (err) { if (!controller.signal.aborted) { setError(message((err as Error).message)); setLoading(false); } }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [selected, period, connecting, refreshKey, tab]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel") return;
    const controller = new AbortController();
    setVideos([]); setVideosHasMore(false);
    void api<{ videos: Video[]; has_more: boolean }>(`channels/${selected}/videos/`, undefined, undefined, controller.signal)
      .then(result => { if (!controller.signal.aborted) { setVideos(result.videos); setVideosHasMore(result.has_more); } })
      .catch(err => { if (!controller.signal.aborted) setError(message((err as Error).message)); });
    return () => controller.abort();
  }, [selected, connecting, refreshKey, tab]);

  async function act(path: string, data?: unknown, reload = false) {
    if (!session) return;
    setBusy(true); setError("");
    try { const result = await api<{ unstamp_url?: string }>(path, session.csrf_token, data); if (reload) window.location.assign(result.unstamp_url || "/"); }
    catch (err) {
      // 세션이 이미 끝난 상태(만료·타 기기 탈퇴 등)는 홈으로 돌려보낸다.
      if (isLoginRequired(err)) { window.location.assign("/"); return; }
      setError(message((err as Error).message));
    }
    finally { setBusy(false); }
  }

  async function requestSync() {
    if (!session) return;
    setBusy(true); setError("");
    try {
      const result = await api<SyncStatus>(`channels/${selected}/sync/`, session.csrf_token);
      setSync(previous => ({ ...previous, status: result.status, error_code: "" }));
      setRefreshKey(previous => previous + 1);
    } catch (err) { setError(message((err as Error).message)); }
    finally { setBusy(false); }
  }

  const threadId = useThreadId();
  const chatWorkspace = useChatWorkspace("creator", offers, workspaceReady && session?.user && session.verified ? session.csrf_token : "", undefined, inquiries);

  function selectNavigation(key: string) { guardNavigation(() => selectNavigationUnchecked(key)); }
  function selectNavigationUnchecked(key: string) {
    if (key === "workspace" && tab === "workspace") {
      const url = new URL(window.location.href);
      url.searchParams.delete("thread"); url.searchParams.delete("chatView");
      window.history.replaceState(null, "", url);
      notifyThreadChange();
    }
    setTab(key);
    if (key === "channel" && tab !== "channel") { replaceSub("overview"); channelEvent("channel_section_viewed", { section: "performance", entry: "sidebar" }); }
    setError("");
  }

  function openThread(id: string) { guardNavigation(() => openThreadUnchecked(id)); }
  function openThreadUnchecked(id: string) {
    setError("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = url.searchParams.get("tab") === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id); url.searchParams.set("tab", "workspace");
    pruneSelectionsForTab(url, "creator", "workspace");
    if (roomSwitch) window.history.replaceState(window.history.state, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  async function toggleEmail(enabled: boolean) {
    if (!session || emailBusy) return;
    setEmailBusy(true); setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>("account/email-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, email_enabled: result.email_enabled } });
    } catch (err) { setError((err as Error).message); }
    finally { setEmailBusy(false); }
  }

  async function withdraw() {
    if (!session) return;
    setBusy(true); setError("");
    try { const result = await matchingApi<{ unstamp_url: string }>("account/withdraw/", session.csrf_token, { confirm: true }); window.location.assign(result.unstamp_url); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  async function logoutEverywhere() {
    if (!session) return;
    setBusy(true); setError("");
    try { const result = await matchingApi<{ unstamp_url: string }>("account/logout-everywhere/", session.csrf_token, {}); window.location.assign(result.unstamp_url); }
    catch (err) {
      if (isLoginRequired(err)) { window.location.assign("/"); return; }
      setError((err as Error).message);
    }
    finally { setBusy(false); }
  }

  function channelStatusLabel(channel: Channel) {
    if (channel.status === "CONNECTED") return "연결됨";
    if (channel.status === "PAUSED") return "수집 중단 · 저장 데이터 삭제됨";
    return "재연결 필요";
  }

  function changeChannel(next: string) {
    if (next !== selected) guardNavigation(() => setSelected(next));
  }

  function openSection(next: string, entry: "sidebar" | "internal" = "internal") { guardNavigation(() => openSectionUnchecked(next, entry)); }
  function openSectionUnchecked(next: string, entry: "sidebar" | "internal") {
    if (["videos", "manage"].includes(next)) detailReturn.current = ["videos", "manage"].includes(sub) ? "overview" : sub;
    const section = analyticsChannelSection(next);
    if (section) channelEvent("channel_section_viewed", { section, entry });
    setSub(next);
    if (next === "videos") window.requestAnimationFrame(() => window.scrollTo(0, 0));
  }

  const channel = channels.find(c => c.id === selected);
  const otherChannels = channels.filter(c => c.id !== selected);
  const identity = identityChannel(channels);
  const reports = dashboard?.reports || {};
  const summary = reports.summary;
  const partialCoverage = summary?.status === "AVAILABLE" && summary.actual_start && summary.actual_end
    && (summary.actual_start > summary.requested_start || summary.actual_end < summary.requested_end);
  const syncing = ["PENDING", "RUNNING"].includes(sync.status);
  const cooldown = !!sync.next_manual_sync_at && new Date(sync.next_manual_sync_at).getTime() > Date.now();
  const channelOptions = channels.map(c => ({ value: c.id, label: channelTitle(c), hint: c.status === "PAUSED" ? "수집 중단 · 다시 연결 필요" : c.status !== "CONNECTED" ? "재연결 필요" : undefined }));
  async function refreshSession() {
    setSession(await api<Session>("auth/me/"));
    setTab("market");
  }

  if (!session) return <><PostHogSync analyticsId={null} surface="influencer" role={null} /><SessionLoading error={ready ? error : undefined} label="로그인 상태를 확인하고 있습니다…" /></>;
  const gated = needsCreatorVerification(session);
  const showOnboarding = needsMatchingOnboarding(session, { ready, connecting });
  function manageActions(c: Channel) {
    return <div className="channel-manage-actions">
      {c.status !== "CONNECTED" ? <OAuthForm csrf={session!.csrf_token} configured={session!.oauth_configured} mode="reconnect" channelId={c.id} label="다시 연결" compact /> : null}
      <details className="channel-danger"><summary>데이터·연결 관리</summary>{c.has_offers ? <span className="channel-manage-hint">제안 기록이 있어 연결 해제 불가</span> : <button className="button quiet" type="button" disabled={busy} onClick={() => setConfirming({ type: "disconnect", id: c.id })}>연결 해제</button>}
      {c.status !== "PAUSED" ? <button className="button quiet" type="button" disabled={busy} onClick={() => setConfirming({ type: "delete", id: c.id })}>데이터 삭제</button> : null}</details>
    </div>;
  }
  return <AppShell mobileHeader={tab === "workspace" && threadId ? false : undefined} mainHomeUrl={mainHomeUrl} alert={error} chrome={session.user && !gated && !showOnboarding && !connecting ? {
    role: "creator", userName: session.user.name, identityName: identity ? channelTitle(identity) : undefined, avatarUrl: identity?.metadata.thumbnail || undefined, busy,
    onLogout: () => void act("auth/logout/", {}, true),
    navigation: connecting ? undefined : { value: tab, onChange: selectNavigation },
  } : undefined} panel={!connecting && workspaceReady ? <ChatPanelList workspace={chatWorkspace} currentId={threadId} onOpenThread={openThread} /> : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="influencer" role={session.user ? "creator" : null} />
    {!session.user ? <RoleEntry csrf={session.csrf_token} configured={session.kakao_configured} /> : !ready ? <LoadingBlock tall label="콘솔을 불러오고 있습니다…" /> : showOnboarding ? <CreatorOnboarding channels={channels} channelId={onboardingChannelId(channels, selected)} csrf={session.csrf_token} busy={busy} onChannelChange={changeChannel} onSaved={refreshSession} onLogout={() => void act("auth/logout/", {}, true)} /> : gated && !connecting ? <CreatorVerificationGate csrf={session.csrf_token} configured={session.oauth_configured} reconnectOnly={channels.length > 0} busy={busy} onLogout={() => void act("auth/logout/", {}, true)} /> : <>
      {!session.oauth_configured ? <div className="setup-notice">{message("OAUTH_NOT_CONFIGURED")}</div> : null}
      {connecting ? <EnrollmentLayout role="creator" step={1}><div className="ph-no-capture"><h1>연결할 채널을 확인해 주세요</h1><p className="enrollment-description">선택한 채널의 데이터를 읽기 전용으로 연결합니다. 다른 채널은 나중에 추가할 수 있어요.</p>
        {pending.map(c => <label className="channel-choice" key={c.youtube_id}><input type="checkbox" className="check" disabled={busy} checked={checked.includes(c.youtube_id)} onChange={e => setChecked(previous => e.target.checked ? [...previous, c.youtube_id] : previous.filter(id => id !== c.youtube_id))} /><IdentityAvatar src={c.thumbnail} name={c.title} /><span><strong>{c.title}</strong></span></label>)}
        <button className="button primary enrollment-primary" disabled={busy || !checked.length} onClick={() => void act("channels/connection/confirm/", { channel_ids: checked }, true)}>{busy ? "연결 중…" : "선택한 채널 연결"}</button><div className="enrollment-secondary"><a className="enrollment-link" href="/">연결 취소하고 돌아가기</a></div>
      </div></EnrollmentLayout> : <>
        {tab === "workspace" ? (!workspaceReady && !offers.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <ChatMain channels={channels} side="creator" workspace={chatWorkspace} csrf={session.csrf_token} onChanged={() => loadWorkspace()} onOpenThread={openThread} onProfile={() => { setTab("channel"); replaceSub("profile"); }} onMarket={() => setTab("market")} />) : null}
        {tab === "market" ? <CompanyList channels={channels} selectedChannel={selected} csrf={session.csrf_token} onChanged={() => loadWorkspace()} onOpenThread={openThread} onConnectChannel={() => { setTab("channel"); replaceSub("manage"); }} onConfigureChannel={channelId => { setSelected(channelId); setTab("channel"); replaceSub("profile"); }} /> : null}

        {tab === "channel" ? <div className="creator-channel-view">
          {channel ? <section className="channel-summary">
            <div>
              <div className="channel-identity">
                <IdentityAvatar src={channel.metadata.thumbnail} name={channelTitle(channel)} />
                <h2>{channel.youtube_id ? <a className="channel-title-link" href={`https://www.youtube.com/channel/${encodeURIComponent(channel.youtube_id)}`} target="_blank" rel="noreferrer" aria-label={`${channelTitle(channel)} · YouTube 채널 열기`}>{channelTitle(channel)} <span aria-hidden="true">↗</span></a> : channelTitle(channel)}</h2>
              </div>
              <p className="channel-meta">
                <span>{channelStatusLabel(channel)}</span>
                <span>· 구독자 {channel.metadata.subscriber_count == null ? "비공개 또는 미제공" : `${number(channel.metadata.subscriber_count)}명`}</span>
                <span>· 공개 영상 {number(channel.metadata.video_count)}개</span>
              </p>
            </div>
            <div className="channel-header-actions">
              <button className="button quiet" type="button" onClick={() => openSection("manage")}>채널 관리</button>
            </div>
          </section> : null}
          <div className="channel-navigation">
            {channels.length > 1 ? <Select id="channel-picker" inlineLabel="채널" value={selected} onChange={changeChannel} options={channelOptions} /> : null}
            <Tabs label="채널 메뉴" value={sub === "videos" || sub === "manage" ? "overview" : sub} onChange={openSection} items={[{ key: "overview", label: "성과" }, { key: "audience", label: "시청자" }, { key: "profile", label: "협업 설정" }]} />
          </div>
          <TabPanel label="채널 메뉴" value={sub === "videos" || sub === "manage" ? "overview" : sub}>
        {sub === "profile" ? channel ? <CreatorMatching channelId={selected} csrf={session.csrf_token} channelStatus={channel.status} onChanged={loadWorkspace} /> : <EmptyState title="채널 연결" description="YouTube 채널을 연결하면 조건을 등록할 수 있습니다." actions={<OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} label="YouTube 채널 연결" />} /> : null}
          {sub === "manage" ? <Modal title="채널 관리" variant="sheet" onClose={() => replaceSub(detailReturn.current)}>
          <section className="channel-manage-panel">
            {channel ? <div className="channel-manage-primary">
              <div className="channel-identity"><IdentityAvatar src={channel.metadata.thumbnail} name={channelTitle(channel)} /><div><h3>{channelTitle(channel)}</h3><p>{channelStatusLabel(channel)}</p></div></div>
              {channel.metadata.description ? <p className="channel-manage-description">{channel.metadata.description}</p> : null}
              <dl><div><dt>채널 전체 누적 조회수</dt><dd>{number(channel.metadata.view_count)}회</dd></div><div><dt>공개 통계</dt><dd>{channel.metadata_at ? `${dateLabel(channel.metadata_at)} 갱신` : "아직 수집되지 않음"}</dd></div></dl>
              {manageActions(channel)}
            </div> : null}
            {otherChannels.length ? <div className="channel-manage-list"><h3>다른 연결 채널</h3>{otherChannels.map(c => <div className="channel-manage-row" key={c.id}>
              <div className="channel-identity"><IdentityAvatar src={c.metadata.thumbnail} name={channelTitle(c)} /><div><h4>{channelTitle(c)}</h4><p>{channelStatusLabel(c)}</p></div></div>
              {manageActions(c)}
            </div>)}</div> : null}
            <div className="channel-manage-add"><OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="add" label="YouTube 채널 추가" compact /></div>
          </section>
          </Modal> : null}
        {!["profile", "manage"].includes(sub) ? !channel ? <EmptyState title="채널 연결" description="YouTube 채널을 연결하면 성과와 시청자를 확인할 수 있습니다." actions={<OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} label="YouTube 채널 연결" />} /> : <>
          {channel.status !== "CONNECTED" ? <div className="reconnect-notice"><p>{channel.status === "PAUSED" ? "저장된 YouTube 데이터를 삭제하고 수집을 중단했습니다. 다시 분석하려면 채널을 연결해 주세요." : message("REAUTH_REQUIRED")}</p><OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={channel.id} label="채널 다시 연결" /></div> : null}
          {sub === "videos" ? <PublicVideos collectedAt={channel.last_synced_at} videos={videos} hasMore={videosHasMore} loadingMore={videosLoadingMore} onLoadMore={() => void loadMoreVideos()} onBack={() => replaceSub(detailReturn.current)} /> : <>
            <div className="dashboard-toolbar"><div className="dashboard-controls"><Segmented label="분석 기간" value={period} onChange={next => { setPeriod(next); channelEvent("channel_period_changed", { period: next }); }} options={[{ value: 28, label: "28일" }, { value: 90, label: "90일" }, { value: 365, label: "1년" }]} /><span className="analysis-timezone">미국 태평양 시간</span></div>
            <div className="sync-line">
              <div className="sync-line-meta" role="status">
                {cooldown && sync.next_manual_sync_at ? <span>다음 새로고침 {new Date(sync.next_manual_sync_at).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit" })} (KST)</span> : null}
                {summary ? <><span>{dateLabel(summary.collected_at)} 갱신</span>{partialCoverage ? <span>일부 날짜만 집계됨</span> : null}</> : <span>{syncing ? "데이터를 가져오는 중" : "첫 수집 대기 중"}</span>}
              </div>
              <button className="button quiet" type="button" disabled={busy || syncing || cooldown || channel.status !== "CONNECTED" || !session.oauth_configured} onClick={() => void requestSync()}>{syncing ? "갱신 중" : cooldown ? "새로고침 대기" : "새로고침"}</button>
            </div></div>
            {sync.error_code ? <div className="notice">{message(sync.error_code)}</div> : null}
            {!dashboard && loading ? <LoadingBlock label="분석 데이터를 불러오고 있습니다…" /> : <div className={loading ? "is-updating" : undefined} aria-busy={loading || undefined}>{sub === "overview" ? <PerformanceReports reports={reports} videos={videos} onOpenVideos={() => openSection("videos")} /> : <AudienceReports reports={reports} />}</div>}
          </>}
        </> : null}
          </TabPanel>
        </div> : null}
        {tab === "settings" ? <SettingsGroups side="creator" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy || emailBusy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => void act("auth/logout/", {}, true)} onLogoutEverywhere={() => void logoutEverywhere()} onWithdraw={() => void withdraw()} /> : null}
      </>}
    </>}
    <ConfirmDialog open={confirming?.type === "disconnect"} danger busy={busy} title="채널 연결을 해제할까요?" description="제안 기록이 없는 채널만 해제할 수 있습니다. 연결과 저장된 채널 정보를 삭제하며 YouTube 원본은 그대로입니다." confirmLabel="연결 해제" onCancel={() => setConfirming(null)} onConfirm={() => { const target = confirming?.id; setConfirming(null); void act(`channels/${target}/disconnect/`, {}, true); }} />
    <ConfirmDialog open={confirming?.type === "delete"} danger busy={busy} title="수집 데이터를 삭제할까요?" description="YouTube 수집 데이터와 연결을 지우고 자동 수집을 중단합니다. 제안 기록은 유지되며 다시 분석하려면 채널을 재연결해야 합니다." confirmLabel="데이터 삭제" onCancel={() => setConfirming(null)} onConfirm={() => { const target = confirming?.id; setConfirming(null); void act(`channels/${target}/data/delete/`, {}, true); }} />
  </AppShell>;
}
