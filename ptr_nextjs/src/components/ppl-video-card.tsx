"use client";

import { useRef, useState } from "react";
import { dateLabel } from "@/lib/creator-api";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo } from "@/lib/matching-api";
import { AdvertiserSourceLinks } from "./advertiser-source-links";
import { Modal } from "./ui";
import { PplVideoDetail } from "./ppl-video-detail";

/**
 * 탐색 카드에서는 광고주로, 홈 카드에서는 영상 속 광고 상세로 연결한다.
 * 홈에서는 썸네일로 영상 상세를, 광고주 태그로 광고주 상세를 연다.
 */
function CardMedia({
  item,
  onOpen,
  priority,
  compact,
  mediaRef,
}: {
  item: PplVideo;
  onOpen: (origin: HTMLElement) => void;
  priority: boolean;
  compact: boolean;
  mediaRef: React.RefObject<HTMLButtonElement | null>;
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
        ref={mediaRef}
        tabIndex={compact ? 0 : -1}
        aria-haspopup={compact ? "dialog" : undefined}
        aria-label={compact ? `영상 속 광고: ${title}` : `${title} 광고주 보기`}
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
      {!compact && src && href ? (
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
  const informationButton = useRef<HTMLButtonElement>(null);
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
        </button>
        {row.promoted_names.filter((name) => name !== row.name).length ? (
          <p className="home-card-product">
            {row.promoted_names.filter((name) => name !== row.name).join(" · ")}
          </p>
        ) : null}
        {row.products.length ? (
          <p className="home-card-product">{row.products.join(" · ")}</p>
        ) : null}
        {advertiserEvidence(row)}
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
  function openInformation() {
    informationButton.current?.focus({ preventScroll: true });
    setShowInformation(true);
  }
  function selectAdvertiser(id: string) {
    setShowInformation(false);
    // Close the video dialog before opening the advertiser panel, preserving the card origin.
    requestAnimationFrame(() => {
      const origin = informationButton.current;
      if (origin) {
        origin.focus({ preventScroll: true });
        onSelect(id, origin);
      }
    });
  }
  return (
    <li
      className={`home-card${compact ? " home-card--compact" : ""}`}
      data-selected={selected || undefined}
      data-video-id={item.video_id}
    >
      <CardMedia
        item={item}
        priority={priority}
        compact={compact}
        mediaRef={informationButton}
        onOpen={(origin) => {
          if (compact) openInformation();
          else if (advertisers.length === 1) onSelect(advertisers[0].id, origin);
          else {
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
      {!compact ? (
        <ul ref={list} className="home-card-advertisers" aria-label="영상 속 광고주">
          {advertisers.map(advertiserSummary)}
        </ul>
      ) : (
        <ul className="home-card-tags" aria-label="영상 속 광고주">
          {Array.from(new Map(advertisers.map((row) => [row.id, row])).values()).map((row) => (
            <li key={row.id}>
              <button
                type="button"
                className="home-card-tag"
                aria-label={`${row.name} 상세 보기`}
                aria-haspopup="dialog"
                onClick={(event) => onSelect(row.id, event.currentTarget)}
              >
                <span>{row.name}</span>
                <span aria-hidden="true">↗</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {showInformation ? (
        <Modal
          title="영상 속 광고"
          variant="sheet"
          dismissOnBackdrop
          onClose={() => setShowInformation(false)}
          dirty={false}
        >
          <PplVideoDetail item={item} advertisers={advertisers} onSelect={selectAdvertiser} />
        </Modal>
      ) : null}
    </li>
  );
}
