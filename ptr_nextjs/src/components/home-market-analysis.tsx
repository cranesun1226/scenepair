"use client";

import { useState, type CSSProperties } from "react";
import { number } from "@/lib/creator-api";
import type { HomeMarket } from "@/lib/matching-api";

type Props = {
  idPrefix: string;
  market?: HomeMarket;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (id: string, origin: HTMLElement) => void;
  onTopic: (topic: string) => void;
  activeTopic: string;
};

export function HomeMarketAnalysis({
  idPrefix,
  market,
  loading,
  error,
  onRetry,
  onSelect,
  onTopic,
  activeTopic,
}: Props) {
  const [sort, setSort] = useState<"channels" | "videos">("channels");
  const [fieldsExpanded, setFieldsExpanded] = useState(false);
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button className="inline-action" onClick={onRetry}>
          다시 불러오기
        </button>
      </p>
    );
  if (loading)
    return (
      <div className="home-analysis-loading" role="status">
        <span aria-hidden="true" />
        광고주 데이터를 불러오고 있어요…
      </div>
    );
  if (!market) return <p className="home-status">분석 집계가 준비되면 이곳에 표시돼요.</p>;
  const advertisers = sort === "channels" ? market.brands : market.brands_by_videos;
  const rankingMax = Math.max(1, ...advertisers.map((row) => row[sort]));
  const fields = market.categories
    ? market.categories
        .filter((row) => row.videos > 0)
        .sort((a, b) => b.videos - a.videos)
        .map((row) => ({ label: row.label, videos: row.videos, topic: `category:${row.id}` }))
    : market.topics.map((row) => ({
        label: row.keyword,
        videos: row.videos,
        topic: row.keyword,
      }));
  const fieldMax = Math.max(1, ...fields.map((row) => row.videos));
  const visibleFields = fieldsExpanded ? fields : fields.slice(0, 6);
  const selectedField = fields.find((row) => row.topic === activeTopic);
  if (selectedField && !visibleFields.includes(selectedField)) visibleFields.push(selectedField);
  return (
    <div className="home-analysis">
      <section className="home-data-overview" aria-labelledby={`${idPrefix}-data-title`}>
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
              {number(market.videos)}
              <small>편</small>
            </dd>
          </div>
          {market.advertisers !== undefined ? (
            <div>
              <dt>광고주</dt>
              <dd>{number(market.advertisers)}</dd>
            </div>
          ) : null}
          {market.channels !== undefined ? (
            <div>
              <dt>채널</dt>
              <dd>{number(market.channels)}</dd>
            </div>
          ) : null}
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
            onClick={() => setSort("channels")}
          >
            채널 수
          </button>
          <button type="button" aria-pressed={sort === "videos"} onClick={() => setSort("videos")}>
            영상 수
          </button>
        </div>
        {advertisers.length ? (
          <ol className="home-advertiser-ranking">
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
      </section>

      <section className="home-analysis-section" aria-labelledby={`${idPrefix}-fields-title`}>
        <div className="home-analysis-heading">
          <h3 id={`${idPrefix}-fields-title`}>
            {market.categories ? "분야별 유료광고" : "탐색 키워드"}
          </h3>
          <span>영상 수</span>
        </div>
        {fields.length ? (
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
            ) : null}
          </>
        ) : (
          <p className="home-empty">분류된 유료광고가 아직 없어요.</p>
        )}
      </section>
    </div>
  );
}
