"use client";

import { useRef, useState } from "react";
import { dateLabel } from "@/lib/creator-api";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo } from "@/lib/matching-api";
import { AdvertiserSourceLinks } from "./advertiser-source-links";
import { Modal } from "./ui";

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
  const [showInformation, setShowInformation] = useState(false);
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
  function advertiserSummary(row: (typeof advertisers)[number]) {
    return (
      <li key={row.id} data-selected={row.id === selectedAdvertiserId || undefined}>
        <button
          type="button"
          className="home-card-brand"
          onClick={(event) => onSelect(row.id, event.currentTarget)}
        >
          <span>{row.name}</span>
          <span className="sr-only"> 상세 보기</span>
          {compact ? (
            <span className="home-card-brand-arrow" aria-hidden="true">
              →
            </span>
          ) : null}
        </button>
        {compact ? (
          row.products.length || row.promoted_names.some((name) => name !== row.name) ? (
            <p className="home-card-product">
              {Array.from(
                new Set([
                  ...row.products,
                  ...row.promoted_names.filter((name) => name !== row.name),
                ]),
              ).join(" · ")}
            </p>
          ) : null
        ) : (
          <>
            {row.promoted_names.filter((name) => name !== row.name).length ? (
              <p className="home-card-product">
                {row.promoted_names.filter((name) => name !== row.name).join(" · ")}
              </p>
            ) : null}
            {row.products.length ? (
              <p className="home-card-product">{row.products.join(" · ")}</p>
            ) : null}
          </>
        )}
        {!compact ? advertiserEvidence(row) : null}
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
    );
  }
  function advertiserEvidence(row: (typeof advertisers)[number]) {
    return (
      <>
        {row.keywords.length ? (
          <ul className="keyword-chips" aria-label="홍보 대상 키워드">
            {row.keywords.map((keyword) => (
              <li key={keyword}>{keyword}</li>
            ))}
          </ul>
        ) : null}
        <AdvertiserSourceLinks links={row.source_links} />
      </>
    );
  }
  const hasInformation = advertisers.some(
    (row) =>
      row.products.length ||
      row.promoted_names.some((name) => name !== row.name) ||
      row.keywords.length ||
      row.source_links.some((link) => safeExternalUrl(link.url)),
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
      {!compact && advertisers.length > 1 ? (
        <p className="home-card-meta">영상 속 광고주 {advertisers.length}곳</p>
      ) : null}
      <ul
        ref={list}
        className={compact ? "home-card-brand-summary" : "home-card-advertisers"}
        aria-label="영상 속 광고주"
      >
        {(compact ? advertisers.slice(0, 2) : advertisers).map(advertiserSummary)}
      </ul>
      {compact && advertisers.length > 2 ? (
        <details ref={relations} className="home-card-relations home-card-more-advertisers">
          <summary>다른 광고주 {advertisers.length - 2}곳 보기</summary>
          <ul className="home-card-brand-summary" aria-label="다른 광고주" tabIndex={0}>
            {advertisers.slice(2).map(advertiserSummary)}
          </ul>
        </details>
      ) : null}
      {compact && hasInformation ? (
        <button
          type="button"
          className="inline-action home-card-information"
          aria-haspopup="dialog"
          onClick={() => setShowInformation(true)}
        >
          광고 정보·출처
        </button>
      ) : null}
      {showInformation ? (
        <Modal title="광고 정보·출처" onClose={() => setShowInformation(false)} dirty={false}>
          <p className="home-card-information-title">{item.title || "YouTube 영상"}</p>
          <ul className="home-card-advertisers" aria-label="영상 속 광고 정보">
            {advertisers.map((row) => (
              <li key={row.id}>
                <strong>{row.name}</strong>
                {row.promoted_names.filter((name) => name !== row.name).length ? (
                  <p className="home-card-product">
                    {row.promoted_names.filter((name) => name !== row.name).join(" · ")}
                  </p>
                ) : null}
                {row.products.length ? (
                  <p className="home-card-product">{row.products.join(" · ")}</p>
                ) : null}
                {advertiserEvidence(row)}
              </li>
            ))}
          </ul>
        </Modal>
      ) : null}
    </li>
  );
}
