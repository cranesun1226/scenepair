"use client";

import { useId, useRef, useState } from "react";
import { dateLabel, number } from "@/lib/creator-api";
import type { Advertiser, AdvertisingEvidence } from "@/lib/matching-api";
import { safeExternalUrl, youtubeThumbnail } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { AdvertiserSourceLinks } from "./advertiser-source-links";

export function delivery(company: Advertiser) {
  if (company.contact_thread) return { label: "진행 중", tone: "wait" as const };
  if (!company.eligible) return { label: "지금은 전달할 수 없음", tone: "muted" as const };
  if (company.account_linked && company.delivery_available)
    return { label: "가입 · 바로 전달", tone: "ok" as const };
  return { label: "포투런이 전달", tone: "muted" as const };
}

function deliverySentence(company: Advertiser) {
  if (company.contact_thread) return "이미 시작한 대화에서 협업 조건을 이어서 논의해 보세요.";
  if (!company.eligible) return "지금은 이 기업에 제안을 전달할 수 없어요.";
  if (company.account_linked && company.delivery_available)
    return "가입한 기업이라 제안이 바로 전달돼요. 현재 협업 모집 여부는 따로 확인해 주세요.";
  return "가입하지 않은 기업이라 포투런이 검토한 뒤 전달해요. 협업 의사나 모집 여부는 확인되지 않았어요.";
}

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
  const status = delivery(company);
  return (
    <div className="advertiser-detail">
      <div className="advertiser-detail-identity">
        <div>
          <strong>{company.name}</strong>
          <span className={`advertiser-status advertiser-status--${status.tone}`}>
            {status.label}
          </span>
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
      {company.origin === "YOUTUBE" ? (
        <p className="small-muted">
          영상에서 확인한 홍보명이에요. 법인이나 가입 기업의 인증을 뜻하지 않아요.
        </p>
      ) : null}
      {company.description ? <p>{company.description}</p> : null}
      {company.products && company.products !== company.description ? (
        <p className="small-muted">{company.products}</p>
      ) : null}
      <AdvertiserHistory key={company.id} evidence={company.evidence} />
      <div className="advertiser-detail-actions">
        <section aria-label="전달 방식" className="advertiser-delivery">
          <h3>전달 방식</h3>
          <p>{deliverySentence(company)}</p>
        </section>

        <button type="button" className="button primary" disabled={disabled} onClick={onAct}>
          {company.contact_thread ? "대화 이어가기" : "이 광고주에게 제안하기"}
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
      <h3>{ppl ? `확인된 PPL ${number(ppl)}편` : "확인된 광고 이력"}</h3>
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
                    item.promoted_names?.join(" · ") || item.brand,
                    item.products?.join(" · ") || item.product,
                    `${dateLabel(item.checked_on)} 확인`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                  {item.verification === "AUTOMATIC" ? " · 공개 근거 자동 확인" : ""}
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
      <p className="small-muted">
        포투런이 확인한 이력만 게시일순으로 보여 줘요. 전체 집행 내역이나 현재 모집을 뜻하지 않아요.
      </p>
    </section>
  );
}
