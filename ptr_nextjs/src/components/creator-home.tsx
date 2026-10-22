"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { HOME_CATEGORY_OPTIONS } from "@/lib/home-categories";
import { advertiserPageSize } from "@/lib/advertiser-params";
import { number, type Channel } from "@/lib/creator-api";
import {
  type Advertiser,
  type CreatorHomeFeed,
  type CreatorHomeInsights,
  type CreatorHomeTopics,
  type PplVideo,
  type VideoAdvertiser,
} from "@/lib/matching-api";
import {
  HOME_FEED_PATH,
  HOME_INSIGHTS_PATH,
  HOME_TOPICS_PATH,
  INSIGHTS_CACHE_AGE,
  homeVideosPath,
  peekDiscovery,
  prefetchDiscovery,
  readDiscovery,
} from "@/lib/discovery-data";
import { useDiscoveryData } from "./use-discovery-data";
import { useDiscoverySummary } from "./discovery-summary-provider";
import type { RoomItem } from "@/lib/chat-summary";
import { AdvertiserDetail } from "./advertiser-detail";
import { ContextPanel } from "./chat-detail-panel";
import { PplVideoDetail } from "./ppl-video-detail";
import { PplVideoCard } from "./ppl-video-card";
import { LoadingCount } from "./loading-state";
import { HomeVideoPlaceholders, HomeVideoSlots, HomeTitle } from "./home-loading-parts";
import { HomeCategoryFilters } from "./home-category-filters";
import { HomeMarketAnalysis } from "./home-market-analysis";
import { HomeVideoFilters } from "./home-video-filters";
import { hasHomeVideoFilters, readHomeVideoFilters } from "@/lib/home-video-params";
import { usePanelPerformance } from "./use-panel-performance";
import { useHomeLoadPerformance } from "./use-home-load-performance";
import { useBetaPreview } from "./beta-context";

type Props = {
  csrf: string;
  channels: Channel[];
  channelsReady: boolean;
  chats: RoomItem[];
  onOpenThread: (id: string) => void;
  onOpenAdvertiser: (id: string, propose: boolean) => void;
  onMarket: () => void;
  onConfigureChannel: (id: string) => void;
  onConnectChannel: () => void;
};

const STALE_HOURS = 36;

