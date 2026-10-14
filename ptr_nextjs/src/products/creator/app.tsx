"use client";

import { ChannelSyncStatus, CHANNEL_PERIODS } from "@/components/channel-report-ui";
import { ConsolePageHeader } from "@/components/console-page-header";
import { DiscoverySummaryProvider } from "@/components/discovery-summary-provider";
import { useDiscoveryData } from "@/components/use-discovery-data";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
} from "react";
import dynamic from "next/dynamic";
import {
  api,
  channelTitle,
  dateLabel,
  identityChannel,
  isLoginRequired,
  message,
  needsCreatorVerification,
  number,
  type Channel,
  type CreatorSession,
  type Dashboard,
  type Video,
} from "@/lib/creator-api";
import { clearApiReads } from "@/lib/api-read";
import { matchingApi } from "@/lib/matching-api";
import { discoveryTabPath, prefetchDiscovery, readDiscovery } from "@/lib/discovery-data";
const AudienceReports = dynamic(
  () => import("@/components/creator-reports").then((m) => m.AudienceReports),
  {
    loading: () => <ChannelReportsLoading audience />,
  },
);
const PerformanceReports = dynamic(
  () => import("@/components/creator-channel-performance").then((m) => m.PerformanceReports),
  { loading: () => <ChannelReportsLoading /> },
);
const PublicVideos = dynamic(
  () => import("@/components/creator-channel-videos").then((m) => m.PublicVideos),
  {
    loading: PublicVideosLoading,
  },
);
import { CreatorOnboarding } from "@/components/creator-onboarding";
import {
  AdvertiserDiscoveryLoading,
  AdvertiserOverviewLoading,
} from "@/components/advertiser-discovery-loading";
import {
  CreatorChatMainLoading,
  ChatSidebarLoading,
  PublicVideosLoading,
  SettingsLoading,
  ChannelReportsLoading,
  CollaborationSettingsLoading,
  ConsolePanelLoading,
  HomeLoading,
  HomeAnalysisLoading,
} from "@/components/console-loading";
// 기본 탭이 아닌 무거운 패널은 별도 청크로 나눠 초기 JS를 줄인다.
type CompanyListComponent = typeof import("@/components/company-list").CompanyList;
let readyCompanyList: CompanyListComponent | undefined;
function rememberCompanyList(module: typeof import("@/components/company-list")) {
  if (typeof window !== "undefined") readyCompanyList = module.CompanyList;
  return module.CompanyList;
}
function preloadCompanyList() {
  return import("@/components/company-list").then(rememberCompanyList);
}
const LazyCompanyList = dynamic(
  () => import("@/components/company-list").then(rememberCompanyList),
  {
    loading: AdvertiserDiscoveryLoading,
  },
);
function CompanyList(props: ComponentProps<CompanyListComponent>) {
  // A warmed module can render synchronously; React.lazy otherwise suspends even after import().
  // Keep the chosen component stable for this mount so a cold load never resets list state.
  const [Panel] = useState(() => readyCompanyList || LazyCompanyList);
  return <Panel {...props} />;
}
const CreatorHome = dynamic(
  () => import("@/components/creator-home").then((module) => module.CreatorHome),
  { loading: HomeLoading },
);
const CreatorMatching = dynamic(
  () => import("@/components/creator-matching").then((module) => module.CreatorMatching),
  { loading: () => <CollaborationSettingsLoading /> },
);
import { EnrollmentLayout } from "@/components/enrollment-layout";
import { useChatWorkspace } from "@/components/use-chat-workspace";
const ChatMain = dynamic(
  () => import("@/components/collaboration-workspace").then((m) => m.ChatMain),
  {
    loading: CreatorChatMainLoading,
  },
);
const ChatPanelList = dynamic(
  () => import("@/components/collaboration-workspace").then((m) => m.ChatPanelList),
  { loading: ChatSidebarLoading },
);
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { needsMatchingOnboarding, onboardingChannelId } from "@/lib/creator-onboarding";
import { parseCreatorPeriod, readCreatorChannel } from "@/lib/creator-preferences";
import { CreatorVerificationGate } from "@/components/creator-gate";
import { afterFormSaved, guardNavigation } from "@/components/use-unsaved-changes";
import { usePanelPerformance } from "@/components/use-panel-performance";
import { RoleEntry } from "@/components/role-entry";
import { OAuthForm } from "@/components/youtube-connect";
import {
  APP_TAB_KEYS,
  AppShell,
  SessionLoading,
  useBfcacheReload,
  useConsumeNotice,
} from "@/components/app-shell";
import {
  EmptyState,
  LoadingBlock,
  Modal,
  Segmented,
  Select,
  Tabs,
  TabPanel,
} from "@/components/ui";

import { writeProductTab } from "@/lib/product-routing";
import { markPanelNavigation } from "@/lib/panel-performance";
import { notifyThreadChange, pushUrlOnce, useUrlTab, useThreadId } from "@/components/use-url-tab";
import { IdentityAvatar } from "@/components/identity-avatar";
import { PostHogSync } from "@/components/posthog-sync";
import { needsSignupCompletion } from "@/lib/signup-routing";
import { SignupCompletion } from "@/components/signup-completion";
import { DataSharing } from "@/components/data-sharing";
import { pruneSelectionsForTab } from "@/lib/console-nav";
import { channelEvent, type ChannelEventProperties } from "@/lib/channel-analytics";
import { startVisibleRefresh } from "@/lib/refresh-loop";

type Session = CreatorSession;
type SyncStatus = {
  status: string;
  error_code: string;
  finished_at?: string | null;
  next_auto_sync_at?: string | null;
};
type ChannelSection = ChannelEventProperties["channel_section_viewed"]["section"];

function analyticsChannelSection(next: string): ChannelSection | null {
  switch (next) {
    case "overview":
      return "performance";
    case "profile":
      return "collaboration";
    case "audience":
    case "manage":
    case "videos":
      return next;
    default:
      return null;
  }
}

function effectiveDiscoveryChannelId(channels: Channel[], selected: string, search: string) {
  const requested = new URLSearchParams(search).get("proposal_channel");
  const eligible = (id: string | null) =>
    channels.find(
      (channel) =>
        channel.id === id && channel.status === "CONNECTED" && channel.eligible_for_pitch,
    )?.id;
  return eligible(requested) || eligible(selected) || "";
}

