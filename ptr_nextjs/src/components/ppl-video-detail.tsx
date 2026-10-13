"use client";

import Image from "next/image";
import { useState } from "react";
import { dateLabel } from "@/lib/creator-api";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import type { PplVideo, VideoAdvertiser } from "@/lib/matching-api";
import { AdvertiserSourceLinks } from "./advertiser-source-links";
import { IdentityAvatar } from "./identity-avatar";

function distinct(values: string[], excluded: string[] = []) {
  const seen = new Set(excluded.map((value) => value.trim().toLocaleLowerCase()));
  return values.flatMap((value) => {
    const label = value.trim();
    const key = label.toLocaleLowerCase();
    if (!label || seen.has(key)) return [];
    seen.add(key);
    return [label];
  });
}

export function PplVideoDetail({
  item,
  advertisers,
  onSelect,
}: {
  item: PplVideo;
  advertisers: VideoAdvertiser[];
  onSelect: (id: string) => void;
}) {
  const [failed, setFailed] = useState(false);
  const src = youtubeThumbnail(item.url, "hq");
  const href = safeExternalUrl(item.url);
  return (
    <div className="home-video-detail">
      <section className="home-video-context" aria-label="원본 영상">
        <div className="home-video-preview">
          {src && !failed ? (
            <Image
              src={src}
              alt=""
              fill
              unoptimized
              sizes="480px"
              onError={() => setFailed(true)}
            />
          ) : (
            <span className="home-video-preview-fallback">YouTube 영상</span>
          )}
        </div>
        {href ? (
          <a
            className="button home-video-watch"
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => directoryExternalOpened("business")}
          >
            <span aria-hidden="true">▶</span> YouTube에서 원본 보기{" "}
            <span aria-hidden="true">↗</span>
          </a>
        ) : null}
        <h3 className="home-video-title">{item.title.trim() || "YouTube 영상"}</h3>
        <p className="home-video-meta">
          {item.channel_name ? <span>{item.channel_name}</span> : null}
          <span>
            {item.published_on ? `${dateLabel(item.published_on)} 게시` : "게시일 미확인"}
          </span>
        </p>
      </section>
      <section className="home-video-promotions" aria-label="홍보 대상">
        <div className="home-video-section-heading">
          <h3>홍보 대상</h3>
          <span>{advertisers.length}</span>
        </div>
        <ul className="home-video-advertisers" aria-label="영상 속 홍보 대상">
          {advertisers.map((row) => {
            const descriptions = distinct([...row.promoted_names, ...row.products], [row.name]);
            const keywords = distinct(row.keywords, [row.name, ...descriptions]);
            const hasSources = row.source_links.some((link) => safeExternalUrl(link.url));
            return (
              <li key={row.id}>
                <button
                  type="button"
                  className="home-video-brand"
                  aria-label={`${row.name} 상세 보기`}
                  onClick={() => onSelect(row.id)}
                >
                  <IdentityAvatar src={row.logo_url} name={row.name} />
                  <span className="home-video-brand-copy">
                    <strong>{row.name}</strong>
                    <span>광고주 정보 보기</span>
                  </span>
                  <span className="home-video-brand-arrow" aria-hidden="true">
                    →
                  </span>
                </button>
                {descriptions.length || keywords.length ? (
                  <div className="home-video-brand-content">
                    {descriptions.length ? <p>{descriptions.join(" · ")}</p> : null}
                    {keywords.length ? (
                      <ul className="home-video-keywords" aria-label="홍보 대상 키워드">
                        {keywords.map((keyword) => (
                          <li key={keyword}>{keyword}</li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                ) : null}
                {hasSources ? (
                  <div className="home-video-sources">
                    <p>영상에 안내된 링크</p>
                    <AdvertiserSourceLinks links={row.source_links} />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
