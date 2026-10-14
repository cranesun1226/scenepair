"use client";

import { useEffect, useRef, useState, type CSSProperties } from "react";
import { number } from "@/lib/creator-api";
import { INSIGHTS_CACHE_AGE, readDiscovery } from "@/lib/discovery-data";
import type { HomeCategory, HomeMarket, HomeRankingPage } from "@/lib/matching-api";

import { LoadingCount } from "./loading-state";
import { FieldPlaceholders, RankingPlaceholders } from "./home-loading-parts";
import { useDiscoverySummary } from "./discovery-summary-provider";

type Sort = "channels" | "videos";
type RankingState = {
  market?: HomeMarket;
  csrf: string;
  pages: Partial<Record<Sort, HomeRankingPage>>;
  expanded: Partial<Record<Sort, boolean>>;
};

type Props = {
  csrf: string;
  idPrefix: string;
  market?: HomeMarket;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (id: string, origin: HTMLElement) => void;
  onTopic: (topic: string) => void;
  activeTopic: string;
  categories?: HomeCategory[];
  legacyTopics?: { keyword: string; videos: number }[];
  topicsLoading: boolean;
  topicsError: string;
  onRetryTopics: () => void;
};

function HomeTopicsAnalysis({
  idPrefix,
  categories,
  legacyTopics,
  topicsLoading,
  topicsError,
  onRetryTopics,
  onTopic,
  activeTopic,
}: Pick<
  Props,
  | "idPrefix"
  | "categories"
  | "legacyTopics"
  | "topicsLoading"
  | "topicsError"
  | "onRetryTopics"
  | "onTopic"
  | "activeTopic"
>) {
  const [fieldsExpanded, setFieldsExpanded] = useState(false);
  const fields = categories
    ? categories
        .filter((row) => row.videos > 0)
        .sort((a, b) => b.videos - a.videos)
        .map((row) => ({ label: row.label, videos: row.videos, topic: `category:${row.id}` }))
    : (legacyTopics || []).map((row) => ({
        label: row.keyword,
        videos: row.videos,
        topic: row.keyword,
      }));
  const fieldMax = Math.max(1, ...fields.map((row) => row.videos));
  const visibleFields = fieldsExpanded ? fields : fields.slice(0, 6);
  const selectedField = fields.find((row) => row.topic === activeTopic);
  if (selectedField && !visibleFields.includes(selectedField)) visibleFields[5] = selectedField;
  return (
    <section className="home-analysis-section" aria-labelledby={`${idPrefix}-fields-title`}>
      <div className="home-analysis-heading">
        <h3 id={`${idPrefix}-fields-title`}>
          {categories || !legacyTopics ? "분야별 유료광고" : "탐색 키워드"}
        </h3>
        <span>영상 수</span>
      </div>
      {topicsError || topicsLoading ? (
        <div className="home-fields-pending">
          <FieldPlaceholders />
          {topicsError ? (
            <p role="alert" className="home-slot-notice">
              분야를 불러오지 못했어요{" "}
              <button className="inline-action" type="button" onClick={onRetryTopics}>
                분야 다시 불러오기
              </button>
            </p>
          ) : (
            <span className="sr-only" role="status">
              분야를 불러오고 있어요…
            </span>
          )}
          <button className="home-fields-expand" type="button" disabled>
            분야 더보기 <span aria-hidden="true">+</span>
          </button>
        </div>
      ) : fields.length ? (
        <>
          <ol className="home-field-distribution" id={`${idPrefix}-fields`}>
            {visibleFields.map((row) => (
              <li key={row.topic}>
                <button
                  type="button"
                  aria-pressed={activeTopic === row.topic}
                  onClick={() => onTopic(row.topic)}
                  style={{ "--field-fill": `${(row.videos / fieldMax) * 100}%` } as CSSProperties}
                >
                  <span className="home-field-name">{row.label}</span>
                  <span className="home-field-count">{number(row.videos)}편</span>
                  <span className="home-field-track" aria-hidden="true">
                    <span />
                  </span>
                </button>
              </li>
            ))}
          </ol>
          {fields.length > 6 ? (
            <button
              type="button"
              className="home-fields-expand"
              aria-expanded={fieldsExpanded}
              aria-controls={`${idPrefix}-fields`}
              onClick={() => setFieldsExpanded((value) => !value)}
            >
              {fieldsExpanded ? "분야 접기" : "분야 더보기"}
              <span aria-hidden="true">{fieldsExpanded ? "−" : "+"}</span>
            </button>
          ) : (
            <div className="home-fields-action-space" aria-hidden="true" />
          )}
        </>
      ) : (
        <>
          <p className="home-empty home-fields-empty">분류된 유료광고가 아직 없어요.</p>
          <div className="home-fields-action-space" aria-hidden="true" />
        </>
      )}
    </section>
  );
}