const CreatorSettings = dynamic(() => import("./settings").then((m) => m.CreatorSettings), {
  loading: SettingsLoading,
});

export function CreatorApp({
  notice,
  connecting = false,
  initialSession,
  initialTab,
  initialChannelTab,
  initialPeriod,
  initialSearch,
  mainHomeUrl,
}: {
  notice?: string;
  connecting?: boolean;
  initialSession?: Session;
  initialTab?: string;
  initialChannelTab?: string;
  initialPeriod?: string;
  initialSearch?: string;
  mainHomeUrl: string;
}) {
  const [session, setSession] = useState<Session | undefined>(initialSession);
  const [signupRequired, setSignupRequired] = useState(false);
  const [channels, setChannels] = useState<Channel[]>([]);
  const [selected, setSelected] = useState("");
  const selectedRef = useRef(selected);
  useLayoutEffect(() => {
    selectedRef.current = selected;
  }, [selected]);
  const [channelsReady, setChannelsReady] = useState(false);
  const [channelError, setChannelError] = useState("");
  const [channelRetry, setChannelRetry] = useState(0);
  const [dataRetry, setDataRetry] = useState(0);
  const [dataError, setDataError] = useState("");
  const [period, setPeriod] = useState(() => {
    return parseCreatorPeriod(
      initialPeriod ??
        (typeof window !== "undefined"
          ? new URLSearchParams(window.location.search).get("period")
          : null),
    );
  });
  const [tab, setTab, replaceTab] = useUrlTab(
    "tab",
    APP_TAB_KEYS.creator,
    CONSOLE_DEFAULT_TAB.creator,
    {
      pruneSelections: "creator",
      product: "creator",
      initial: initialTab,
    },
  );
  const [sub, setSub, replaceSub] = useUrlTab(
    "channelTab",
    ["profile", "overview", "audience", "videos", "manage"],
    "overview",
    { preserveScroll: true, initial: initialChannelTab },
  );
  const detailReturn = useRef("overview");
  const [dashboard, setDashboard] = useState<Dashboard>();
  const { data: summaryDashboard } = useDiscoveryData<Dashboard>(
    selected && !connecting && tab === "channel" && ["overview", "audience"].includes(sub)
      ? `channels/${selected}/dashboard/?period=${period}&section=summary`
      : null,
    session?.csrf_token || "",
    dataRetry,
    30_000,
  );
  const dashboards = useRef(new Map<string, { data: Dashboard; at: number }>());
  const videoCache = useRef(new Map<string, { videos: Video[]; hasMore: boolean; at: number }>());
  const activeDashboard =
    dashboard?.channel.id === selected &&
    dashboard.period === period &&
    (!dashboard.section || dashboard.section === sub)
      ? dashboard
      : undefined;
  const [videos, setVideos] = useState<Video[]>([]);
  const [videoChannel, setVideoChannel] = useState("");
  const [videosReady, setVideosReady] = useState(false);
  const [videosHasMore, setVideosHasMore] = useState(false);
  const [videosLoadingMore, setVideosLoadingMore] = useState(false);
  const [sync, setSync] = useState<SyncStatus>({ status: "IDLE", error_code: "" });
  const [pending, setPending] = useState<
    { youtube_id: string; title: string; thumbnail?: string }[]
  >([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [busy, setBusy] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ready, setReady] = useState(!!initialSession);
  const accountGeneration = useRef(0);
  const accountScope = useRef(session?.csrf_token);
  useLayoutEffect(() => {
    const generation = accountGeneration;
    const clear = (event?: Event) => {
      accountGeneration.current++;
      dashboards.current.clear();
      videoCache.current.clear();
      setDashboard(undefined);
      setVideos([]);
      setVideoChannel("");
      setVideosReady(false);
      setVideosHasMore(false);
      setVideosLoadingMore(false);
      setSync({ status: "IDLE", error_code: "" });
      if (!event || (event as CustomEvent).detail !== "ACCESS_DENIED") {
        setChannels([]);
        setSelected("");
        setChannelsReady(false);
      }
      setDataError(
        event && (event as CustomEvent).detail === "ACCESS_DENIED" ? message("ACCESS_DENIED") : "",
      );
    };
    if (accountScope.current !== session?.csrf_token) {
      accountScope.current = session?.csrf_token;
      clear();
    }
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      generation.current++;
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [session?.csrf_token]);
  useBfcacheReload();
  useConsumeNotice(notice);

  async function loadMoreVideos() {
    const last = videos[videos.length - 1];
    if (!last || !videosHasMore || videosLoadingMore) return;
    const channelId = selected;
    const generation = accountGeneration.current;
    setVideosLoadingMore(true);
    setDataError("");
    try {
      const page = await api<{ videos: Video[]; has_more: boolean }>(
        `channels/${channelId}/videos/?before=${encodeURIComponent(last.youtube_id)}`,
      );
      if (selectedRef.current !== channelId || generation !== accountGeneration.current) return;
      setVideos((previous) => {
        const merged = [
          ...previous,
          ...page.videos.filter(
            (item) => !previous.some((known) => known.youtube_id === item.youtube_id),
          ),
        ];
        videoCache.current.set(channelId, {
          videos: merged,
          hasMore: page.has_more,
          at: Date.now(),
        });
        return merged;
      });
      setVideosHasMore(page.has_more);
    } catch (e) {
      if (selectedRef.current === channelId && generation === accountGeneration.current)
        setDataError(message((e as Error).message));
    } finally {
      if (generation === accountGeneration.current) setVideosLoadingMore(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    async function initialize() {
      try {
        const me =
          session ||
          initialSession ||
          (await api<Session>("auth/me/", undefined, undefined, controller.signal));
        if (controller.signal.aborted) return;
        if (!initialSession) setSession(me);
        setReady(true);
        setChannelError("");
        if (needsSignupCompletion(me)) return;
        if (me.user) {
          if (connecting) {
            const connection = await api<{ channels: typeof pending }>(
              "channels/connection/",
              undefined,
              undefined,
              controller.signal,
            );
            if (!controller.signal.aborted) {
              setPending(connection.channels);
              setChecked(connection.channels.map((c) => c.youtube_id));
              setChannelsReady(true);
            }
          } else {
            const list = await api<{ channels: Channel[] }>(
              "channels/",
              undefined,
              undefined,
              controller.signal,
            );
            if (!controller.signal.aborted) {
              setChannelsReady(true);
              setChannels(list.channels);
              setSelected(
                readCreatorChannel(new URLSearchParams(window.location.search), list.channels),
              );
            }
          }
        } else setChannelsReady(true);
      } catch (err) {
        if (!controller.signal.aborted) {
          if (initialSession?.user || session?.user)
            setChannelError(message((err as Error).message));
          else setError(message((err as Error).message));
        }
      } finally {
        if (!controller.signal.aborted) setReady(true);
      }
    }
    void initialize();
    return () => controller.abort();
  }, [connecting, initialSession, channelRetry, session]);

  // Start useful data alongside the panel chunk and channel lookup, not after they mount.
  const prefetchedPanel = useRef("");
  useEffect(() => {
    if (!session?.user || !session.verified || needsSignupCompletion(session) || connecting) return;
    const channelId = effectiveDiscoveryChannelId(channels, selected, window.location.search);
    const path = discoveryTabPath(tab, window.location.search, channelId);
    const key = JSON.stringify([session.csrf_token, path]);
    if (path && prefetchedPanel.current !== key) {
      prefetchedPanel.current = key;
      prefetchDiscovery(path, session.csrf_token);
    }
    if (tab === "home") {
      void import("@/components/creator-home");
    } else if (tab === "market") void preloadCompanyList();
  }, [tab, session, connecting, channelsReady, channels, selected]);

  const warmedDiscovery = useRef("");
  useEffect(() => {
    if (
      tab !== "home" ||
      !channelsReady ||
      !session?.user ||
      !session.verified ||
      needsSignupCompletion(session) ||
      connecting
    )
      return;
    // A filtered home is active discovery; do not start unrelated advertiser warming
    // or retry its selected-video read when the channel lookup finishes later.
    const homeParams = new URLSearchParams(window.location.search);
    if (homeParams.get("home_q") || homeParams.get("home_topic")) return;
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } })
      .connection;
    if (connection?.saveData) return;
    const channelId = effectiveDiscoveryChannelId(channels, selected, window.location.search);
    const path = discoveryTabPath("market", window.location.search, channelId);
    const scope = session.csrf_token;
    const key = JSON.stringify([scope, path]);
    if (warmedDiscovery.current === key) return;
    const controller = new AbortController();
    let cancelled = false;
    let idle: number | undefined;
    let fallback: number | undefined;
    const warm = () => {
      if (cancelled) return;
      warmedDiscovery.current = key;
      // Make code render-ready before the warmed data arrives. Once started, keep the read
      // alive across the actual tab click so its next consumer can share it.
      void preloadCompanyList()
        .then(() => {
          if (cancelled) {
            if (warmedDiscovery.current === key) warmedDiscovery.current = "";
            return;
          }
          return readDiscovery(path, scope);
        })
        .catch(() => {
          if (warmedDiscovery.current === key) warmedDiscovery.current = "";
        });
    };
    const cancel = () => {
      cancelled = true;
      controller.abort();
      if (idle !== undefined) window.cancelIdleCallback(idle);
      if (fallback !== undefined) window.clearTimeout(fallback);
    };
    window.addEventListener("porturun:access-reset", cancel);
    // This coalesces with the active feed read and never competes with first-video delivery.
    void readDiscovery(discoveryTabPath("home", window.location.search), scope, controller.signal)
      .then(() => {
        if (cancelled) return;
        if (typeof window.requestIdleCallback === "function")
          idle = window.requestIdleCallback(warm, { timeout: 1500 });
        else fallback = window.setTimeout(warm, 300);
      })
      .catch(() => {});
    return () => {
      window.removeEventListener("porturun:access-reset", cancel);
      cancel();
    };
  }, [tab, channelsReady, session, connecting, channels, selected]);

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
    if (
      (url.searchParams.get("channel") || null) === nextChannel &&
      (url.searchParams.get("period") || null) === nextPeriod
    )
      return;
    if (nextChannel) url.searchParams.set("channel", nextChannel);
    else url.searchParams.delete("channel");
    if (nextPeriod) url.searchParams.set("period", nextPeriod);
    else url.searchParams.delete("period");
    window.history.replaceState(null, "", url);
  }, [selected, period, channels.length]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel" || !["overview", "audience"].includes(sub)) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- 패널을 떠나면 이전 요청의 로딩 표시를 즉시 해제한다.
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    const generation = accountGeneration.current;
    const key = `${selected}:${period}:${sub}`;
    const cached = dashboards.current.get(key);
    setDashboard(cached?.data);
    setLoading(true);
    setDataError("");
    if (cached && Date.now() - cached.at < 30000 && dataRetry === 0) {
      setLoading(false);
      return () => controller.abort();
    }
    void api<Dashboard>(
      `channels/${selected}/dashboard/?period=${period}&section=${sub}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((data) => {
        if (controller.signal.aborted || generation !== accountGeneration.current) return;
        dashboards.current.set(key, { data, at: Date.now() });
        setDashboard(data);
        setChannels((previous) =>
          previous.map((c) => (c.id === data.channel.id ? { ...c, ...data.channel } : c)),
        );
      })
      .catch((error) => {
        if (!controller.signal.aborted && generation === accountGeneration.current) {
          if (
            ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED", "NOT_FOUND"].includes(
              error.code,
            )
          ) {
            dashboards.current.delete(key);
            setDashboard(undefined);
          }
          setDataError(message(error.message));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted && generation === accountGeneration.current)
          setLoading(false);
      });
    return () => controller.abort();
  }, [selected, period, connecting, tab, sub, dataRetry, session?.csrf_token]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel" || sub !== "videos") return;
    const controller = new AbortController();
    const generation = accountGeneration.current;
    const cached = videoCache.current.get(selected);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 채널별 캐시를 요청 시작과 함께 표시해 이전 채널 화면을 남기지 않는다.
    setDataError("");
    setVideoChannel(selected);
    setVideos(cached?.videos || []);
    setVideosHasMore(cached?.hasMore || false);
    setVideosReady(!!cached);
    if (cached && Date.now() - cached.at < 30000 && dataRetry === 0)
      return () => controller.abort();
    void api<{ videos: Video[]; has_more: boolean }>(
      `channels/${selected}/videos/`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted && generation === accountGeneration.current) {
          videoCache.current.set(selected, {
            videos: result.videos,
            hasMore: result.has_more,
            at: Date.now(),
          });
          setVideos(result.videos);
          setVideosHasMore(result.has_more);
          setVideosReady(true);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted && generation === accountGeneration.current) {
          if (
            ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED", "NOT_FOUND"].includes(
              error.code,
            )
          ) {
            videoCache.current.delete(selected);
            setVideos([]);
            setVideosReady(false);
          }
          setDataError(message(error.message));
        }
      });
    return () => controller.abort();
  }, [selected, connecting, tab, sub, dataRetry, session?.csrf_token]);

  useEffect(() => {
    if (!selected || connecting || tab !== "channel" || sub === "profile") return;
    const generation = accountGeneration.current;
    const current = (signal: AbortSignal) =>
      !signal.aborted && generation === accountGeneration.current;
    let finished: string | null | undefined;
    let interval = 30000;
    const loop = startVisibleRefresh(
      async (signal) => {
        const status = await api<SyncStatus>(
          `channels/${selected}/sync/status/`,
          undefined,
          undefined,
          signal,
        );
        if (!current(signal)) return;
        setSync(status);
        if (finished !== undefined && status.finished_at && status.finished_at !== finished) {
          dashboards.current.clear();
          videoCache.current.delete(selected);
          if (["overview", "audience"].includes(sub)) {
            const data = await api<Dashboard>(
              `channels/${selected}/dashboard/?period=${period}&section=${sub}`,
              undefined,
              undefined,
              signal,
            );
            if (current(signal)) {
              dashboards.current.set(`${selected}:${period}:${sub}`, { data, at: Date.now() });
              setDashboard(data);
              setChannels((previous) =>
                previous.map((c) => (c.id === data.channel.id ? { ...c, ...data.channel } : c)),
              );
            }
          } else if (sub === "videos") {
            const result = await api<{ videos: Video[]; has_more: boolean }>(
              `channels/${selected}/videos/`,
              undefined,
              undefined,
              signal,
            );
            if (current(signal)) {
              setVideoChannel(selected);
              setVideosReady(true);
              setVideos(result.videos);
              setVideosHasMore(result.has_more);
              videoCache.current.set(selected, {
                videos: result.videos,
                hasMore: result.has_more,
                at: Date.now(),
              });
            }
          } else {
            const list = await api<{ channels: Channel[] }>(
              "channels/",
              undefined,
              undefined,
              signal,
            );
            if (current(signal)) setChannels(list.channels);
          }
        }
        if (!current(signal)) return;
        finished = status.finished_at || null;
        interval = ["PENDING", "RUNNING"].includes(status.status) ? 5000 : 30000;
      },
      {
        interval: () => interval,
        onError: (error) => {
          if (generation !== accountGeneration.current) return;
          if (
            ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED", "NOT_FOUND"].includes(
              (error as { code?: string }).code || "",
            )
          ) {
            dashboards.current.clear();
            videoCache.current.delete(selected);
            setDashboard(undefined);
            setVideos([]);
            setVideosReady(false);
            setDataError(message((error as Error).message));
          } else setError(message((error as Error).message));
        },
      },
    );
    const resume = () => {
      void loop.request();
    };
    const reset = () => loop.stop();
    window.addEventListener("focus", resume);
    window.addEventListener("porturun:access-reset", reset);
    return () => {
      loop.stop();
      window.removeEventListener("focus", resume);
      window.removeEventListener("porturun:access-reset", reset);
    };
  }, [selected, period, connecting, tab, sub, dataRetry, session?.csrf_token]);

  async function act(path: string, data?: unknown, reload = false) {
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ unstamp_url?: string }>(path, session.csrf_token, data);
      if (reload) window.location.assign(result.unstamp_url || "/");
    } catch (err) {
      // 세션이 이미 끝난 상태(만료·타 기기 탈퇴 등)는 홈으로 돌려보낸다.
      if (isLoginRequired(err)) {
        window.location.assign("/");
        return;
      }
      setError(message((err as Error).message));
    } finally {
      setBusy(false);
    }
  }

  const threadId = useThreadId();
  const [roomMenuThread, setRoomMenuThread] = useState("");
  const reportRoomMenu = useCallback((id: string, available: boolean) => {
    // 이전 대화의 메뉴 정리가 새 대화의 준비 상태를 지우지 않는다.
    setRoomMenuThread((current) => (available ? id : current === id ? "" : current));
  }, []);
  const chatWorkspace = useChatWorkspace(
    "creator",
    session?.user && !signupRequired && !needsSignupCompletion(session) && session.verified
      ? session.csrf_token
      : "",
    tab === "workspace",
  );
  useEffect(() => {
    const verify = (event: Event) => {
      const reason = (event as CustomEvent).detail;
      // 이전 initialSession이나 늦은 재조회가 거절된 콘솔을 다시 표시하지 못한다.
      // 동의 폼 자체의 취소 가능한 세션 조회가 실제 필수 문서와 재시도 UI를 준비한다.
      if (reason === "SIGNUP_REQUIRED") {
        setSignupRequired(true);
        return;
      }
      if (["LOGIN_REQUIRED", "SESSION_CHANGED"].includes(reason)) {
        setSession(undefined);
        setChannels([]);
        setReady(false);
      }
      if (["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "SESSION_CHANGED"].includes(reason))
        void api<Session>("auth/me/")
          .then((me) => {
            setSession(me);
            setReady(true);
            setChannelRetry((v) => v + 1);
          })
          .catch((e) => {
            setError(message(e.message));
            setReady(true);
          });
    };
    window.addEventListener("porturun:access-reset", verify);
    return () => window.removeEventListener("porturun:access-reset", verify);
  }, []);
  const loadWorkspace = chatWorkspace.refresh;
  usePanelPerformance("influencer", tab === "channel" ? sub : tab, ready, "painted");
  usePanelPerformance(
    "influencer",
    sub,
    ready &&
      channelsReady &&
      tab === "channel" &&
      (["overview", "audience"].includes(sub)
        ? !!activeDashboard && !dataError
        : sub === "videos"
          ? videosReady && !dataError
          : sub === "manage"),
  );

  function selectNavigation(key: string) {
    guardNavigation(() => selectNavigationUnchecked(key), {
      preserveChatDrafts: key === "workspace",
    });
  }
  function selectNavigationUnchecked(key: string) {
    if (key === "workspace" && tab === "workspace") {
      const url = new URL(window.location.href);
      url.searchParams.delete("thread");
      url.searchParams.delete("chatView");
      window.history.replaceState(null, "", url);
      notifyThreadChange();
    }
    if (session) {
      const channelId = effectiveDiscoveryChannelId(channels, selected, window.location.search);
      const path = discoveryTabPath(key, window.location.search, channelId);
      if (path) prefetchDiscovery(path, session.csrf_token);
      if (key === "home") void import("@/components/creator-home");
      if (key === "market") void preloadCompanyList();
    }
    setTab(key);
    if (key === "channel" && tab !== "channel") {
      replaceSub("overview");
      channelEvent("channel_section_viewed", { section: "performance", entry: "sidebar" });
    }
    setError("");
  }

  function openThread(id: string) {
    guardNavigation(() => openThreadUnchecked(id), { preserveChatDrafts: true });
  }
  function openThreadUnchecked(id: string) {
    setError("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = tab === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id);
    writeProductTab(url, "creator", "workspace");
    pruneSelectionsForTab(url, "creator", "workspace");
    if (roomSwitch) window.history.replaceState(window.history.state, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  /** 홈에서 고른 광고주를 탐색의 상세 패널로 넘긴다. propose면 제안 작성까지 바로 연다. */
  function openAdvertiser(id: string, propose: boolean) {
    guardNavigation(() => {
      const url = new URL(window.location.href);
      url.searchParams.set("advertiser", id);
      if (propose) url.searchParams.set("propose", "1");
      openMarket(url);
    });
  }

  /** 홈 기록은 그대로 두고 탐색 주소를 새 기록으로 연다. 뒤로 가기로 돌아온 홈에 일회성 값이 남지 않는다. */
  function openMarket(url: URL) {
    writeProductTab(url, "creator", "market");
    pruneSelectionsForTab(url, "creator", "market");
    markPanelNavigation("tab", "market");
    window.history.pushState(null, "", url);
    notifyThreadChange();
    window.scrollTo({ top: 0, behavior: "instant" });
    replaceTab("market");
  }

  async function toggleEmail(enabled: boolean) {
    if (!session || emailBusy) return;
    setEmailBusy(true);
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>(
        "account/email-notifications/",
        session.csrf_token,
        { enabled },
      );
      setSession(
        (previous) =>
          previous && {
            ...previous,
            contact: { ...previous.contact, email_enabled: result.email_enabled },
          },
      );
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setEmailBusy(false);
    }
  }

  async function withdraw() {
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      const result = await matchingApi<{ unstamp_url: string }>(
        "account/withdraw/",
        session.csrf_token,
        { confirm: true },
      );
      window.location.assign(result.unstamp_url);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function channelStatusLabel(channel: Channel) {
    if (channel.status === "CONNECTED") return "연결됨";
    if (channel.status === "PAUSED") return "수집 중단 · 저장 데이터 삭제됨";
    return "재연결 필요";
  }

  function changeChannel(next: string) {
    if (next !== selected) guardNavigation(() => setSelected(next));
  }

  function openSection(next: string, entry: "sidebar" | "internal" = "internal") {
    guardNavigation(() => openSectionUnchecked(next, entry));
  }
  function openSectionUnchecked(next: string, entry: "sidebar" | "internal") {
    if (["videos", "manage"].includes(next))
      detailReturn.current = ["videos", "manage"].includes(sub) ? "overview" : sub;
    const section = analyticsChannelSection(next);
    if (section) channelEvent("channel_section_viewed", { section, entry });
    setSub(next);
    if (next === "videos") window.requestAnimationFrame(() => window.scrollTo(0, 0));
  }

  const channel = channels.find((c) => c.id === selected);
  const otherChannels = channels.filter((c) => c.id !== selected);
  const identity = identityChannel(channels);
  const reports = activeDashboard?.reports || {};
  const summary = reports.summary ?? summaryDashboard?.reports.summary;
  const syncing = ["PENDING", "RUNNING"].includes(sync.status);
  const channelOptions = channels.map((c) => ({
    value: c.id,
    label: channelTitle(c),
    hint:
      c.status === "PAUSED"
        ? "수집 중단 · 다시 연결 필요"
        : c.status !== "CONNECTED"
          ? "재연결 필요"
          : undefined,
  }));
  async function refreshSession() {
    setSession(await api<Session>("auth/me/"));
    afterFormSaved(() => setTab("home"));
  }
  const completeSignup = useCallback(async () => {
    const me = await api<Session>("auth/me/");
    if (!me.user || needsSignupCompletion(me)) throw new Error("가입 상태를 다시 확인해 주세요.");
    setSession(me);
    setSignupRequired(false);
    // 동의 gate 때문에 시작되지 않았거나 취소된 채널 조회도 재개한다.
    setChannelRetry((v) => v + 1);
  }, []);

  if (signupRequired || needsSignupCompletion(session))
    return (
      <SignupCompletion
        role="creator"
        onCompleted={completeSignup}
        initialSession={
          signupRequired && session ? { ...session, legal_state: undefined } : session
        }
        next={
          typeof window === "undefined" ? "/" : window.location.pathname + window.location.search
        }
      />
    );
  if (!session)
    return (
      <>
        <PostHogSync analyticsId={null} surface="influencer" role={null} />
        <SessionLoading
          error={ready ? error : undefined}
          label="로그인 상태를 확인하고 있습니다…"
        />
      </>
    );
  const gated = needsCreatorVerification(session);
  const showOnboarding = needsMatchingOnboarding(session, {
    ready,
    connecting,
  });
  function manageActions(c: Channel) {
    return (
      <div className="channel-manage-actions">
        <DataSharing
          key={`${session!.csrf_token}:${c.id}`}
          channelId={c.id}
          csrf={session!.csrf_token}
        />
        {c.status !== "CONNECTED" ? (
          <OAuthForm
            csrf={session!.csrf_token}
            configured={session!.oauth_configured}
            mode="reconnect"
            channelId={c.id}
            label="다시 연결"
            compact
          />
        ) : null}
      </div>
    );
  }
  const pitchChannels = channels.filter((c) => c.status === "CONNECTED" && c.eligible_for_pitch);
  const proposalChannelPicker =
    pitchChannels.length > 1 ||
    (pitchChannels.length > 0 && !pitchChannels.some((c) => c.id === selected));
  return (
    <DiscoverySummaryProvider
      key={session.csrf_token}
      scope={session.csrf_token}
      initial={session.discovery_summary}
      initialSearch={initialSearch}
      proposalChannelPicker={proposalChannelPicker}
    >
      <AppShell
        mobileHeader={
          tab === "workspace" && threadId && roomMenuThread === threadId ? false : undefined
        }
        mainHomeUrl={mainHomeUrl}
        contextFallback={
          tab === "market" || tab === "home" ? (
            <>
              <div className="chat-detail-heading">
                <h2>{tab === "market" ? "광고주 둘러보기" : "광고주 분석"}</h2>
              </div>
              <div className="chat-tool-body">
                {tab === "market" ? <AdvertiserOverviewLoading /> : <HomeAnalysisLoading />}
              </div>
            </>
          ) : undefined
        }
        alert={error}
        chrome={
          session.user && !gated && !showOnboarding && !connecting
            ? {
                role: "creator",
                ready,
                userName: session.user.name,
                identityName: identity ? channelTitle(identity) : undefined,
                identityLoading: !channelsReady,
                avatarUrl: identity?.metadata.thumbnail || undefined,
                busy,
                onLogout: () => void act("auth/logout/", {}, true),
                navigation: connecting ? undefined : { value: tab, onChange: selectNavigation },
              }
            : undefined
        }
        panel={
          session.user && !gated && !showOnboarding && !connecting ? (
            <ChatPanelList
              workspace={chatWorkspace}
              currentId={threadId}
              onOpenThread={openThread}
            />
          ) : undefined
        }
      >
        <PostHogSync
          analyticsId={session.analytics_id ?? null}
          surface="influencer"
          role={session.user ? "creator" : null}
          analyticsAllowed={session.legal_state?.analytics_allowed}
        />
        {!session.user ? (
          <RoleEntry
            mainHomeUrl={mainHomeUrl}
            csrf={session.csrf_token}
            configured={session.kakao_configured}
            unified={session.unified_auth}
          />
        ) : !ready ? (
          session.verified && !connecting ? (
            <ConsolePanelLoading
              side="creator"
              tab={tab}
              sub={sub}
              channelCount={channels.length}
              period={Number(period)}
              onCloseManage={() => replaceSub(detailReturn.current)}
            />
          ) : (
            <LoadingBlock tall label="콘솔을 불러오고 있습니다…" />
          )
        ) : showOnboarding ? (
          <CreatorOnboarding
            channels={channels}
            channelId={onboardingChannelId(channels, selected)}
            channelsLoading={!channelsReady}
            channelError={channelError}
            onRetryChannels={() => {
              setChannelError("");
              setChannelRetry((v) => v + 1);
            }}
            csrf={session.csrf_token}
            busy={busy}
            onChannelChange={changeChannel}
            onSaved={refreshSession}
            onLogout={() => void act("auth/logout/", {}, true)}
          />
        ) : !channelsReady && !gated && !connecting && tab === "channel" ? (
          channelError ? (
            <div className="notice" role="alert">
              {channelError}
              <button
                className="inline-action"
                onClick={() => {
                  setChannelError("");
                  setChannelRetry((v) => v + 1);
                }}
              >
                다시 불러오기
              </button>
            </div>
          ) : (
            <ConsolePanelLoading
              side="creator"
              tab={tab}
              sub={sub}
              channelCount={channels.length}
              period={Number(period)}
              onCloseManage={() => replaceSub(detailReturn.current)}
            />
          )
        ) : gated && !connecting ? (
          <CreatorVerificationGate
            csrf={session.csrf_token}
            configured={session.oauth_configured}
            reconnectOnly={channels.length > 0}
            busy={busy}
            onLogout={() => void act("auth/logout/", {}, true)}
          />
        ) : (
          <>
            {!session.oauth_configured && tab === "channel" && sub === "manage" ? (
              <div className="setup-notice">{message("OAUTH_NOT_CONFIGURED")}</div>
            ) : null}
            {connecting ? (
              <EnrollmentLayout
                role="creator"
                step={1}
                headline={["어떤 채널로", "시작할까요?"]}
                lead="다른 채널은 나중에 더 연결할 수 있어요."
              >
                <div className="ph-no-capture">
                  {channelsReady ? (
                    <span className="enrollment-status">채널 {pending.length}개를 찾았어요</span>
                  ) : null}
                  <h1>연결할 채널을 골라 주세요</h1>
                  <p className="enrollment-description">
                    고른 채널의 정보만 읽기 전용으로 가져와요.
                  </p>
                  {channelError ? (
                    <div className="notice" role="alert">
                      {channelError}
                      <button
                        type="button"
                        className="inline-action"
                        onClick={() => {
                          setChannelError("");
                          setChannelRetry((v) => v + 1);
                        }}
                      >
                        다시 불러오기
                      </button>
                    </div>
                  ) : !channelsReady ? (
                    <LoadingBlock label="연결할 채널을 확인하고 있습니다…" />
                  ) : null}
                  {pending.map((c) => (
                    <label className="channel-choice" key={c.youtube_id}>
                      <input
                        type="checkbox"
                        className="check"
                        disabled={busy}
                        checked={checked.includes(c.youtube_id)}
                        onChange={(e) =>
                          setChecked((previous) =>
                            e.target.checked
                              ? [...previous, c.youtube_id]
                              : previous.filter((id) => id !== c.youtube_id),
                          )
                        }
                      />
                      <IdentityAvatar src={c.thumbnail} name={c.title} />
                      <span>
                        <strong>{c.title}</strong>
                        <small>YouTube</small>
                      </span>
                    </label>
                  ))}
                  <button
                    className="button primary enrollment-primary"
                    disabled={busy || !channelsReady || !!channelError || !checked.length}
                    onClick={() =>
                      void act("channels/connection/confirm/", { channel_ids: checked }, true)
                    }
                  >
                    {busy ? "연결 중…" : "선택한 채널 연결하기"}
                  </button>
                  <div className="enrollment-secondary">
                    <a className="enrollment-link" href="/">
                      연결 취소하고 돌아가기
                    </a>
                  </div>
                </div>
              </EnrollmentLayout>
            ) : (
              <>
                {tab === "home" ? (
                  <CreatorHome
                    key={session.csrf_token}
                    csrf={session.csrf_token}
                    channels={channels}
                    channelsReady={channelsReady}
                    chats={chatWorkspace.items}
                    onOpenThread={openThread}
                    onOpenAdvertiser={openAdvertiser}
                    onMarket={() => setTab("market")}
                    onConfigureChannel={(channelId) => {
                      setSelected(channelId);
                      setTab("channel");
                      replaceSub("profile");
                    }}
                    onConnectChannel={() => {
                      setTab("channel");
                      replaceSub("manage");
                    }}
                  />
                ) : null}
                {tab === "workspace" ? (
                  <ChatMain
                    side="creator"
                    channels={channels}
                    workspace={chatWorkspace}
                    csrf={session.csrf_token}
                    onChanged={loadWorkspace}
                    onOpenThread={openThread}
                    onProfile={() => {
                      setTab("channel");
                      replaceSub("profile");
                    }}
                    onMarket={() => setTab("market")}
                    onRoomMenuChange={reportRoomMenu}
                  />
                ) : null}
                {tab === "market" ? (
                  <CompanyList
                    key={session.csrf_token}
                    channels={channels}
                    channelsLoading={!channelsReady}
                    channelError={channelError}
                    onRetryChannels={() => {
                      setChannelError("");
                      setChannelRetry((v) => v + 1);
                    }}
                    selectedChannel={selected}
                    csrf={session.csrf_token}
                    onChanged={loadWorkspace}
                    onOpenThread={openThread}
                    onConnectChannel={() => {
                      setTab("channel");
                      replaceSub("manage");
                    }}
                    onConfigureChannel={(channelId) => {
                      setSelected(channelId);
                      setTab("channel");
                      replaceSub("profile");
                    }}
                  />
                ) : null}

                {tab === "channel" ? (
                  <div className="creator-channel-view">
                    <ConsolePageHeader
                      title="채널"
                      description="내 채널의 성과와 시청자를 확인하고 협업 조건을 관리하세요."
                    />
                    {channel ? (
                      <section className="channel-summary">
                        <div>
                          <div className="channel-identity">
                            <IdentityAvatar
                              src={channel.metadata.thumbnail}
                              name={channelTitle(channel)}
                            />
                            <h2>
                              {channel.youtube_id ? (
                                <a
                                  className="channel-title-link"
                                  href={`https://www.youtube.com/channel/${encodeURIComponent(channel.youtube_id)}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  aria-label={`${channelTitle(channel)} · YouTube 채널 열기`}
                                >
                                  {channelTitle(channel)} <span aria-hidden="true">↗</span>
                                </a>
                              ) : (
                                channelTitle(channel)
                              )}
                            </h2>
                          </div>
                          <p className="channel-meta">
                            <span>{channelStatusLabel(channel)}</span>
                            <span>
                              · 구독자{" "}
                              {channel.metadata.subscriber_count == null
                                ? "비공개 또는 미제공"
                                : `${number(channel.metadata.subscriber_count)}명`}
                            </span>
                            <span>· 공개 영상 {number(channel.metadata.video_count)}개</span>
                          </p>
                        </div>
                        <div className="channel-header-actions">
                          <button
                            className="button quiet"
                            type="button"
                            onClick={() => openSection("manage")}
                          >
                            채널 관리
                          </button>
                        </div>
                      </section>
                    ) : null}
                    <div className="channel-navigation">
                      {channels.length === 1 ? (
                        <div className="channel-single-identity">
                          <span>채널</span>
                          <strong>
                            {channel ? channelTitle(channel) : channelOptions[0]?.label}
                          </strong>
                        </div>
                      ) : (
                        <Select
                          id="channel-picker"
                          inlineLabel="채널"
                          value={selected}
                          onChange={changeChannel}
                          options={channelOptions}
                          disabled={channels.length <= 1}
                        />
                      )}
                      <Tabs
                        label="채널 메뉴"
                        value={sub === "videos" || sub === "manage" ? "overview" : sub}
                        onChange={openSection}
                        items={[
                          { key: "overview", label: "성과" },
                          { key: "audience", label: "시청자" },
                          { key: "profile", label: "협업 설정" },
                        ]}
                      />
                    </div>
                    <TabPanel
                      label="채널 메뉴"
                      value={sub === "videos" || sub === "manage" ? "overview" : sub}
                    >
                      {sub === "profile" ? (
                        channel ? (
                          <CreatorMatching
                            key={`${session.csrf_token}:${selected}`}
                            channelId={selected}
                            csrf={session.csrf_token}
                            channelStatus={channel.status}
                            reconnectAction={
                              <OAuthForm
                                csrf={session.csrf_token}
                                configured={session.oauth_configured}
                                mode="reconnect"
                                channelId={channel.id}
                                label="채널 다시 연결"
                              />
                            }
                            onChanged={async () => {
                              const list = await api<{ channels: Channel[] }>("channels/");
                              setChannels(list.channels);
                              dashboards.current.clear();
                              videoCache.current.clear();
                              await loadWorkspace();
                            }}
                          />
                        ) : (
                          <EmptyState
                            title="채널 연결"
                            description="YouTube 채널을 연결하면 조건을 등록할 수 있습니다."
                            actions={
                              <OAuthForm
                                csrf={session.csrf_token}
                                configured={session.oauth_configured}
                                label="YouTube 채널 연결"
                              />
                            }
                          />
                        )
                      ) : null}
                      {sub === "manage" ? (
                        <Modal
                          title="채널 관리"
                          variant="sheet"
                          onClose={() => replaceSub(detailReturn.current)}
                        >
                          <section className="channel-manage-panel">
                            {channel ? (
                              <div className="channel-manage-primary">
                                <div className="channel-identity">
                                  <IdentityAvatar
                                    src={channel.metadata.thumbnail}
                                    name={channelTitle(channel)}
                                  />
                                  <div>
                                    <h3>{channelTitle(channel)}</h3>
                                    <p>{channelStatusLabel(channel)}</p>
                                  </div>
                                </div>
                                {channel.metadata.description ? (
                                  <p className="channel-manage-description">
                                    {channel.metadata.description}
                                  </p>
                                ) : null}
                                <dl>
                                  <div>
                                    <dt>채널 전체 누적 조회수</dt>
                                    <dd>{number(channel.metadata.view_count)}회</dd>
                                  </div>
                                  <div>
                                    <dt>공개 통계</dt>
                                    <dd>
                                      {channel.metadata_at
                                        ? `${dateLabel(channel.metadata_at)} 갱신`
                                        : "아직 수집되지 않음"}
                                    </dd>
                                  </div>
                                </dl>
                                {manageActions(channel)}
                              </div>
                            ) : null}
                            {otherChannels.length ? (
                              <div className="channel-manage-list">
                                <h3>다른 연결 채널</h3>
                                {otherChannels.map((c) => (
                                  <div className="channel-manage-row" key={c.id}>
                                    <div className="channel-identity">
                                      <IdentityAvatar
                                        src={c.metadata.thumbnail}
                                        name={channelTitle(c)}
                                      />
                                      <div>
                                        <h4>{channelTitle(c)}</h4>
                                        <p>{channelStatusLabel(c)}</p>
                                      </div>
                                    </div>
                                    {manageActions(c)}
                                  </div>
                                ))}
                              </div>
                            ) : null}
                            <div className="channel-manage-add">
                              <OAuthForm
                                csrf={session.csrf_token}
                                configured={session.oauth_configured}
                                mode="add"
                                label="YouTube 채널 추가"
                                compact
                              />
                            </div>
                          </section>
                        </Modal>
                      ) : null}
                      {!["profile", "manage"].includes(sub) ? (
                        !channel ? (
                          <EmptyState
                            title="채널 연결"
                            description="YouTube 채널을 연결하면 성과와 시청자를 확인할 수 있습니다."
                            actions={
                              <OAuthForm
                                csrf={session.csrf_token}
                                configured={session.oauth_configured}
                                label="YouTube 채널 연결"
                              />
                            }
                          />
                        ) : (
                          <>
                            {channel.status !== "CONNECTED" ? (
                              <div className="reconnect-notice">
                                <p>
                                  {channel.status === "PAUSED"
                                    ? "저장된 YouTube 데이터를 삭제하고 수집을 중단했습니다. 다시 분석하려면 채널을 연결해 주세요."
                                    : message("REAUTH_REQUIRED")}
                                </p>
                                <OAuthForm
                                  csrf={session.csrf_token}
                                  configured={session.oauth_configured}
                                  mode="reconnect"
                                  channelId={channel.id}
                                  label="채널 다시 연결"
                                />
                              </div>
                            ) : null}
                            {sub === "videos" ? (
                              <>
                                {dataError ? (
                                  <div className="notice" role="alert">
                                    {dataError}
                                    <button
                                      className="inline-action"
                                      onClick={() => setDataRetry((v) => v + 1)}
                                    >
                                      다시 불러오기
                                    </button>
                                  </div>
                                ) : null}
                                {!dataError || (videosReady && videoChannel === selected) ? (
                                  <PublicVideos
                                    key={selected}
                                    loading={videoChannel !== selected || !videosReady}
                                    collectedAt={channel.last_synced_at}
                                    videos={videoChannel === selected ? videos : []}
                                    hasMore={videoChannel === selected && videosHasMore}
                                    loadingMore={videosLoadingMore}
                                    onLoadMore={() => void loadMoreVideos()}
                                    onBack={() => replaceSub(detailReturn.current)}
                                  />
                                ) : null}
                              </>
                            ) : (
                              <>
                                <div className="dashboard-toolbar">
                                  <div className="dashboard-controls">
                                    <Segmented
                                      label="분석 기간"
                                      value={period}
                                      onChange={(next) => {
                                        setPeriod(next);
                                        channelEvent("channel_period_changed", { period: next });
                                      }}
                                      options={CHANNEL_PERIODS}
                                    />
                                  </div>
                                  <ChannelSyncStatus
                                    report={summary}
                                    pending={!summary && !activeDashboard && !dataError}
                                    syncing={syncing}
                                  />
                                </div>
                                {sync.error_code ? (
                                  <div className="notice">{message(sync.error_code)}</div>
                                ) : null}
                                {dataError ? (
                                  <div className="notice" role="alert">
                                    {dataError}
                                    <button
                                      className="inline-action"
                                      onClick={() => setDataRetry((v) => v + 1)}
                                    >
                                      다시 불러오기
                                    </button>
                                  </div>
                                ) : null}
                                {!activeDashboard && !dataError ? (
                                  <ChannelReportsLoading
                                    audience={sub === "audience"}
                                    summary={summary}
                                  />
                                ) : !activeDashboard ? null : (
                                  <div aria-busy={loading || undefined}>
                                    {sub === "overview" ? (
                                      <PerformanceReports
                                        reports={reports}
                                        videos={activeDashboard?.top_videos || []}
                                        onOpenVideos={() => openSection("videos")}
                                      />
                                    ) : (
                                      <AudienceReports reports={reports} />
                                    )}
                                  </div>
                                )}
                              </>
                            )}
                          </>
                        )
                      ) : null}
                    </TabPanel>
                  </div>
                ) : null}
                {tab === "settings" ? (
                  <CreatorSettings
                    key={session.csrf_token}
                    csrf={session.csrf_token}
                    legalState={session.legal_state}
                    onLegalChanged={() => {
                      clearApiReads();
                      void api<Session>("auth/me/")
                        .then(setSession)
                        .catch((error) => setError(message(error.message)));
                    }}
                    contact={session.contact}
                    userName={session.user.name}
                    busy={busy || emailBusy}
                    onToggleEmail={(enabled) => void toggleEmail(enabled)}
                    onLogout={() => void act("auth/logout/", {}, true)}
                    onWithdraw={() => void withdraw()}
                  />
                ) : null}
              </>
            )}
          </>
        )}
      </AppShell>
    </DiscoverySummaryProvider>
  );
}
