"use client";

import { useState } from "react";
import { dateLabel } from "@/lib/creator-api";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo } from "@/lib/matching-api";
import { DiscoveryAvatar } from "./discovery-shared";

/**
 * 썸네일은 광고주 상세를 여는 면이고, 원본 영상은 "YouTube ↗" 링크로 따로 연다.
 * 키보드·스크린리더는 브랜드 버튼이 같은 동작을 맡으므로 썸네일 버튼은 탭 순서에서 뺀다.
 */
function CardMedia({ item, onOpen }: { item: PplVideo; onOpen: (origin: HTMLElement) => void }) {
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
          <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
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

/** 홈 피드와 탐색의 PPL 영상 결과가 같은 카드를 쓴다. 썸네일·브랜드를 누르면 광고주 상세를 연다. */
export function PplVideoCard({
  item,
  selected,
  onSelect,
  proposeLabel,
}: {
  item: PplVideo;
  selected: boolean;
  onSelect: (advertiserId: string, origin: HTMLElement) => void;
  /** 주면 카드 아래에 보조 버튼을 둔다. 전달 방식을 확인할 수 있는 광고주 상세를 먼저 연다. */
  proposeLabel?: string;
}) {
  const keywords = item.keywords || [];
  return (
    <li className="home-card" data-selected={selected || undefined}>
      <CardMedia item={item} onOpen={(origin) => onSelect(item.advertiser.id, origin)} />
      <button
        type="button"
        className="home-card-brand"
        onClick={(event) => onSelect(item.advertiser.id, event.currentTarget)}
      >
        <DiscoveryAvatar
          src={item.advertiser.logo_url}
          name={item.advertiser.name}
          company
          variant="compact"
        />
        <span>{item.advertiser.name}</span>
        <span className="sr-only"> 상세 보기</span>
      </button>
      <p className="home-card-title">{item.title || "YouTube 영상"}</p>
      <p className="home-card-meta">
        {[
          item.channel_name,
          item.published_on ? `${dateLabel(item.published_on)} 게시` : "",
          `${dateLabel(item.checked_on)} 확인`,
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {item.product ? <p className="home-card-product">{item.product}</p> : null}
      {keywords.length ? (
        <ul className="keyword-chips" aria-label="홍보 대상 키워드">
          {keywords.map((keyword) => (
            <li key={keyword}>{keyword}</li>
          ))}
        </ul>
      ) : null}
      {proposeLabel ? (
        <button
          type="button"
          className="button quiet home-card-propose"
          aria-label={`${item.advertiser.name} ${proposeLabel}`}
          onClick={(event) => onSelect(item.advertiser.id, event.currentTarget)}
        >
          {proposeLabel}
        </button>
      ) : null}
    </li>
  );
}
