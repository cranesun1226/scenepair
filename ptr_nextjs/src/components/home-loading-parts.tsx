"use client";

import { ConsolePageHeader } from "./console-page-header";
import { Placeholder } from "./loading-state";

export function HomeTitle({
  onMarket,
  disabled = false,
}: {
  onMarket: () => void;
  disabled?: boolean;
}) {
  return (
    <ConsolePageHeader
      title="유료광고 트렌드"
      description="어떤 광고주가 어떤 채널에 등장하는지 살펴보세요."
      actions={
        <button
          type="button"
          className="button quiet home-market"
          onClick={onMarket}
          disabled={disabled}
        >
          광고주 탐색 <span aria-hidden="true">→</span>
        </button>
      }
    />
  );
}

export function HomeVideoPlaceholders({
  count,
  reserve = false,
}: {
  count: number;
  reserve?: boolean;
}) {
  return (
    <ul className="home-feed" aria-hidden="true" inert>
      <HomeVideoSlots count={count} reserve={reserve} />
    </ul>
  );
}

export function HomeVideoSlots({ count, reserve = false }: { count: number; reserve?: boolean }) {
  return Array.from({ length: count }, (_, index) => (
    <li
      className={
        reserve
          ? "home-card-space-slot home-card--compact"
          : "home-card home-card--compact home-card--placeholder"
      }
      key={`slot-${index}`}
      aria-hidden="true"
      inert
    >
      <div className={reserve ? "home-card-media-slot" : "home-card-media"}>
        <span className="advertiser-thumb" />
      </div>
      <p className="home-card-title-slot">
        <Placeholder />
        <Placeholder />
      </p>
      <p className="home-card-meta">
        <Placeholder />
      </p>
      <p className="home-card-meta">
        <Placeholder />
      </p>
      <ul className="home-card-tags">
        <li>
          <span className="home-card-tag">
            <Placeholder />
          </span>
        </li>
      </ul>
    </li>
  ));
}

export function RankingPlaceholders() {
  return (
    <ol className="home-advertiser-ranking" aria-hidden="true" inert>
      {Array.from({ length: 5 }, (_, index) => (
        <li key={index}>
          <button type="button" disabled>
            <span className="home-ranking-position">{index + 1}</span>
            <span className="home-ranking-info">
              <strong>
                <Placeholder />
              </strong>
              <small>
                <Placeholder />
              </small>
              <span className="home-ranking-bar" />
            </span>
            <span className="home-ranking-arrow">→</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export function FieldPlaceholders() {
  return (
    <ol className="home-field-distribution" aria-hidden="true" inert>
      {Array.from({ length: 6 }, (_, index) => (
        <li key={index}>
          <button type="button" disabled>
            <span className="home-field-name">
              <Placeholder />
            </span>
            <span className="home-field-count">
              <Placeholder />
            </span>
            <span className="home-field-track" />
          </button>
        </li>
      ))}
    </ol>
  );
}
