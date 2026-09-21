"use client";

import { useEffect, useState } from "react";
import { api, channelTitle, identityChannel, isLoginRequired, message, needsCreatorVerification, number, timestamp, type Channel, type CreatorSession, type Dashboard, type Video } from "@/lib/creator-api";
import { matchingApi, type MatchingNotification, type NotificationPage, type Offer } from "@/lib/matching-api";
import { AudienceReports, DailyChart, ReportNote, ReportTable } from "./creator-reports";
import { DiscoverFeed } from "./discover-feed";
import { CreatorMatching } from "./creator-matching";
import { CreatorOnboardingModal } from "./creator-onboarding";
import { ChatMain, ChatPanelList, useThreadId } from "./collaboration-workspace";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { needsMatchingOnboarding, onboardingChannelId } from "@/lib/creator-onboarding";
import { parseCreatorPeriod, readCreatorChannel } from "@/lib/creator-preferences";
import { CreatorVerificationGate } from "./creator-gate";
import { useWorkspaceRefresh } from "./use-workspace-refresh";
import { RoleEntry } from "./role-entry";
import { OAuthForm } from "./youtube-connect";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups, useBfcacheReload, useConsumeNotice } from "./app-shell";
import { ConfirmDialog, EmptyState, InfoTip, LoadingBlock, SectionHeader, Segmented, Select, Tabs, TabPanel } from "./ui";
import { countryLabel } from "@/lib/creator-labels";

import { notifyThreadChange, pushUrlOnce, useUrlTab } from "./use-url-tab";
import { PostHogSync } from "./posthog-sync";
import { pruneSelectionsForTab } from "@/lib/console-nav";

type Session = CreatorSession;
type SyncStatus = { status: string; error_code: string };

