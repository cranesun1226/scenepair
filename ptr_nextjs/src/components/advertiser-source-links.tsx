"use client";

import type { AdvertiserSourceLink } from "@/lib/matching-api";
import { safeExternalUrl } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";

/** 제작자가 영상에 안내한 주소. 사이트의 공식성이나 법인 소유권을 뜻하지 않는다. */
export function AdvertiserSourceLinks({ links }: { links: AdvertiserSourceLink[] }) {
  const urls = new Set<string>();
  const valid = links.flatMap((link) => {
    const href = safeExternalUrl(link.url);
    if (!href || urls.has(href)) return [];
    urls.add(href);
    return [{ ...link, href }];
  });
  if (!valid.length) return null;
  return (
    <ul className="advertiser-source-links" aria-label="영상에 안내된 링크">
      {valid.map((link) => (
        <li key={link.href}>
          <a
            className="button quiet advertiser-source-link"
            href={link.href}
            target="_blank"
            rel="noopener noreferrer"
            onClick={() => directoryExternalOpened("business")}
          >
            {link.source === "CREATOR_COMMENT" ? "제작자 댓글" : "영상 설명"} ·{" "}
            {new URL(link.href).hostname}
            <span aria-hidden="true"> ↗</span>
          </a>
        </li>
      ))}
    </ul>
  );
}