function updatedLabel(value: string) {
  return new Date(value).toLocaleString("ko-KR", {
    timeZone: "Asia/Seoul",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function todoItems(chats: RoomItem[]) {
  return chats
    .filter((item) => item.section !== "history" && (item.mine || item.dDayUrgent || item.unread))
    .sort((a, b) => Number(b.dDayUrgent) - Number(a.dDayUrgent) || b.unread - a.unread)
    .slice(0, 3);
}

function readSelected() {
  return typeof window === "undefined"
    ? ""
    : new URLSearchParams(window.location.search).get("advertiser") || "";
}

function readFilters() {
  const params = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
  return readHomeVideoFilters(params);
}

export function CreatorHome({
  csrf,
  channels,
  channelsReady,
  chats,
  onOpenThread,
  onOpenAdvertiser,
  onMarket,
  onConfigureChannel,
  onConnectChannel,
}: Props) {
  const beta = useBetaPreview();
  const [batchSize, setBatchSize] = useState(advertiserPageSize);
  const [visibleCount, setVisibleCount] = useState(advertiserPageSize);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 600px)");
    const sync = () => {
      const next = advertiserPageSize();
      setBatchSize(next);
      setVisibleCount((current) => Math.ceil(current / next) * next);
    };
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  const [retry, setRetry] = useState(0);
  const [videosRetry, setVideosRetry] = useState(0);
  const videosAttempt = useRef(videosRetry);
  const [analysisRetry, setAnalysisRetry] = useState(0);
  const [detailRetry, setDetailRetry] = useState(0);
  const [filter, setFilter] = useState(() => readFilters());
  const filtered = hasHomeVideoFilters(filter);
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const media = window.matchMedia("(min-width: 921px)");
    const sync = () => setWide(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);
  const [topicsRetry, setTopicsRetry] = useState(0);
  const summary = useDiscoverySummary();
  const filterCount = useDiscoveryData<{ total: number }>(
    filtered ? `${homeVideosPath(filter.q, filter.topic, 0, filter)}&counts_only=1` : null,
    csrf,
    videosRetry,
  );
  const { data, error } = useDiscoveryData<CreatorHomeFeed>(
    filtered ? null : HOME_FEED_PATH,
    csrf,
    retry,
  );
  const { data: topics, error: topicsError } = useDiscoveryData<CreatorHomeTopics>(
    HOME_TOPICS_PATH,
    csrf,
    topicsRetry,
    INSIGHTS_CACHE_AGE,
  );
  const [selected, setSelected] = useState(readSelected);
  const [video, setVideo] = useState<{
    item: PplVideo;
    advertisers: VideoAdvertiser[];
    origin: HTMLElement;
  } | null>(null);
  const [query, setQuery] = useState(filter.q);
  const [offset, setOffset] = useState(0);
  const [results, setResults] = useState<{ videos: PplVideo[]; total?: number } | null>(() =>
    hasHomeVideoFilters(filter)
      ? (peekDiscovery(homeVideosPath(filter.q, filter.topic, 0, filter), csrf) ?? null)
      : null,
  );
  const [videosLoading, setVideosLoading] = useState(filtered && !results);
  const [videosError, setVideosError] = useState("");
  const primaryReady = filtered || offset ? !!results : !!data;
  // Hidden mobile analysis waits; failed topics may need the older combined response.
  const { data: insights, error: insightsError } = useDiscoveryData<CreatorHomeInsights>(
    primaryReady && (wide || analysisOpen || !!topicsError) ? HOME_INSIGHTS_PATH : null,
    csrf,
    analysisRetry,
    INSIGHTS_CACHE_AGE,
  );
  const [queryHint, setQueryHint] = useState("");
  const searchInput = useRef<HTMLInputElement>(null);
  const feedTitle = useRef<HTMLHeadingElement>(null);
  const focusAfterFilter = useRef(false);
  useLayoutEffect(() => {
    if (!focusAfterFilter.current) return;
    focusAfterFilter.current = false;
    feedTitle.current?.focus({ preventScroll: true });
    feedTitle.current?.scrollIntoView({ block: "nearest" });
  }, [filter, analysisOpen]);
  const { data: detailData, error: detailError } = useDiscoveryData<{ advertiser: Advertiser }>(
    selected ? `matching/advertisers/${selected}/` : null,
    csrf,
    detailRetry,
  );
  const detail = detailData?.advertiser;
  const [openedFrom, setOpenedFrom] = useState<HTMLElement | null>(null);
  useEffect(() => {
    const clear = () => {
      setVideo(null);
      setSelected("");
      setOpenedFrom(null);
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => window.removeEventListener("porturun:access-reset", clear);
  }, []);
  const previousSelection = useRef(selected);
  const [viewedAt] = useState(Date.now);
  const stale =
    !!data?.updated_at &&
    viewedAt - new Date(data.updated_at).getTime() > STALE_HOURS * 60 * 60 * 1000;
  useLayoutEffect(() => {
    // PC 레일은 닫혀도 유지된다. 뒤로 가기가 선택을 지운 뒤 원래 카드로 초점을 돌린다.
    if (previousSelection.current && !selected && !video && openedFrom?.isConnected)
      openedFrom.focus({ preventScroll: true });
    previousSelection.current = selected;
  }, [selected, openedFrom, video]);
  useEffect(() => {
    const sync = () => {
      setVideo(null);
      const nextSelected = readSelected();
      if (nextSelected !== selected) {
        setSelected(nextSelected);
      }
      const next = readFilters();
      if (JSON.stringify(next) !== JSON.stringify(filter)) {
        setFilter(next);
        setQuery(next.q);
        setOffset(0);
        setVisibleCount(advertiserPageSize());
        const cached = peekDiscovery<{ videos: PplVideo[]; total: number }>(
          homeVideosPath(next.q, next.topic, 0, next),
          csrf,
        );
        setResults(cached ?? null);
        setVideosError("");
        setVideosLoading(hasHomeVideoFilters(next) && !cached);
      }
    };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [filter, selected, csrf]);
  useEffect(() => {
    if (!hasHomeVideoFilters(filter) && !offset) return;
    const force = videosAttempt.current !== videosRetry;
    videosAttempt.current = videosRetry;
    const controller = new AbortController();
    void readDiscovery<{ videos: PplVideo[]; total: number }>(
      homeVideosPath(filter.q, filter.topic, offset, filter),
      csrf,
      controller.signal,
      undefined,
      force,
    )
      .then((next) => {
        if (controller.signal.aborted) return;
        setResults((previous) => ({
          videos: offset
            ? [
                ...(previous?.videos || []).filter(
                  (item) => !next.videos.some((row) => row.url === item.url),
                ),
                ...next.videos,
              ]
            : next.videos,
          total: next.total,
        }));
        setVideosLoading(false);
        setVideosError("");
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setVideosError(e.message);
          setVideosLoading(false);
        }
      });
    const clear = () => {
      controller.abort();
      setResults(null);
      setVideosError("접근 권한을 확인한 뒤 다시 불러와 주세요.");
      setVideosLoading(false);
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      controller.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [filter, offset, csrf, videosRetry]);
  const feedError = filtered || offset ? videosError : error;
  const feedLoading = filtered || offset ? videosLoading : !data && !error;
  usePanelPerformance("influencer", "home", primaryReady && !feedLoading && !feedError);
  useHomeLoadPerformance(filter, offset, feedLoading, primaryReady, feedError);
  const [slowRequest, setSlowRequest] = useState<{
    filter: typeof filter;
    offset: number;
    videosRetry: number;
    retry: number;
  } | null>(null);
  const slow =
    slowRequest?.filter === filter &&
    slowRequest.offset === offset &&
    slowRequest.videosRetry === videosRetry &&
    slowRequest.retry === retry;
  useEffect(() => {
    if (!feedLoading) return;
    const timer = window.setTimeout(
      () => setSlowRequest({ filter, offset, videosRetry, retry }),
      5000,
    );
    return () => window.clearTimeout(timer);
  }, [feedLoading, filter, offset, videosRetry, retry]);

  function openVideo(item: PplVideo, advertisers: VideoAdvertiser[], origin: HTMLElement) {
    setOpenedFrom(origin);
    setVideo({ item, advertisers, origin });
    setSelected("");
    const url = new URL(window.location.href);
    url.searchParams.delete("advertiser");
    window.history.replaceState({ ...window.history.state, homeDetails: false }, "", url);
  }
  function select(id: string, origin: HTMLElement) {
    setVideo(null);
    if (id === selected) return;
    setOpenedFrom(origin);
    const url = new URL(window.location.href);
    url.searchParams.set("advertiser", id);
    if (window.history.state?.homeDetails)
      window.history.replaceState(window.history.state, "", url);
    else window.history.pushState({ ...window.history.state, homeDetails: true }, "", url);
    setSelected(id);
  }
  function close() {
    if (video) {
      setVideo(null);
      if (video.origin.isConnected) video.origin.focus({ preventScroll: true });
      return;
    }
    if (window.history.state?.homeDetails) {
      window.history.back();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.delete("advertiser");
    window.history.replaceState(window.history.state, "", url);
    setSelected("");
  }

  function applyFilter(q: string, topic: string, selection = filter) {
    const next = { ...selection, q, topic };
    focusAfterFilter.current = analysisOpen;
    const url = new URL(window.location.href);
    for (const [key, value] of [
      ["home_q", q],
      ["home_topic", topic],
      ["home_ordering", next.ordering === "latest" ? "" : next.ordering],
      ["home_days", next.days === "all" ? "" : next.days],
    ]) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    window.history.pushState({ ...window.history.state, homeDetails: false }, "", url);
    setFilter(next);
    setQuery(q);
    setOffset(0);
    setVisibleCount(batchSize);
    const cached = peekDiscovery<{ videos: PplVideo[]; total: number }>(
      homeVideosPath(q, topic, 0, next),
      csrf,
    );
    setResults(hasHomeVideoFilters(next) ? (cached ?? null) : null);
    setVideosError("");
    setVideosLoading(hasHomeVideoFilters(next) && !cached);
    setAnalysisOpen(false);
  }
  function retryFeed() {
    if (filtered || offset) {
      setVideosLoading(true);
      setVideosRetry((value) => value + 1);
    } else setRetry((value) => value + 1);
  }
  const items = results?.videos || (!filtered ? data?.feed.items || [] : []);
  const total =
    results?.total ??
    filterCount.data?.total ??
    (!filtered
      ? (summary?.market.videos ?? data?.total ?? insights?.market?.videos ?? data?.market?.videos)
      : !filter.q && filter.days === "all" && filter.topic.startsWith("category:")
        ? summary?.categories.find((row) => `category:${row.id}` === filter.topic)?.videos
        : undefined);
  const hasMore =
    items.length > visibleCount ||
    (total !== undefined ? items.length < total : !filtered && !!data?.has_more);
  // A previous server may return the combined home response for analysis and
  // lack the new topics route. Current slots use only the independent response.
  const categories = summary?.categories ?? topics?.categories ?? insights?.market?.categories;
  const legacyTopics = topics?.topics ?? insights?.market?.topics;
  const topicsLoading = !categories && !legacyTopics && !topicsError;
  const topicsFailure = categories || legacyTopics ? "" : topicsError;
  const retryTopics = () => setTopicsRetry((value) => value + 1);
  const analysis = (idPrefix: string) => (
    <HomeMarketAnalysis
      csrf={csrf}
      idPrefix={idPrefix}
      market={insights?.market}
      categories={categories}
      legacyTopics={legacyTopics}
      topicsLoading={topicsLoading}
      topicsError={topicsFailure}
      onRetryTopics={retryTopics}
      loading={!insights && !insightsError}
      error={insightsError}
      onRetry={() => setAnalysisRetry((value) => value + 1)}
      onSelect={select}
      onTopic={(topic) => applyFilter("", topic)}
      activeTopic={filter.topic}
    />
  );
  const fieldLabel = (categories ?? HOME_CATEGORY_OPTIONS).find(
    (row) => `category:${row.id}` === filter.topic,
  )?.label;
  const topicLabel =
    fieldLabel || (filter.topic.startsWith("category:") ? "선택한 분야" : filter.topic);
  const todo = todoItems(chats);
  const connected = channels.filter((channel) => channel.status === "CONNECTED");
  const ready = connected.some((channel) => channel.eligible_for_pitch);
  return (
    <section className="creator-home" aria-label="홈">
      <HomeTitle onMarket={onMarket} />
      {!filtered && (!data || (stale && data.updated_at)) ? (
        <span className="sr-only" role="status">
          {!data
            ? error
              ? "영상을 불러오지 못했어요"
              : "불러오는 중…"
            : `갱신이 늦어지고 있어요 · 마지막 ${updatedLabel(data.updated_at!)}`}
        </span>
      ) : null}

      <form
        className="home-search"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          const submittedQuery = searchInput.current?.value.trim() ?? query.trim();
          if (submittedQuery) {
            setQueryHint("");
            applyFilter(submittedQuery, filter.topic);
          } else {
            setQueryHint("검색어를 입력해 주세요");
            searchInput.current?.focus();
          }
        }}
      >
        <label className="filter-keyword">
          <span className="sr-only">광고주, 제품, 채널로 찾아보기</span>
          <input
            ref={searchInput}
            value={query}
            maxLength={120}
            aria-describedby={queryHint ? "home-search-hint" : undefined}
            onChange={(event) => {
              setQuery(event.target.value);
              setQueryHint("");
            }}
            placeholder="광고주, 제품, 채널로 찾아보기"
          />
        </label>
        <button className="button quiet" type="submit">
          검색
        </button>
        {queryHint ? (
          <p className="home-search-hint" id="home-search-hint" role="status">
            {queryHint}
          </p>
        ) : null}
      </form>

      <HomeCategoryFilters
        categories={categories}
        legacyTopics={legacyTopics}
        loading={topicsLoading}
        error={topicsFailure}
        onRetry={retryTopics}
        topic={filter.topic}
        query={filter.q}
        onSelect={applyFilter}
        onPrefetch={(topic) => prefetchDiscovery(homeVideosPath(filter.q, topic, 0, filter), csrf)}
      />
      <div className="home-mobile-analysis">
        <button
          className="button quiet"
          type="button"
          aria-expanded={analysisOpen}
          aria-controls="home-mobile-analysis-content"
          onClick={() => setAnalysisOpen((value) => !value)}
        >
          광고주 분석 {analysisOpen ? "접기" : "보기"}
        </button>
        {analysisOpen ? <div id="home-mobile-analysis-content">{analysis("mobile")}</div> : null}
      </div>
      <section className="home-section" aria-labelledby="home-feed-title" aria-busy={feedLoading}>
        <HomeVideoFilters
          ordering={filter.ordering}
          days={filter.days}
          onChange={(ordering, days) =>
            applyFilter(filter.q, filter.topic, { ...filter, ordering, days })
          }
        />
        <div className="home-section-head">
          <h3 ref={feedTitle} id="home-feed-title" tabIndex={-1}>
            {filter.q
              ? `${fieldLabel ? `${fieldLabel} 분야의 ` : ""}“${filter.q}” 검색 결과`
              : filter.topic
                ? `${topicLabel} PPL 영상`
                : filter.ordering === "views"
                  ? "조회수 높은 PPL 영상"
                  : "최근 PPL 영상"}
          </h3>
          {total !== undefined || (!feedError && feedLoading) ? (
            <span
              role="status"
              className="home-feed-status"
              title={
                stale && data?.updated_at
                  ? `갱신이 늦어지고 있어요 · 마지막 ${updatedLabel(data.updated_at)}`
                  : undefined
              }
            >
              {total !== undefined ? (
                `${number(total)}편`
              ) : feedLoading ? (
                <>
                  <LoadingCount />
                  <span className="sr-only">
                    {slow ? "조금 더 걸리고 있어요…" : "영상을 불러오는 중…"}
                  </span>
                </>
              ) : stale && !filtered ? (
                "갱신 지연"
              ) : (
                `${number(total)}편`
              )}
            </span>
          ) : null}
          {filter.q || filter.topic ? (
            <button
              className="button quiet home-utility-action"
              type="button"
              onClick={() => applyFilter("", "")}
            >
              전체 영상 보기
            </button>
          ) : null}
        </div>
        {items.length && feedError ? (
          <p className="notice" role="alert">
            {feedError}{" "}
            <button className="button quiet home-utility-action" onClick={retryFeed}>
              다시 불러오기
            </button>
          </p>
        ) : null}
        {!items.length && feedLoading ? (
          <HomeVideoPlaceholders count={batchSize} />
        ) : !items.length ? (
          <div className="home-feed-message-slot">
            <HomeVideoPlaceholders count={batchSize} reserve />
            {feedError ? (
              <p className="notice home-feed-message" role="alert">
                {feedError}{" "}
                <button className="button quiet home-utility-action" onClick={retryFeed}>
                  다시 불러오기
                </button>
              </p>
            ) : (
              <p className="home-empty home-feed-message">
                {filtered
                  ? "조건에 맞는 PPL 영상이 없어요. 게시 기간을 넓히거나 검색·분야 조건을 바꿔 보세요."
                  : "공개된 PPL 영상이 아직 없어요. 확인된 영상이 준비되면 이곳에 표시돼요."}
              </p>
            )}
          </div>
        ) : (
          <ul className="home-feed">
            {items.slice(0, visibleCount).map((item, index) => (
              <PplVideoCard
                key={item.video_id || item.url}
                item={item}
                selectedAdvertiserId={selected}
                onSelect={select}
                onOpenVideo={openVideo}
                compact
                priority={index < 3}
              />
            ))}
            <HomeVideoSlots count={Math.max(0, visibleCount - items.length)} reserve />
          </ul>
        )}
        {hasMore && !videosError ? (
          <button
            className="button quiet home-load-more"
            type="button"
            disabled={videosLoading}
            onPointerEnter={() =>
              visibleCount >= items.length &&
              prefetchDiscovery(homeVideosPath(filter.q, filter.topic, items.length, filter), csrf)
            }
            onFocus={() =>
              visibleCount >= items.length &&
              prefetchDiscovery(homeVideosPath(filter.q, filter.topic, items.length, filter), csrf)
            }
            onClick={() => {
              setVisibleCount((current) => current + batchSize);
              if (
                visibleCount + batchSize <= items.length ||
                (total !== undefined && items.length >= total)
              )
                return;
              setVideosLoading(true);
              setResults({ videos: items, total });
              setOffset(items.length);
            }}
          >
            {videosLoading ? "불러오는 중…" : "PPL 영상 더 보기"}
          </button>
        ) : null}
      </section>
      {todo.length ? (
        <details className="home-todo">
          <summary>내 할 일 {todo.length}건</summary>
          <ul>
            {todo.map((item) => (
              <li key={item.id}>
                <button type="button" onClick={() => onOpenThread(item.id)}>
                  <span className="home-todo-dot" aria-hidden="true" />
                  <strong>{item.title}</strong>
                  <span>
                    {[item.mine ? "답장이 필요해요" : "", item.dDayLabel, item.stage]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      <ContextPanel
        title={video ? "영상 속 광고" : selected ? "광고주 상세" : "광고주 분석"}
        formKey="home-detail"
        open={!!selected || !!video}
        onClose={close}
        returnFocus={openedFrom}
      >
        <div hidden={!!selected || !!video}>
          {analysis("rail")}
          {!ready ? (
            <div className="home-readiness">
              {!channelsReady ? (
                <p role="status">채널을 확인하고 있어요…</p>
              ) : connected.length ? (
                <>
                  <p>협업 조건을 등록하면 광고주에게 직접 제안할 수 있어요.</p>
                  <button
                    type="button"
                    className="button quiet"
                    onClick={() => onConfigureChannel(connected[0].id)}
                  >
                    협업 조건 등록
                  </button>
                </>
              ) : (
                <>
                  <p>
                    {beta
                      ? "채널 연결과 광고 제안은 준비 중이에요."
                      : "YouTube 채널을 연결하면 광고주에게 제안할 수 있어요."}
                  </p>
                  <button type="button" className="button quiet" onClick={onConnectChannel}>
                    {beta ? "채널 연결 · 준비 중" : "YouTube 채널 연결"}
                  </button>
                </>
              )}
            </div>
          ) : null}
        </div>
        {video ? (
          <>
            <PplVideoDetail
              key={video.item.video_id || video.item.url}
              item={video.item}
              advertisers={video.advertisers}
              onSelect={(id) => select(id, video.origin)}
            />
            <div className="advertiser-detail-actions home-video-actions">
              <button type="button" className="button quiet" onClick={close}>
                영상 목록으로 돌아가기
              </button>
            </div>
          </>
        ) : !selected ? null : detailError ? (
          <p role="alert">
            {detailError}{" "}
            <button
              className="button quiet home-utility-action"
              onClick={() => setDetailRetry((value) => value + 1)}
            >
              다시 불러오기
            </button>
          </p>
        ) : !detail ? (
          <p role="status">불러오는 중…</p>
        ) : (
          <AdvertiserDetail
            company={detail}
            disabled={!detail.contact_thread && (!ready || !detail.eligible)}
            onAct={() =>
              detail.contact_thread
                ? onOpenThread(`${detail.contact_thread.kind}:${detail.contact_thread.id}`)
                : onOpenAdvertiser(detail.id, true)
            }
            onBack={close}
            backLabel="홈으로 돌아가기"
          />
        )}
      </ContextPanel>
    </section>
  );
}
