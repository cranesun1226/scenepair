"use client";

import { useId, useRef, useState } from "react";
import { dateLabel, number } from "@/lib/creator-api";
import type { Advertiser, AdvertisingEvidence } from "@/lib/matching-api";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { AdvertiserSourceLinks } from "./advertiser-source-links";
import { useBetaPreview } from "./beta-context";

export function EvidenceThumbnail({
  item,
  compact = false,
}: {
  item: AdvertisingEvidence;
  compact?: boolean;
}) {
  const href = safeExternalUrl(item.url);
  const src = youtubeThumbnail(item.url);
  const [failed, setFailed] = useState(false);
  if (!href || !src) return null;
  const title = item.title.trim() || "YouTube 영상";
  return (
    <a
      className={`advertiser-thumb${compact ? " advertiser-thumb--compact" : ""}`}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`PPL 영상 보기: ${title}`}
      title={title}
      onClick={() => directoryExternalOpened("business")}
    >
      {failed ? null : (
        <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
      )}
    </a>
  );
}

export function AdvertiserDetail({
  company,
  disabled,
  onAct,
  onBack,
  backLabel = "목록으로 돌아가기",
}: {
  company: Advertiser;
  disabled: boolean;
  onAct: () => void;
  onBack: () => void;
  backLabel?: string;
}) {
  const website = safeExternalUrl(company.website);
  const beta = useBetaPreview();

  return (
    <div className="advertiser-detail">
      <div className="advertiser-detail-identity">
        <div>
          <strong>{company.name}</strong>
          {website && company.origin !== "YOUTUBE" ? (
            <a
              href={website}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => directoryExternalOpened("business")}
            >
              공식 사이트 <span aria-hidden="true">↗</span>
            </a>
          ) : null}
        </div>
      </div>
      {company.description ? <p>{company.description}</p> : null}
      {company.products && company.products !== company.description ? (
        <p className="small-muted">{company.products}</p>
      ) : null}
      <div className="advertiser-detail-metrics">
        <strong>
          PPL{" "}
          {number(
            company.ppl_videos ??
              company.evidence.filter((item) => item.source === "YOUTUBE").length,
          )}
          편
        </strong>
        {company.last_ppl_checked_on ? (
          <span>{dateLabel(company.last_ppl_checked_on)} 최근 확인</span>
        ) : null}
      </div>
      <AdvertiserHistory key={company.id} evidence={company.evidence} />
      <div className="advertiser-detail-actions">
        <button
          type="button"
          className="button primary"
          disabled={!beta && disabled}
          onClick={beta ? () => beta("proposal") : onAct}
        >
          {beta
            ? "제안하기 · 준비 중"
            : company.contact_thread
              ? "대화 이어가기"
              : "이 광고주에게 제안하기"}
        </button>
        <button type="button" className="button quiet" onClick={onBack}>
          {backLabel}
        </button>
      </div>
    </div>
  );
}

const INITIAL_HISTORY_COUNT = 3;
const HISTORY_PAGE_SIZE = 5;

function AdvertiserHistory({ evidence }: { evidence: AdvertisingEvidence[] }) {
  const historyId = useId();
  const moreButton = useRef<HTMLButtonElement>(null);
  const [visibleCount, setVisibleCount] = useState(INITIAL_HISTORY_COUNT);
  const history = evidence.filter((item) => safeExternalUrl(item.url));
  const ppl = history.filter((item) => item.source === "YOUTUBE").length;
  return (
    <section aria-label="확인된 광고 이력" className="advertiser-history">
      <h3>{ppl ? "광고 영상" : "광고 이력"}</h3>
      {history.length ? (
        <ul id={historyId}>
          {history.slice(0, visibleCount).map((item) => (
            <li key={item.video_id || `${item.url}:${item.brand || ""}`}>
              {item.source === "YOUTUBE" ? <EvidenceThumbnail item={item} compact /> : null}
              <div>
                <a
                  href={safeExternalUrl(item.url)!}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => directoryExternalOpened("business")}
                >
                  {item.title || item.source_label} <span aria-hidden="true">↗</span>
                </a>
                <p className="small-muted">
                  {[
                    item.published_on ? `${dateLabel(item.published_on)} 게시` : "",
                    item.channel_name,
                    item.products?.join(" · ") || item.product,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                <AdvertiserSourceLinks links={item.source_links || []} />
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="small-muted">아직 확인된 PPL 영상이 없어요. 공식 자료로 공개한 기업이에요.</p>
      )}
      {history.length > INITIAL_HISTORY_COUNT ? (
        <div className="advertiser-history-controls">
          <p className="small-muted" aria-live="polite" aria-atomic="true">
            {number(Math.min(visibleCount, history.length))} / {number(history.length)}개 표시
          </p>
          <div>
            <button
              ref={moreButton}
              type="button"
              className="button quiet"
              aria-controls={historyId}
              aria-expanded={visibleCount > INITIAL_HISTORY_COUNT}
              onClick={() =>
                setVisibleCount((count) =>
                  count >= history.length
                    ? INITIAL_HISTORY_COUNT
                    : Math.min(count + HISTORY_PAGE_SIZE, history.length),
                )
              }
            >
              {visibleCount >= history.length
                ? "광고 이력 접기"
                : `광고 이력 ${Math.min(HISTORY_PAGE_SIZE, history.length - visibleCount)}개 더 보기`}
            </button>
            {visibleCount > INITIAL_HISTORY_COUNT && visibleCount < history.length ? (
              <button
                type="button"
                className="button quiet"
                aria-controls={historyId}
                onClick={() => {
                  setVisibleCount(INITIAL_HISTORY_COUNT);
                  moreButton.current?.focus();
                }}
              >
                접기
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
