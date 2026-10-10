"use client";

import { useState } from "react";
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
};

export function HomeMarketAnalysis({
  idPrefix,
  market,
  loading,
  error,
  onRetry,
  onSelect,
  onTopic,
}: Props) {
  const [sort, setSort] = useState("channels");
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button className="inline-action" onClick={onRetry}>
          다시 불러오기
        </button>
      </p>
    );
  if (loading) return <p role="status">브랜드와 주제를 불러오고 있어요…</p>;
  if (!market) return <p className="home-status">분석 집계가 준비되면 이곳에 표시돼요.</p>;
  const brands = sort === "channels" ? market.brands : market.brands_by_videos;
  return (
    <div className="home-analysis">
      <p className="home-analysis-scope">
        포투런이 확인한 공개 PPL {number(market.videos)}편 기준
        {market.published_from && market.published_to ? (
          <>
            <br />
            게시일 {market.published_from}–{market.published_to}
          </>
        ) : null}
        {market.undated_videos ? (
          <>
            <br />
            게시일 미확인 {number(market.undated_videos)}편 포함
          </>
        ) : null}
      </p>
      <section className="home-section" aria-labelledby={`${idPrefix}-home-brands-title`}>
        <div className="home-section-head">
          <h3 id={`${idPrefix}-home-brands-title`}>어떤 브랜드가 등장하나요?</h3>
        </div>
        <label className="home-analysis-sort" data-form-navigation>
          정렬
          <select
            value={sort}
            onChange={(event) => setSort(event.target.value)}
            aria-label="브랜드 정렬"
          >
            <option value="channels">채널 수 많은 순</option>
            <option value="videos">영상 수 많은 순</option>
          </select>
        </label>
        {brands.length ? (
          <ol className="home-rank">
            {brands.map((row) => (
              <li key={row.advertiser.id}>
                <button
                  type="button"
                  onClick={(event) => onSelect(row.advertiser.id, event.currentTarget)}
                >
                  <span>
                    <strong>{row.advertiser.name}</strong>
                    <small>
                      영상 {number(row.videos)}편 · 확인된 채널 {number(row.channels)}곳
                    </small>
                    {row.unknown_channel_videos ? (
                      <small>채널 ID 미확인 영상 {number(row.unknown_channel_videos)}편</small>
                    ) : null}
                  </span>
                  <span aria-hidden="true">→</span>
                </button>
              </li>
            ))}
          </ol>
        ) : (
          <p className="home-empty">공개된 PPL 이력이 아직 없어요.</p>
        )}
        <p className="home-analysis-note">
          채널 수는 확인된 YouTube 채널 ID로 세어요. 영상 수와 함께 보면 여러 채널의 등장과 반복
          소개를 구분할 수 있어요.
        </p>
      </section>
      <section className="home-section" aria-labelledby={`${idPrefix}-home-topics-title`}>
        <div className="home-section-head">
          <h3 id={`${idPrefix}-home-topics-title`}>영상에서 많이 등장한 주제</h3>
        </div>
        <p className="home-analysis-note">
          홍보 대상에서 추출한 키워드가 있는 영상 {number(market.keyword_videos)}편 기준
        </p>
        {market.topics.length ? (
          <ol className="home-keywords">
            {market.topics.slice(0, 6).map((row) => (
              <li key={row.keyword}>
                <button type="button" onClick={() => onTopic(row.keyword)}>
                  <span className="home-keyword-name">{row.keyword}</span>
                  <span className="home-keyword-count">{number(row.videos)}편</span>
                </button>
              </li>
            ))}
          </ol>
        ) : (
          <p className="home-empty">확인된 주제가 아직 없어요.</p>
        )}
      </section>
      {market.activity.length ? (
        <details className="home-activity">
          <summary>게시 시기별 영상 수</summary>
          <p className="home-analysis-note">
            게시일을 확인한 영상만 포함해요. 수집 범위가 달라질 수 있어 시장 전체의 증감률로
            해석하기 어려워요.
          </p>
          <ol>
            {market.activity.map((row) => (
              <li key={row.month}>
                <span>{row.month}</span>
                <meter
                  min={0}
                  max={Math.max(...market.activity.map((item) => item.videos))}
                  value={row.videos}
                  aria-label={`${row.month} ${row.videos}편`}
                />
                <span>{number(row.videos)}편</span>
              </li>
            ))}
          </ol>
        </details>
      ) : null}
    </div>
  );
}