export function HomeMarketAnalysis({
  csrf,
  idPrefix,
  market,
  loading,
  error,
  onRetry,
  onSelect,
  onTopic,
  activeTopic,
  categories,
  legacyTopics,
  topicsLoading,
  topicsError,
  onRetryTopics,
}: Props) {
  const summary = useDiscoverySummary();
  const totals = summary?.market ?? market;
  const [sort, setSort] = useState<Sort>("channels");
  const [ranking, setRanking] = useState<RankingState>({ market, csrf, pages: {}, expanded: {} });
  const [pending, setPending] = useState<Sort | null>(null);
  const [rankingError, setRankingError] = useState<Partial<Record<Sort, string>>>({});
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), [market, csrf]);
  // A refreshed summary or another session starts a fresh list. Old responses cannot append to it.
  if (ranking.market !== market || ranking.csrf !== csrf) {
    setRanking({ market, csrf, pages: {}, expanded: {} });
    setRankingError({});
    setPending(null);
  }
  const initialPage = market?.rankings?.[sort];
  const currentPage = ranking.pages[sort] ?? initialPage;
  const expanded = !!ranking.expanded[sort];
  async function expandRanking() {
    if (!expanded) {
      setRanking((value) => ({ ...value, expanded: { ...value.expanded, [sort]: true } }));
      return;
    }
    if (currentPage?.next_offset == null || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(sort);
    setRankingError((value) => ({ ...value, [sort]: "" }));
    try {
      const page = await readDiscovery<HomeRankingPage>(
        `matching/home/rankings/?sort=${sort}&offset=${currentPage.next_offset}`,
        csrf,
        controller.signal,
        INSIGHTS_CACHE_AGE,
      );
      setRanking((value) => {
        if (value.market !== market || value.csrf !== csrf) return value;
        const loaded = new Map(currentPage.items.map((row) => [row.advertiser.id, row]));
        for (const row of page.items) loaded.set(row.advertiser.id, row);
        return {
          ...value,
          pages: { ...value.pages, [sort]: { ...page, items: [...loaded.values()] } },
        };
      });
    } catch (error) {
      if (!controller.signal.aborted)
        setRankingError((value) => ({
          ...value,
          [sort]: error instanceof Error ? error.message : "순위를 불러오지 못했어요.",
        }));
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPending(null);
      }
    }
  }
  function collapseRanking() {
    setRanking((value) => ({ ...value, expanded: { ...value.expanded, [sort]: false } }));
  }
  const topicsSection = (
    <HomeTopicsAnalysis
      key="topics"
      idPrefix={idPrefix}
      categories={categories}
      legacyTopics={legacyTopics}
      topicsLoading={topicsLoading}
      topicsError={topicsError}
      onRetryTopics={onRetryTopics}
      onTopic={onTopic}
      activeTopic={activeTopic}
    />
  );
  const loadedAdvertisers =
    currentPage?.items ?? (sort === "channels" ? market?.brands : market?.brands_by_videos) ?? [];
  const advertisers = expanded ? loadedAdvertisers : loadedAdvertisers.slice(0, 5);
  const canExpand = loadedAdvertisers.length > 5 || currentPage?.next_offset != null;
  const canLoadMore = expanded && currentPage?.next_offset != null;
  const rankingMax = Math.max(1, ...advertisers.map((row) => row[sort]));
  return (
    <div className="home-analysis" aria-busy={loading}>
      <section
        className="home-data-overview"
        aria-labelledby={`${idPrefix}-data-title`}
        title={
          summary
            ? `집계 시각: ${new Date(summary.computed_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}`
            : undefined
        }
      >
        <h3 id={`${idPrefix}-data-title`}>
          <span className="home-data-symbol" aria-hidden="true">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <rect x="1" y="8" width="3" height="6" rx="1" />
              <rect x="6" y="2" width="3" height="12" rx="1" />
              <rect x="11" y="5" width="3" height="9" rx="1" />
            </svg>
          </span>
          확인된 유료광고
        </h3>
        <dl>
          <div className="home-data-total">
            <dt>영상</dt>
            <dd>
              {totals ? number(totals.videos) : loading ? <LoadingCount /> : "—"}
              <small>편</small>
            </dd>
          </div>
          <div>
            <dt>광고주</dt>
            <dd>
              {totals ? (
                totals.advertisers === undefined ? (
                  "—"
                ) : (
                  number(totals.advertisers)
                )
              ) : loading ? (
                <LoadingCount />
              ) : (
                "—"
              )}
            </dd>
          </div>
          <div>
            <dt>채널</dt>
            <dd>
              {totals ? (
                totals.channels === undefined ? (
                  "—"
                ) : (
                  number(totals.channels)
                )
              ) : loading ? (
                <LoadingCount />
              ) : (
                "—"
              )}
            </dd>
          </div>
        </dl>
      </section>

      <section className="home-analysis-section" aria-labelledby={`${idPrefix}-advertisers-title`}>
        <div className="home-analysis-heading">
          <h3 id={`${idPrefix}-advertisers-title`}>광고주 순위</h3>
          {advertisers.length ? <span>TOP {advertisers.length}</span> : null}
        </div>
        <div
          className="home-ranking-toggle"
          role="group"
          aria-label="광고주 순위 기준"
          data-sort={sort}
        >
          <span className="home-ranking-indicator" aria-hidden="true" />
          <button
            type="button"
            aria-pressed={sort === "channels"}
            disabled={!market}
            onClick={() => setSort("channels")}
          >
            채널 수
          </button>
          <button
            type="button"
            disabled={!market}
            aria-pressed={sort === "videos"}
            onClick={() => setSort("videos")}
          >
            영상 수
          </button>
        </div>
        <div className="home-ranking-body">
          {!market && !loading && !error ? (
            <p className="home-empty">분석 집계가 준비되면 이곳에 표시돼요.</p>
          ) : !market ? (
            <div className="home-ranking-pending">
              <RankingPlaceholders />
              {error ? (
                <p role="alert" className="home-slot-notice">
                  {error}{" "}
                  <button className="inline-action" onClick={onRetry}>
                    다시 불러오기
                  </button>
                </p>
              ) : (
                <span role="status" className="sr-only">
                  {loading
                    ? "광고주 데이터를 불러오고 있어요…"
                    : "분석 집계가 준비되면 이곳에 표시돼요."}
                </span>
              )}
            </div>
          ) : advertisers.length ? (
            <ol
              className="home-advertiser-ranking"
              id={`${idPrefix}-ranking`}
              aria-busy={pending === sort}
            >
              {advertisers.map((row, index) => (
                <li key={row.advertiser.id}>
                  <button
                    type="button"
                    aria-label={`${row.advertiser.name} 상세 보기`}
                    aria-describedby={`${idPrefix}-ranking-${row.advertiser.id}`}
                    onClick={(event) => onSelect(row.advertiser.id, event.currentTarget)}
                  >
                    <span className="home-ranking-position" aria-hidden="true">
                      {index + 1}
                    </span>
                    <span className="home-ranking-info">
                      <strong>{row.advertiser.name}</strong>
                      <small id={`${idPrefix}-ranking-${row.advertiser.id}`}>
                        영상 {number(row.videos)}편 · 채널 {number(row.channels)}곳
                      </small>
                      <span className="home-ranking-bar" aria-hidden="true">
                        <span style={{ width: `${(row[sort] / rankingMax) * 100}%` }} />
                      </span>
                    </span>
                    <span className="home-ranking-arrow" aria-hidden="true">
                      →
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          ) : (
            <p className="home-empty">공개된 유료광고 이력이 아직 없어요.</p>
          )}
        </div>
        {rankingError[sort] ? (
          <p role="alert" className="home-status">
            {rankingError[sort]}
          </p>
        ) : null}
        {!market ? (
          <button className="home-fields-expand" type="button" disabled>
            광고주 더보기 <span aria-hidden="true">+</span>
          </button>
        ) : canExpand ? (
          <div className="home-ranking-actions">
            {canLoadMore ? (
              <button
                key="more"
                type="button"
                className="home-fields-expand"
                aria-controls={`${idPrefix}-ranking`}
                disabled={pending !== null}
                onClick={expandRanking}
              >
                {pending === sort
                  ? "불러오는 중…"
                  : rankingError[sort]
                    ? "다시 불러오기"
                    : "광고주 더보기"}
                <span aria-hidden="true">+</span>
              </button>
            ) : null}
            <button
              key="fold"
              type="button"
              className="home-fields-expand"
              aria-expanded={expanded}
              aria-controls={`${idPrefix}-ranking`}
              onClick={expanded ? collapseRanking : expandRanking}
            >
              {expanded ? "광고주 접기" : "광고주 더보기"}
              <span aria-hidden="true">{expanded ? "−" : "+"}</span>
            </button>
          </div>
        ) : (
          <div className="home-fields-action-space" aria-hidden="true" />
        )}
      </section>

      {topicsSection}
    </div>
  );
}
