"use client";

import { dateLabel } from "@/lib/creator-api";
import { youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo } from "@/lib/matching-api";
import { EvidenceThumbnail } from "./advertiser-detail";
import { DiscoveryAvatar } from "./discovery-shared";

/** 홈 피드와 탐색의 PPL 영상 결과가 같은 카드를 쓴다. 브랜드를 누르면 광고주 상세를 연다. */
export function PplVideoCard({
  item,
  selected,
  onSelect,
}: {
  item: PplVideo;
  selected: boolean;
  onSelect: (advertiserId: string, origin: HTMLElement) => void;
}) {
  const keywords = item.keywords || [];
  return (
    <li className="home-card" data-selected={selected || undefined}>
      {youtubeThumbnail(item.url) ? (
        <EvidenceThumbnail item={item} />
      ) : (
        <span className="advertiser-thumb" aria-hidden="true" />
      )}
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
    </li>
  );
}
