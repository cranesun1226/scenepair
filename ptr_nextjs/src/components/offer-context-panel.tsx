"use client";

import { useLayoutEffect, useRef } from "react";
import { type Offer, type Room } from "@/lib/matching-api";
import type { RoomItem } from "@/lib/chat-summary";
import { feeRangeLabel } from "@/lib/matching-options";
import { EXPIRING_OFFER_STATUSES, dDay } from "@/lib/thread-format";
import { OfferCard, creatorFeeSummary } from "./matching-shared";
import { DisclosureSummary } from "./ui";

import { SchedulePanel } from "./schedule-panel";
import { SCHEDULE_ACTORS, scheduleDateLabel } from "@/lib/schedule-display";

type Side = "business" | "creator";
const EXPIRING_OFFER = EXPIRING_OFFER_STATUSES;
function OfferDetailBody({ offer, side }: { offer: Offer; side: Side }) {
  if (side === "business") {
    return <div className="offer-detail">
      <dl className="detail-list">
        <div><dt>채널</dt><dd>{offer.channel_title}</dd></div>
        {feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max) ? <div><dt>제안 보수</dt><dd>{feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max)}</dd></div> : null}
        {creatorFeeSummary(offer) ? <div><dt>희망 보수</dt><dd>{creatorFeeSummary(offer)}</dd></div> : null}
        {offer.idea ? <div><dt>아이디어·조건</dt><dd className="preserve-text">{offer.idea}</dd></div> : null}
        {offer.available_schedule ? <div><dt>가능 일정</dt><dd>{offer.available_schedule}</dd></div> : null}
        {offer.business_note ? <div><dt>제안 메시지</dt><dd className="preserve-text">{offer.business_note}</dd></div> : null}
      </dl>
      {offer.channel_youtube_id ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(offer.channel_youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 보기 ↗</a> : null}
    </div>;
  }
  const conditions = offer.collaboration;
  return <div className="offer-detail">
    <dl className="detail-list">{[["브랜드·제품", conditions.product_name], ["PPL 유형", offer.ppl_type_label || "협의"], ["일정", offer.available_schedule], ["산출물·필수 메시지", conditions.deliverables], ["활용 권리", conditions.rights], ["수정 횟수", `${conditions.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
    {conditions.product_url ? <a href={conditions.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
  </div>;
}

function ContextSummary({ offer, room }: { offer: Offer; room?: Room }) {
  const due = EXPIRING_OFFER.includes(offer.status) ? dDay(offer.expires_at) : null;
  return <div className="workspace-context-section">
    <div className="collaboration-phase"><span className="workspace-next-caption">현재 단계</span><strong>{room?.progress_label || offer.room?.progress_label || offer.status_label}</strong><p>{offer.next_action.label}</p><small>{SCHEDULE_ACTORS[offer.next_action.actor]}{offer.next_action.due_at ? ` · ${scheduleDateLabel(offer.next_action.due_at)}` : " · 기한 미정"}</small></div>
    {due ? <p className="small-muted">응답 기한 · {due.label}</p> : null}
  </div>;
}

function ContextTerms({ offer, side, csrf, reload, setError }: { offer: Offer; side: Side; csrf: string; reload: () => Promise<void>; setError: (error: string) => void }) {
  return <div className="workspace-context-section"><OfferCard key={offer.id} offer={offer} side={side} csrf={csrf} reload={reload} setError={setError} showRoom={false} /></div>;
}

export function OfferContextPanel({ item, side, csrf, onChanged, setError, initialTab, request, room }: { item: RoomItem; side: Side; csrf: string; onChanged: () => Promise<void>; setError: (error: string) => void; initialTab: string; request: number; room?: Room }) {
  const terms = useRef<HTMLDetailsElement>(null);
  const schedule = useRef<HTMLDetailsElement>(null);
  useLayoutEffect(() => {
    const section = initialTab === "terms" ? terms.current : initialTab === "schedule" ? schedule.current : null;
    if (section) section.open = true;
  }, [initialTab, request]);
  const offer = item.offer;
  if (!offer) return null;
  return <div className="management-context">
    <section className="management-section"><h3>협업 요약</h3><ContextSummary offer={offer} room={room} /></section>
    <details ref={schedule} className="management-section" open={initialTab !== "terms"}><DisclosureSummary>일정</DisclosureSummary><SchedulePanel offer={offer} side={side} room={room} csrf={csrf} onChanged={onChanged} onError={setError} /></details>
    <details ref={terms} className="management-section" open={initialTab === "terms" || initialTab === "summary"}><DisclosureSummary>협업 조건</DisclosureSummary><ContextTerms offer={offer} side={side} csrf={csrf} reload={onChanged} setError={setError} /></details>
    <details className="management-section"><DisclosureSummary>{"제안 내용"}</DisclosureSummary><OfferDetailBody offer={offer} side={side} /></details>
  </div>;
}