export function CreatorApp({ notice, connecting = false, initialSession }: { notice?: string; connecting?: boolean; initialSession?: Session }) {
  const [session, setSession] = useState<Session | undefined>(initialSession);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selected, setSelected] = useState("");
  const [period, setPeriod] = useState(() => {
    if (typeof window === "undefined") return 28;
    return parseCreatorPeriod(new URLSearchParams(window.location.search).get("period"));
  });
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.creator, CONSOLE_DEFAULT_TAB.creator, { pruneSelections: "creator" });
  const [sub, setSub] = useUrlTab("channelTab", ["profile", "overview", "audience", "videos", "manage"], "overview");
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [videos, setVideos] = useState<Video[]>([]);
  const [videosHasMore, setVideosHasMore] = useState(false);
  const [videosLoadingMore, setVideosLoadingMore] = useState(false);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [notificationsHasMore, setNotificationsHasMore] = useState(false);
  const [notificationsLoadingMore, setNotificationsLoadingMore] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [bellOpen, setBellOpen] = useState(false);
  const [sync, setSync] = useState<SyncStatus>({ status: "IDLE", error_code: "" });
  const [pending, setPending] = useState<{ youtube_id: string; title: string }[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ready, setReady] = useState(false);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [confirming, setConfirming] = useState<{ type: "disconnect" | "delete"; id: string } | null>(null);
  useBfcacheReload();
  useConsumeNotice(notice);

  async function loadWorkspace(signal?: AbortSignal) {
    const [proposals, alerts] = await Promise.all([
      matchingApi<{ offers: Offer[] }>("matching/offers/", undefined, undefined, signal),
      matchingApi<NotificationPage>("matching/notifications/", undefined, undefined, signal),
    ]);
    if (!signal?.aborted) { setOffers(proposals.offers); setNotifications(alerts.notifications); setNotificationsHasMore(alerts.has_more); setUnreadCount(alerts.unread_count); }
  }

  useWorkspaceRefresh(workspaceReady && !!session?.verified && !busy && !bellOpen, loadWorkspace);

  async function loadMoreNotifications() {
    const last = notifications[notifications.length - 1];
    if (!last || notificationsLoadingMore) return;
    setNotificationsLoadingMore(true); setError("");
    try {
      const page = await matchingApi<NotificationPage>(`matching/notifications/?before=${last.id}`);
      setNotifications(previous => [...previous, ...page.notifications.filter(item => !previous.some(known => known.id === item.id))]);
      setNotificationsHasMore(page.has_more);
      setUnreadCount(page.unread_count);
    } catch (e) { setError((e as Error).message); }
    finally { setNotificationsLoadingMore(false); }
  }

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
    setLoading(true);
    async function load() {
      try {
        const [data, latest, status] = await Promise.all([
          api<Dashboard>(`channels/${selected}/dashboard/?period=${period}`, undefined, undefined, controller.signal),
          api<{ videos: Video[]; has_more: boolean }>(`channels/${selected}/videos/`, undefined, undefined, controller.signal),
          api<SyncStatus>(`channels/${selected}/sync/status/`, undefined, undefined, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setDashboard(data); setVideos(latest.videos); setVideosHasMore(latest.has_more); setSync(status); setLoading(false);
        setChannels(previous => previous.map(c => c.id === data.channel.id ? data.channel : c));
        if (["PENDING", "RUNNING"].includes(status.status)) timer = setTimeout(load, 5000);
      } catch (err) { if (!controller.signal.aborted) { setError(message((err as Error).message)); setLoading(false); } }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [selected, period, connecting, refreshKey, tab]);

  async function act(path: string, data?: unknown, reload = false) {
    if (!session) return;
    setBusy(true); setError("");
    try { await api(path, session.csrf_token, data); if (reload) window.location.assign("/"); }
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
      setSync({ status: result.status, error_code: "" });
      setRefreshKey(previous => previous + 1);
    } catch (err) { setError(message((err as Error).message)); }
    finally { setBusy(false); }
  }

  async function readNotification(id: number) {
    try { await matchingApi(`matching/notifications/${id}/read/`, session?.csrf_token, {}); await loadWorkspace(); }
    catch (err) { setError((err as Error).message); }
  }

  function openNotification(target: string) {
    setBellOpen(false); setError("");
    const url = new URL(window.location.href);
    const nextTab = target === "profile" ? "channel" : target === "settings" ? "settings" : "workspace";
    if (target.startsWith("offer:")) url.searchParams.set("thread", target);
    if (target === "profile") url.searchParams.set("channelTab", "profile");
    url.searchParams.set("tab", nextTab);
    pruneSelectionsForTab(url, "creator", nextTab);
    pushUrlOnce(url);
    if (target.startsWith("offer:")) notifyThreadChange();
    if (target === "profile") setSub("profile");
    setTab(nextTab);
  }

  const threadId = useThreadId();

  function openThread(id: string) {
    setError("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = url.searchParams.get("tab") === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id); url.searchParams.set("tab", "workspace");
    pruneSelectionsForTab(url, "creator", "workspace");
    if (roomSwitch) window.history.replaceState(null, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  async function toggleEmail(enabled: boolean) {
    if (!session) return;
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>("account/email-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, email_enabled: result.email_enabled } });
    } catch (err) { setError((err as Error).message); }
  }

  async function withdraw() {
    if (!session) return;
    setBusy(true); setError("");
    try { await matchingApi("account/withdraw/", session.csrf_token, { confirm: true }); window.location.assign("/"); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  async function logoutEverywhere() {
    if (!session) return;
    setBusy(true); setError("");
    try { await matchingApi("account/logout-everywhere/", session.csrf_token, {}); window.location.assign("/"); }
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

  const channel = channels.find(c => c.id === selected);
  const identity = identityChannel(channels);
  const reports = dashboard?.reports || {};
  const summary = reports.summary?.rows[0];
  const syncing = ["PENDING", "RUNNING"].includes(sync.status);
  const channelOptions = channels.map(c => ({ value: c.id, label: channelTitle(c), hint: c.status === "PAUSED" ? "수집 중단 · 다시 연결 필요" : c.status !== "CONNECTED" ? "재연결 필요" : undefined }));
  async function refreshSession() {
    setSession(await api<Session>("auth/me/"));
  }

  if (!session) return <><PostHogSync analyticsId={null} surface="influencer" role={null} /><SessionLoading error={ready ? error : undefined} label="로그인 상태를 확인하고 있습니다…" /></>;
  const gated = needsCreatorVerification(session);
  const showOnboarding = needsMatchingOnboarding(session, { ready, connecting });
  const shell = <AppShell wide={!!session.user && !connecting && tab === "workspace"} alert={error} chrome={session.user && !gated ? {
    role: "creator", userName: session.user.name, identityName: identity ? channelTitle(identity) : undefined, avatarUrl: identity?.metadata.thumbnail || undefined, notifications, unread: unreadCount, notificationsHasMore, notificationsLoadingMore, onLoadMoreNotifications: () => void loadMoreNotifications(), busy, bellOpen,
    onBellOpenChange: setBellOpen, onReadNotification: readNotification,
    onOpenNotification: item => openNotification(item.target),
    onLogout: () => void act("auth/logout/", {}, true),
    navigation: connecting ? undefined : { value: tab, onChange: key => { setTab(key); setError(""); } },
  } : undefined} panel={!connecting && workspaceReady ? <ChatPanelList side="creator" offers={offers} currentId={threadId} onOpenThread={openThread} /> : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="influencer" role={session.user ? "creator" : null} />
    {!session.user ? <RoleEntry csrf={session.csrf_token} configured={session.kakao_configured} /> : !ready ? <LoadingBlock tall label="콘솔을 불러오고 있습니다…" /> : gated && !connecting ? <CreatorVerificationGate csrf={session.csrf_token} configured={session.oauth_configured} reconnectOnly={channels.length > 0} busy={busy} onLogout={() => void act("auth/logout/", {}, true)} /> : <>
      {!session.oauth_configured ? <div className="setup-notice">{message("OAUTH_NOT_CONFIGURED")}</div> : null}
      {connecting ? <section className="connect-panel channel-confirm"><h2>채널 연결 확인</h2><p>선택한 채널의 분석 데이터를 수집합니다. 다른 채널은 연결 후 추가할 수 있습니다.</p>
        {pending.map(c => <label className="channel-choice" key={c.youtube_id}><input type="checkbox" className="check" checked={checked.includes(c.youtube_id)} onChange={e => setChecked(previous => e.target.checked ? [...previous, c.youtube_id] : previous.filter(id => id !== c.youtube_id))} /><span><strong>{c.title}</strong><small>{c.youtube_id}</small></span></label>)}
        <button className="button primary" disabled={busy || !checked.length} onClick={() => void act("channels/connection/confirm/", { channel_ids: checked }, true)}>선택한 채널 연결</button><a className="button quiet" href="/">채팅으로 돌아가기</a>
      </section> : <>
        {tab === "workspace" ? (!workspaceReady && !offers.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <ChatMain side="creator" offers={offers} csrf={session.csrf_token} onChanged={() => loadWorkspace()} onProfile={() => { setTab("channel"); setSub("profile"); }} onMarket={() => setTab("market")} />) : null}
        {tab === "market" ? <DiscoverFeed channels={channels} csrf={session.csrf_token} onChanged={() => loadWorkspace()} onOpenThread={openThread} onConnectChannel={() => { setTab("channel"); setSub("manage"); }} onConfigureChannel={channelId => { setSelected(channelId); setTab("channel"); setSub("profile"); }} /> : null}

        {tab === "channel" ? <>
          <div className="channel-navigation">
          {channels.length ? <Select id="channel-picker" inlineLabel="채널" value={selected} onChange={setSelected} options={channelOptions} /> : null}
          <Tabs variant="pill" label="채널 메뉴" value={sub} onChange={setSub} items={[{ key: "profile", label: "조건" }, { key: "overview", label: "성과" }, { key: "audience", label: "시청자" }, { key: "videos", label: "영상" }, { key: "manage", label: "연결" }]} />
          </div>
          <TabPanel label="채널 메뉴" value={sub}>
        {sub === "profile" ? channel ? <CreatorMatching channelId={selected} csrf={session.csrf_token} channelStatus={channel.status} onChanged={loadWorkspace} /> : <EmptyState title="채널 연결" description="YouTube 채널을 연결하면 조건을 등록할 수 있습니다." actions={<OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} label="YouTube 채널 연결" />} /> : null}
          {sub === "manage" ? <>
          <section className="report-section settings"><SectionHeader title="연결된 채널" description="연결된 채널의 읽기 전용 데이터만 수집합니다. 권한 부여와 철회는 Google 동의 화면에서 진행됩니다. 연결 해제·데이터 삭제는 Porturun에 저장된 데이터에만 적용되며 YouTube 영상·채널에는 영향을 주지 않습니다." />
            <div className="channel-manage-list">
              {channels.map(c => <div className="channel-manage-row" key={c.id}>
                <div className="channel-identity">{c.metadata.thumbnail ? <img className="channel-thumbnail" src={c.metadata.thumbnail} alt="" width={40} height={40} /> : null}<div><h3>{channelTitle(c)}</h3><p>{channelStatusLabel(c)} · {c.last_synced_at ? `마지막 수집 ${timestamp(c.last_synced_at)}` : "아직 수집되지 않음"}</p></div></div>
                <div className="channel-manage-actions">
                  {c.status !== "CONNECTED" ? <OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={c.id} label="다시 연결" compact /> : null}
                  <button className="button quiet" disabled={busy} onClick={() => setConfirming({ type: "disconnect", id: c.id })}>연결 해제</button>
                  {c.status !== "PAUSED" ? <button className="button danger" disabled={busy} onClick={() => setConfirming({ type: "delete", id: c.id })}>데이터 삭제</button> : null}
                </div>
              </div>)}
              {!channels.length ? <p className="small-muted">연결된 채널이 없습니다.</p> : null}
            </div>
            <OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="add" label="YouTube 채널 추가" />
          </section>
          </> : null}
        {!["profile", "manage"].includes(sub) ? !channel ? <EmptyState title="채널 연결" description="YouTube 채널을 연결하면 성과와 시청자를 확인할 수 있습니다." actions={<OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} label="YouTube 채널 연결" />} /> : <>
          <section className="channel-summary"><div><div className="channel-identity">{channel.metadata.thumbnail ? <img className="channel-thumbnail" src={channel.metadata.thumbnail} alt="" width={52} height={52} /> : null}<h2>{channelTitle(channel)} <InfoTip label="채널 통계 기준">YouTube 공개 통계입니다. 구독자 수는 앞 세 자리까지만 표시됩니다. · 업데이트 {timestamp(channel.metadata_at)} (한국 시간)</InfoTip></h2></div><p>{channel.metadata.country ? countryLabel(channel.metadata.country) : "국가 미설정"} · 구독자 {channel.metadata.subscriber_count == null ? "비공개 또는 미제공" : `${number(channel.metadata.subscriber_count)}명`} · 공개 영상 {number(channel.metadata.video_count)}개 · 누적 조회수 {number(channel.metadata.view_count)}회</p>{channel.metadata.description ? <details className="channel-description"><summary>채널 소개</summary><p>{channel.metadata.description}</p></details> : null}</div>
            {channel.youtube_id ? <a className="button quiet" href={`https://www.youtube.com/channel/${encodeURIComponent(channel.youtube_id)}`} target="_blank" rel="noreferrer">YouTube에서 보기 ↗</a> : null}
          </section>
          {channel.status !== "CONNECTED" ? <div className="reconnect-notice"><p>{channel.status === "PAUSED" ? "저장된 YouTube 데이터를 삭제하고 수집을 중단했습니다. 다시 분석하려면 채널을 연결해 주세요." : message("REAUTH_REQUIRED")}</p><OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={channel.id} label="채널 다시 연결" /></div> : null}
          <div className="dashboard-controls">
            <div className="period-label"><Segmented label="분석 기간" value={period} onChange={setPeriod} options={[{ value: 28, label: "28일" }, { value: 90, label: "90일" }, { value: 365, label: "1년" }]} />
              <InfoTip label="분석 기준 안내">{reports.summary ? <>분석 기간 {reports.summary.requested_start} ~ {reports.summary.requested_end} · {reports.summary.actual_end ? `집계 기간 ${reports.summary.actual_start} ~ ${reports.summary.actual_end}` : "집계된 기간을 확인할 수 없습니다."} · 업데이트 {timestamp(reports.summary.collected_at)} (한국 시간)<br /></> : null}채널 전체 통계이며 YouTube 통계는 미국 태평양 시간 기준입니다.</InfoTip>
            </div>
          </div>
          <div className="sync-line"><span role="status">{loading && dashboard ? "최신 데이터를 불러오고 있습니다…" : syncing ? "YouTube 데이터를 수집하고 있습니다. 완료되면 자동으로 표시됩니다." : channel.last_synced_at ? `마지막 데이터 업데이트 · ${timestamp(channel.last_synced_at)} (한국 시간)` : "첫 데이터 수집을 기다리고 있습니다."}</span><button className="button quiet" disabled={busy || syncing || channel.status !== "CONNECTED" || !session.oauth_configured} onClick={() => void requestSync()}>데이터 새로고침</button></div>
          {sync.error_code ? <div className="notice">{message(sync.error_code)}</div> : null}
          {!dashboard && loading ? <LoadingBlock label="분석 데이터를 불러오고 있습니다…" /> : <div className={loading ? "is-updating" : undefined} aria-busy={loading || undefined}>{sub === "overview" ? <>
            <div className="metric-grid">{[
              ["유효 조회수", summary?.engagedViews, "회"], ["조회수", summary?.views, "회"],
              ["시청시간", summary?.estimatedMinutesWatched != null ? Number(summary.estimatedMinutesWatched) / 60 : undefined, "시간"],
              ["평균 시청 시간", summary?.averageViewDuration, "초"],
            ].map(([title, value, unit], index) => <div className="metric" key={String(title)}><span>{title}{index === 0 ? <> <InfoTip label="유효 조회수 안내">유효 조회수와 조회수는 YouTube의 집계 기준이 다른 지표입니다.</InfoTip></> : null}</span><strong>{number(value as string | number | undefined, 1)}<small>{unit}</small></strong></div>)}</div>
            <ReportNote report={reports.summary} />
            <dl className="secondary-metrics">{[["평균 시청 비율", "averageViewPercentage", "%"], ["늘어난 구독자", "subscribersGained", "명"], ["줄어든 구독자", "subscribersLost", "명"], ["좋아요", "likes", "개"], ["댓글", "comments", "개"], ["공유", "shares", "회"]].map(([title, key, unit]) => <div key={key}><dt>{title}</dt><dd>{number(summary?.[key], 1)} {unit}</dd></div>)}</dl>
            <DailyChart report={reports.daily} />
            <ReportTable title={`최근 ${period}일 상위 영상 · 조회수 순`} report={reports.top_videos} columns={[
              { key: "video", title: "영상", format: id => videos.find(v => v.youtube_id === id)?.title || String(id) },
              { key: "engagedViews", title: "기간 내 유효 조회수", format: v => number(v) }, { key: "views", title: "기간 내 조회수", format: v => number(v) },
            ]} />
          </> : sub === "audience" ? <AudienceReports reports={reports} /> : <section className="report-section"><SectionHeader title="영상 목록" actions={<InfoTip label="영상 통계 기준">최근 공개 영상부터 50개씩 · YouTube 공개 누적 통계 · 선택한 분석 기간과 별개입니다.</InfoTip>} />
            {videos.length ? <><div className="table-scroll" tabIndex={0} aria-label="최근 공개 영상 표"><table><thead><tr><th>영상</th><th>게시일</th><th>길이</th><th>누적 조회수</th><th>좋아요</th><th>댓글</th></tr></thead><tbody>{videos.map(v => <tr key={v.youtube_id}><td><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(v.youtube_id)}`} target="_blank" rel="noreferrer">{v.title}</a><small className="video-date">수집 {timestamp(v.collected_at)}</small></td><td>{v.published_at?.slice(0, 10)}</td><td>{v.duration?.replace("PT", "").replace("H", "시간 ").replace("M", "분 ").replace("S", "초")}</td><td>{number(v.view_count)}</td><td>{number(v.like_count)}</td><td>{number(v.comment_count)}</td></tr>)}</tbody></table></div>{videosHasMore ? <div className="form-actions"><button type="button" className="button quiet" disabled={videosLoadingMore} onClick={() => void loadMoreVideos()}>{videosLoadingMore ? "불러오는 중…" : "더 보기"}</button></div> : null}</> : <EmptyState title="확인된 공개 영상이 없습니다" description="채널에 공개 영상이 등록되면 이곳에 표시됩니다." />}
          </section>}</div>}
        </> : null}
          </TabPanel>
        </> : null}
        {tab === "settings" ? <SettingsGroups side="creator" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => void act("auth/logout/", {}, true)} onLogoutEverywhere={() => void logoutEverywhere()} onWithdraw={() => void withdraw()} /> : null}
      </>}
    </>}
    <ConfirmDialog open={confirming?.type === "disconnect"} danger busy={busy} title="채널 연결을 해제할까요?" description="이 채널의 저장 데이터를 삭제하고 연결을 해제합니다. 같은 Google 계정의 다른 채널도 재연결이 필요할 수 있습니다." confirmLabel="연결 해제" onCancel={() => setConfirming(null)} onConfirm={() => { const target = confirming?.id; setConfirming(null); void act(`channels/${target}/disconnect/`, {}, true); }} />
    <ConfirmDialog open={confirming?.type === "delete"} danger busy={busy} title="저장 데이터를 삭제할까요?" description="저장된 YouTube 데이터를 삭제하고 자동 수집을 중단합니다. YouTube 원본에는 영향을 주지 않습니다." confirmLabel="삭제·수집 중단" onCancel={() => setConfirming(null)} onConfirm={() => { const target = confirming?.id; setConfirming(null); void act(`channels/${target}/data/delete/`, {}, true); }} />
  </AppShell>;
  // 온보딩이 끝나도 셸 위치가 바뀌지 않아 콘솔 상태가 유지된다.
  return <>
    <div inert={showOnboarding}>{shell}</div>
    {showOnboarding ? <CreatorOnboardingModal channels={channels} channelId={onboardingChannelId(channels, selected)} csrf={session.csrf_token} busy={busy} onChannelChange={setSelected} onSaved={refreshSession} /> : null}
  </>;
}
