"use client";

import { useRef, useState } from "react";
import { dateLabel } from "@/lib/creator-api";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo } from "@/lib/matching-api";
import { AdvertiserSourceLinks } from "./advertiser-source-links";

/**
 * 썸네일은 광고주 상세를 여는 면이고, 원본 영상은 "YouTube ↗" 링크로 따로 연다.
 * 키보드·스크린리더는 브랜드 버튼이 같은 동작을 맡으므로 썸네일 버튼은 탭 순서에서 뺀다.
 */
function CardMedia({
  item,
  onOpen,
  priority,
}: {
  item: PplVideo;
  onOpen: (origin: HTMLElement) => void;
  priority: boolean;
}) {
  const src = youtubeThumbnail(item.url, "hq");
  const href = safeExternalUrl(item.url);
  const [failed, setFailed] = useState(false);
  const title = item.title.trim() || "YouTube 영상";
  return (
    <div className="home-card-media">
      <button
        type="button"
        className="advertiser-thumb home-card-open"
        tabIndex={-1}
        aria-hidden="true"
        onClick={(event) => onOpen(event.currentTarget)}
      >
        {src && !failed ? (
          <img
            src={src}
            alt=""
            loading={priority ? "eager" : "lazy"}
            fetchPriority={priority ? "high" : "auto"}
            decoding="async"
            onError={() => setFailed(true)}
          />
        ) : null}
      </button>
      {src && href ? (
        <a
          className="home-card-source"
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`PPL 영상 보기: ${title}`}
          title={title}
          onClick={() => directoryExternalOpened("business")}
        >
          YouTube <span aria-hidden="true">↗</span>
        </a>
      ) : null}
    </div>
  );
}

export function PplVideoCard({
  item,
  selectedAdvertiserId,
  onSelect,
  proposeLabel,
  compact = false,
  priority = false,
}: {
  item: PplVideo;
  selectedAdvertiserId: string;
  onSelect: (advertiserId: string, origin: HTMLElement) => void;
  proposeLabel?: string;
  compact?: boolean;
  priority?: boolean;
}) {
  const list = useRef<HTMLUListElement>(null);
  const relations = useRef<HTMLDetailsElement>(null);
  const advertisers = item.advertisers?.length
    ? item.advertisers
    : [
        {
          ...item.advertiser,
          promoted_names: item.promoted_names || [item.brand || item.advertiser.name],
          products: item.product ? [item.product] : [],
          keywords: item.keywords || [],
          source_links: item.source_links || [],
        },
      ];
  const selected = advertisers.some((row) => row.id === selectedAdvertiserId);
  const advertiserList = (
    <ul ref={list} className="home-card-advertisers" aria-label="영상 속 광고주">
      {advertisers.map((row) => (
        <li key={row.id} data-selected={row.id === selectedAdvertiserId || undefined}>
          <button
            type="button"
            className="home-card-brand"
            onClick={(event) => onSelect(row.id, event.currentTarget)}
          >
            <span>{row.name}</span>
            <span className="sr-only"> 상세 보기</span>
          </button>
          {row.promoted_names.filter((name) => name !== row.name).length ? (
            <p className="home-card-product">
              {row.promoted_names.filter((name) => name !== row.name).join(" · ")}
            </p>
          ) : null}
          {row.products.length ? (
            <p className="home-card-product">{row.products.join(" · ")}</p>
          ) : null}
          {row.keywords.length ? (
            <ul className="keyword-chips" aria-label="홍보 대상 키워드">
              {row.keywords.map((keyword) => (
                <li key={keyword}>{keyword}</li>
              ))}
            </ul>
          ) : null}
          <AdvertiserSourceLinks links={row.source_links} />
          {proposeLabel ? (
            <button
              type="button"
              className="button quiet home-card-propose"
              aria-label={`${row.name} ${proposeLabel}`}
              onClick={(event) => onSelect(row.id, event.currentTarget)}
            >
              {proposeLabel}
            </button>
          ) : null}
        </li>
      ))}
    </ul>
  );
  return (
    <li
      className={`home-card${compact ? " home-card--compact" : ""}`}
      data-selected={selected || undefined}
      data-video-id={item.video_id}
    >
      <CardMedia
        item={item}
        priority={priority}
        onOpen={(origin) => {
          if (advertisers.length === 1) onSelect(advertisers[0].id, origin);
          else {
            if (relations.current) relations.current.open = true;
            list.current?.scrollIntoView({ block: "nearest" });
            list.current
              ?.querySelector<HTMLButtonElement>("button")
              ?.focus({ preventScroll: true });
          }
        }}
      />
      <p className="home-card-title">{item.title || "YouTube 영상"}</p>
      <p className="home-card-meta">
        {[
          item.channel_name,
          item.published_on ? `${dateLabel(item.published_on)} 게시` : "",
          !compact || !item.published_on
            ? `${dateLabel(item.checked_on)} 확인${compact ? " · 게시일 미확인" : ""}`
            : "",
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {compact ? (
        <div className="home-card-brand-summary" aria-label="영상 속 광고주">
          {advertisers.slice(0, 2).map((row) => (
            <button
              key={row.id}
              type="button"
              className="home-card-brand"
              onClick={(event) => onSelect(row.id, event.currentTarget)}
            >
              <span>{row.name}</span>
              <span className="sr-only"> 상세 보기</span>
            </button>
          ))}
          {advertisers.length > 2 ? <span>+{advertisers.length - 2}곳</span> : null}
        </div>
      ) : null}
      {!compact && advertisers.length > 1 ? (
        <p className="home-card-meta">영상 속 광고주 {advertisers.length}곳</p>
      ) : null}
      {compact ? (
        <details ref={relations} className="home-card-relations">
          <summary>광고주·제품 보기 ({advertisers.length}곳)</summary>
          {advertiserList}
        </details>
      ) : (
        advertiserList
      )}
    </li>
  );
}
