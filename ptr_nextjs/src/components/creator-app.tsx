"use client";

import { useEffect, useState } from "react";
import { api, channelTitle, message, number, timestamp, type Channel, type Dashboard, type Video } from "@/lib/creator-api";
import { matchingApi, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { AudienceReports, DailyChart, ReportNote, ReportTable } from "./creator-reports";
import { CreatorMatching } from "./creator-matching";
import { CreatorHome } from "./creator-home";
import { RoleEntry } from "./role-entry";
import { AccountContact } from "./account-contact";
import { NotificationBell } from "./matching-shared";
import { ConfirmDialog, Segmented, Select, Tabs } from "./ui";
import { countryLabel } from "@/lib/creator-labels";

type Session = { user: { name: string } | null; csrf_token: string; oauth_configured: boolean; kakao_configured: boolean };
type SyncStatus = { status: string; error_code: string };

function OAuthForm({ csrf, configured, mode = "add", channelId, label = "YouTube 채널 연결" }: { csrf: string; configured: boolean; mode?: string; channelId?: string; label?: string }) {
  return <form method="post" action="/api/auth/youtube/start/" className="oauth-form">
    <input type="hidden" name="csrfmiddlewaretoken" value={csrf} /><input type="hidden" name="mode" value={mode} />
    {channelId ? <input type="hidden" name="channel_id" value={channelId} /> : null}
    <label className="consent"><input type="checkbox" className="check" name="consent" value="yes" required disabled={!configured} /><span><a href="/terms" target="_blank" rel="noreferrer">이용 안내</a>와 <a href="/privacy" target="_blank" rel="noreferrer">개인정보 처리 안내</a>를 확인하고, YouTube 채널 분석을 위한 읽기 전용 데이터 수집에 동의합니다.</span></label>
    <button className="button primary" disabled={!configured || !csrf} type="submit">{label}</button>
  </form>;
}

export function CreatorApp({ notice, connecting = false }: { notice?: string; connecting?: boolean }) {
  const [session, setSession] = useState<Session>();
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selected, setSelected] = useState("");
  const [period, setPeriod] = useState(28);
  const [tab, setTab] = useState("home");
  const [sub, setSub] = useState("overview");
  const [collabSection, setCollabSection] = useState("offers");
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [videos, setVideos] = useState<Video[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [sync, setSync] = useState<SyncStatus>({ status: "IDLE", error_code: "" });
  const [pending, setPending] = useState<{ youtube_id: string; title: string }[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [confirming, setConfirming] = useState<"" | "disconnect" | "delete">("");

  async function loadWorkspace(signal?: AbortSignal) {
    const [proposals, alerts] = await Promise.all([
      matchingApi<{ offers: Offer[] }>("matching/offers/", undefined, undefined, signal),
      matchingApi<{ notifications: MatchingNotification[] }>("matching/notifications/", undefined, undefined, signal),
    ]);
    if (!signal?.aborted) { setOffers(proposals.offers); setNotifications(alerts.notifications); }
  }

  useEffect(() => {
    const controller = new AbortController();
    async function initialize() {
      if (!connecting && new URLSearchParams(window.location.search).has("verify_contact")) setTab("settings");
      try {
        const me = await api<Session>("auth/me/", undefined, undefined, controller.signal);
        setSession(me);
        if (me.user) {
          const list = await api<{ channels: Channel[] }>("channels/", undefined, undefined, controller.signal);
          setChannels(list.channels); setSelected(list.channels[0]?.id || "");
          void loadWorkspace(controller.signal).catch(() => {});
          if (connecting) {
            const connection = await api<{ channels: typeof pending }>("channels/connection/", undefined, undefined, controller.signal);
            setPending(connection.channels); setChecked(connection.channels.map(c => c.youtube_id));
          }
        }
      } catch (err) { if (!controller.signal.aborted) setError(message((err as Error).message)); }
    }
    void initialize();
    return () => controller.abort();
  }, [connecting]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel") return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    setDashboard(undefined); setVideos([]); setLoading(true);
    async function load() {
      try {
        const [data, latest, status] = await Promise.all([
          api<Dashboard>(`channels/${selected}/dashboard/?period=${period}`, undefined, undefined, controller.signal),
          api<{ videos: Video[] }>(`channels/${selected}/videos/`, undefined, undefined, controller.signal),
          api<SyncStatus>(`channels/${selected}/sync/status/`, undefined, undefined, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        setDashboard(data); setVideos(latest.videos); setSync(status); setLoading(false);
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
    catch (err) { setError(message((err as Error).message)); }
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
    catch (err) { setError(message((err as Error).message)); }
  }

  function openNotification(target: string) {
    setBellOpen(false); setError("");
    if (["offers", "ongoing"].includes(target)) { setTab("collab"); setCollabSection("offers"); }
    else if (target === "profile") { setTab("collab"); setCollabSection("profile"); }
    else setTab("settings");
  }

  const channel = channels.find(c => c.id === selected);
  const reports = dashboard?.reports || {};
  const summary = reports.summary?.rows[0];
  const syncing = ["PENDING", "RUNNING"].includes(sync.status);
  const channelOptions = channels.map(c => ({ value: c.id, label: channelTitle(c), hint: c.status === "PAUSED" ? "수집 중단 · 다시 연결 필요" : c.status !== "CONNECTED" ? "재연결 필요" : undefined }));
  return <main id="main" className={`creator-page${session && !session.user ? " creator-page--entry" : ""}`}>
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {!session ? <p className="loading" role="status">광고 제안을 준비하고 있습니다…</p> : !session.user ? <RoleEntry csrf={session.csrf_token} configured={session.kakao_configured} /> : <>
      <div className="dashboard-heading"><div><h1>내 광고 협업</h1><p>{session.user.name}님의 광고 제안과 진행 중 협업</p></div>
        <div className="heading-actions">
          {channels.length ? <Select id="channel-picker" label="내 채널" value={selected} onChange={setSelected} options={channelOptions} /> : null}
          <NotificationBell items={notifications} busy={busy} open={bellOpen} onOpenChange={setBellOpen} onRead={readNotification} onOpen={item => openNotification(item.target)} />
          <button className="button quiet" disabled={busy} onClick={() => void act("auth/logout/", {}, true)}>로그아웃</button>
        </div>
      </div>
      {!session.oauth_configured ? <div className="setup-notice">{message("OAUTH_NOT_CONFIGURED")}</div> : null}
      {connecting ? <section className="connect-panel channel-confirm"><h2>연결할 채널을 확인하세요</h2><p>선택한 채널의 분석 데이터를 수집합니다. 다른 채널은 연결 후 추가할 수 있습니다.</p>
        {pending.map(c => <label className="channel-choice" key={c.youtube_id}><input type="checkbox" className="check" checked={checked.includes(c.youtube_id)} onChange={e => setChecked(previous => e.target.checked ? [...previous, c.youtube_id] : previous.filter(id => id !== c.youtube_id))} /><span><strong>{c.title}</strong><small>{c.youtube_id}</small></span></label>)}
        <button className="button primary" disabled={busy || !checked.length} onClick={() => void act("channels/connection/confirm/", { channel_ids: checked }, true)}>선택한 채널 연결</button><a className="button quiet" href="/">대시보드로 돌아가기</a>
      </section> : <>
        <Tabs className="workspace-tabs" label="인플루언서 메뉴" value={tab} onChange={key => { setTab(key); setError(""); }} items={[{ key: "home", label: "홈" }, { key: "collab", label: "광고 협업" }, { key: "channel", label: "내 채널" }, { key: "settings", label: "설정" }]} />
        {tab === "home" ? <CreatorHome name={session.user.name} channel={channel} offers={offers} notifications={notifications} onGo={(next, section) => { setTab(next); if (section) setCollabSection(section); }} onNotify={() => setBellOpen(true)} /> : null}
        {tab === "collab" ? <CreatorMatching channelId={selected || undefined} csrf={session.csrf_token} channelStatus={channel?.status} offers={offers} section={collabSection} onSection={setCollabSection} onChanged={loadWorkspace} /> : null}
        {tab === "channel" ? !channel ? <section className="empty-state"><h2>분석할 채널을 연결하세요</h2><p>YouTube 채널을 연결하면 성과와 시청자 분석을 확인할 수 있습니다.</p><OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} label="YouTube 채널 연결" /></section> : <>
          <section className="channel-summary"><div><div className="channel-identity">{channel.metadata.thumbnail ? <img className="channel-thumbnail" src={channel.metadata.thumbnail} alt="" width={52} height={52} /> : null}<h2>{channelTitle(channel)}</h2></div><p>{channel.metadata.country ? countryLabel(channel.metadata.country) : "국가 미설정"} · 구독자 {channel.metadata.subscriber_count == null ? "비공개 또는 미제공" : `${number(channel.metadata.subscriber_count)}명`} · 공개 영상 {number(channel.metadata.video_count)}개 · 누적 조회수 {number(channel.metadata.view_count)}회</p>{channel.metadata.description ? <details className="channel-description"><summary>채널 소개</summary><p>{channel.metadata.description}</p></details> : null}<p className="small-muted">YouTube 공개 통계 · 구독자 수는 앞 세 자리까지만 표시됩니다. · 업데이트 {timestamp(channel.metadata_at)} (한국 시간)</p></div>
            {channel.youtube_id ? <a className="button quiet" href={`https://www.youtube.com/channel/${encodeURIComponent(channel.youtube_id)}`} target="_blank" rel="noreferrer">YouTube에서 보기 ↗</a> : null}
          </section>
          {channel.status !== "CONNECTED" ? <div className="reconnect-notice"><p>{channel.status === "PAUSED" ? "저장된 YouTube 데이터를 삭제하고 수집을 중단했습니다. 다시 분석하려면 채널을 연결해 주세요." : message("REAUTH_REQUIRED")}</p><OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={channel.id} label="채널 다시 연결" /></div> : null}
          <div className="dashboard-controls"><Tabs label="채널 분석 메뉴" value={sub} onChange={setSub} items={[{ key: "overview", label: "성과 개요" }, { key: "audience", label: "시청자 분석" }, { key: "videos", label: "영상" }]} />
            <Segmented label="분석 기간" value={period} onChange={setPeriod} options={[{ value: 28, label: "28일" }, { value: 90, label: "90일" }, { value: 365, label: "1년" }]} />
          </div>
          <div className="sync-line"><span role="status">{syncing ? "YouTube 데이터를 수집하고 있습니다. 완료되면 자동으로 표시됩니다." : channel.last_synced_at ? `마지막 데이터 업데이트 · ${timestamp(channel.last_synced_at)} (한국 시간)` : "첫 데이터 수집을 기다리고 있습니다."}</span><button className="button quiet" disabled={busy || syncing || channel.status !== "CONNECTED" || !session.oauth_configured} onClick={() => void requestSync()}>데이터 새로고침</button></div>
          {sync.error_code ? <div className="notice">{message(sync.error_code)}</div> : null}
          {loading ? <p role="status">분석 데이터를 불러오고 있습니다…</p> : sub === "overview" ? <>
            <div className="metric-grid">{[
              ["유효 조회수", summary?.engagedViews, "회"], ["조회수", summary?.views, "회"],
              ["시청시간", summary?.estimatedMinutesWatched != null ? Number(summary.estimatedMinutesWatched) / 60 : undefined, "시간"],
              ["평균 시청 시간", summary?.averageViewDuration, "초"],
            ].map(([title, value, unit]) => <div className="metric" key={String(title)}><span>{title}</span><strong>{number(value as string | number | undefined, 1)}<small>{unit}</small></strong></div>)}</div>
            <ReportNote report={reports.summary} /><p className="small-muted">유효 조회수와 조회수는 YouTube의 집계 기준이 다른 지표입니다.</p>
            <dl className="secondary-metrics">{[["평균 시청 비율", "averageViewPercentage", "%"], ["늘어난 구독자", "subscribersGained", "명"], ["줄어든 구독자", "subscribersLost", "명"], ["좋아요", "likes", "개"], ["댓글", "comments", "개"], ["공유", "shares", "회"]].map(([title, key, unit]) => <div key={key}><dt>{title}</dt><dd>{number(summary?.[key], 1)} {unit}</dd></div>)}</dl>
            <DailyChart report={reports.daily} />
            <ReportTable title={`최근 ${period}일 상위 영상 · 조회수 순`} report={reports.top_videos} columns={[
              { key: "video", title: "영상", format: id => videos.find(v => v.youtube_id === id)?.title || String(id) },
              { key: "engagedViews", title: "기간 내 유효 조회수", format: v => number(v) }, { key: "views", title: "기간 내 조회수", format: v => number(v) },
            ]} />
          </> : sub === "audience" ? <AudienceReports reports={reports} /> : <section className="report-section"><h2>최근 공개 영상</h2><p className="report-note">최근 공개 영상 최대 50개 · YouTube 공개 누적 통계 · 선택한 분석 기간과 별개입니다.</p>
            {videos.length ? <div className="table-scroll" tabIndex={0} aria-label="최근 공개 영상 표"><table><thead><tr><th>영상</th><th>게시일</th><th>길이</th><th>누적 조회수</th><th>좋아요</th><th>댓글</th></tr></thead><tbody>{videos.map(v => <tr key={v.youtube_id}><td><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(v.youtube_id)}`} target="_blank" rel="noreferrer">{v.title}</a><small className="video-date">수집 {timestamp(v.collected_at)}</small></td><td>{v.published_at?.slice(0, 10)}</td><td>{v.duration?.replace("PT", "").replace("H", "시간 ").replace("M", "분 ").replace("S", "초")}</td><td>{number(v.view_count)}</td><td>{number(v.like_count)}</td><td>{number(v.comment_count)}</td></tr>)}</tbody></table></div> : <p className="empty-report">확인된 공개 영상이 없습니다.</p>}
          </section>}
        </> : null}
        {tab === "settings" ? <div className="settings-groups">
          <section className="report-section settings"><h2>채널 연결</h2><p>연결된 채널의 읽기 전용 데이터만 수집합니다. 채널 추가와 권한 재연결은 Google 동의 화면에서 진행됩니다.</p>
            <OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="add" label="채널 추가" />
            {channel && channel.status !== "CONNECTED" ? <OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={channel.id} label={`${channelTitle(channel)} 다시 연결`} /> : null}
          </section>
          <section className="report-section settings"><h2>데이터·권한</h2><p>연결 해제와 데이터 삭제는 Porturun에 저장된 데이터만 삭제하며 YouTube 영상·채널에는 영향을 주지 않습니다. Google 권한 철회가 같은 Google 계정의 다른 채널에 영향을 줄 수 있으며, 해당 채널은 다시 연결해야 합니다.</p>
            {channel ? <OAuthForm csrf={session.csrf_token} configured={session.oauth_configured} mode="reconnect" channelId={channel.id} label="YouTube 권한 다시 연결" /> : <p className="small-muted">연결된 채널이 없습니다.</p>}
            {channel ? <div className="danger-actions"><button className="button danger" disabled={busy} onClick={() => setConfirming("disconnect")}>채널 연결 해제</button>
              <button className="button danger" disabled={busy || channel.status === "PAUSED"} onClick={() => setConfirming("delete")}>저장 데이터 삭제·수집 중단</button></div> : null}
          </section>
          <AccountContact csrf={session.csrf_token} />
        </div> : null}
      </>}
    </>}
    <ConfirmDialog open={confirming === "disconnect"} danger busy={busy} title="채널 연결을 해제할까요?" description="이 채널의 저장 데이터를 삭제하고 연결을 해제합니다. 같은 Google 계정의 다른 채널도 재연결이 필요할 수 있습니다." confirmLabel="연결 해제" onCancel={() => setConfirming("")} onConfirm={() => { setConfirming(""); void act(`channels/${selected}/disconnect/`, {}, true); }} />
    <ConfirmDialog open={confirming === "delete"} danger busy={busy} title="저장 데이터를 삭제할까요?" description="저장된 YouTube 데이터를 삭제하고 자동 수집을 중단합니다. YouTube 원본에는 영향을 주지 않습니다." confirmLabel="삭제·수집 중단" onCancel={() => setConfirming("")} onConfirm={() => { setConfirming(""); void act(`channels/${selected}/data/delete/`, {}, true); }} />
  </main>;
}
