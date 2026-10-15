"use client";

import { useLayoutEffect, useRef } from "react";
import { type Offer, type Room } from "@/lib/matching-api";
import type { RoomItem } from "@/lib/chat-summary";
import { OfferFeeSummary } from "./offer-fee-summary";
import { EXPIRING_OFFER_STATUSES, dDay } from "@/lib/thread-format";
import { OfferCard } from "./matching-shared";
import { DisclosureSummary } from "./ui";
import { ExternalResourceLink } from "./external-resource-link";

import { SchedulePanel } from "./schedule-panel";

type Side = "business" | "creator";
const EXPIRING_OFFER = EXPIRING_OFFER_STATUSES;
function ContextSummary({ offer, item, room }: { offer: Offer; item: RoomItem; room?: Room }) {
  const due = EXPIRING_OFFER.includes(offer.status) ? dDay(offer.expires_at) : null;
  return (
    <div className="workspace-context-section">
      <div className="collaboration-phase">
        <span className="workspace-next-caption">현재 단계</span>
        <strong>
          {item.section === "history"
            ? item.result || "종료"
            : offer.status !== "CONFIRMED"
              ? "조건 협의"
              : ["SCHEDULED", "LIVE", "SETTLED"].includes(
                    room?.progress || offer.room?.progress || "",
                  )
                ? "협업 마무리"
                : "제작·검수"}
        </strong>
        <OfferFeeSummary offer={offer} />
        <small>
          {item.section === "history"
            ? "대화와 협업 기록을 확인할 수 있습니다."
            : offer.status === "CONFIRMED"
              ? "양측이 최종 조건을 확인했습니다."
              : "대화하며 협업 조건을 정해 보세요."}
        </small>
      </div>
      {due ? <p className="small-muted">응답 기한 · {due.label}</p> : null}
    </div>
  );
}

function ContextTerms({
  offer,
  side,
  csrf,
  reload,
  setError,
}: {
  offer: Offer;
  side: Side;
  csrf: string;
  reload: () => Promise<void>;
  setError: (error: string) => void;
}) {
  return (
    <div className="workspace-context-section">
      <OfferCard
        key={offer.id}
        offer={offer}
        side={side}
        csrf={csrf}
        reload={reload}
        setError={setError}
        showRoom={false}
      />
      {offer.collaboration.product_url ? (
        <ExternalResourceLink url={offer.collaboration.product_url} label="제품 보기" />
      ) : null}
    </div>
  );
}

export function OfferContextPanel({
  item,
  side,
  csrf,
  onChanged,
  setError,
  initialTab,
  request,
  room,
  onOpenRecords,
}: {
  item: RoomItem;
  side: Side;
  csrf: string;
  onChanged: () => Promise<void>;
  setError: (error: string) => void;
  initialTab: string;
  request: number;
  room?: Room;
  onOpenRecords?: () => void;
}) {
  const terms = useRef<HTMLDetailsElement>(null);
  const schedule = useRef<HTMLDetailsElement>(null);
  useLayoutEffect(() => {
    const section =
      initialTab === "terms" ? terms.current : initialTab === "schedule" ? schedule.current : null;
    if (section) section.open = true;
  }, [initialTab, request]);
  const offer = item.offer;
  if (!offer) return null;
  return (
    <div className="management-context">
      <section className="management-section">
        <h3>협업 요약</h3>
        <ContextSummary offer={offer} item={item} room={room} />
      </section>
      {room && (room.submissions.length > 0 || room.brief || room.publication) ? (
        <section className="management-section">
          <h3>최근 자료</h3>
          {[...room.submissions]
            .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.id - a.id)
            .slice(0, 2)
            .map((submission) => (
              <button
                key={submission.id}
                type="button"
                className="chat-context-resource"
                onClick={onOpenRecords}
              >
                <strong>
                  {submission.kind === "PLAN" ? "기획안" : "영상 초안"} · v{submission.version}
                </strong>
                <small>{submission.status_label}</small>
              </button>
            ))}
          {room.brief ? (
            <button type="button" className="chat-context-resource" onClick={onOpenRecords}>
              <strong>제작 가이드 · v{room.brief.version}</strong>
              <small>{room.brief.acknowledged_at ? "확인 완료" : "확인 대기"}</small>
            </button>
          ) : null}
          {room.publication ? (
            <ExternalResourceLink url={room.publication.url} label="공개 영상 보기" />
          ) : null}
        </section>
      ) : null}
      <details ref={terms} className="management-section" open={initialTab === "terms"}>
        <DisclosureSummary>협업 조건</DisclosureSummary>
        <ContextTerms
          offer={offer}
          side={side}
          csrf={csrf}
          reload={onChanged}
          setError={setError}
        />
      </details>
      <details ref={schedule} className="management-section" open={initialTab === "schedule"}>
        <DisclosureSummary>일정</DisclosureSummary>
        <SchedulePanel
          offer={offer}
          side={side}
          room={room}
          csrf={csrf}
          onChanged={onChanged}
          onError={setError}
          revealRequest={initialTab === "schedule" ? request : 0}
        />
      </details>
    </div>
  );
}
