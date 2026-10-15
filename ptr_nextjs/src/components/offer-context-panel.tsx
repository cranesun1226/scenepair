"use client";

import type { ReactNode } from "react";
import { type Offer, type Room } from "@/lib/matching-api";
import type { RoomItem } from "@/lib/chat-summary";
import { offerFeeLines } from "@/lib/chat-presentation";
import { OfferCard } from "./matching-shared";
import { Tabs, TabPanel } from "./ui";
import { guardChatNavigation } from "./use-unsaved-changes";
import { ExternalResourceLink } from "./external-resource-link";

import { SchedulePanel } from "./schedule-panel";

type Side = "business" | "creator";
function ContextSummary({ offer, item, room }: { offer: Offer; item: RoomItem; room?: Room }) {
  const lines = offerFeeLines(offer);
  const fees =
    lines.length === 2 && lines[0].value === lines[1].value
      ? [{ label: "양측 제안 보수", value: lines[0].value }]
      : lines;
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
        <dl className="chat-fee-summary">
          {fees.map((line) => (
            <div key={line.label}>
              <dt>{line.label}</dt>
              <dd>{line.value}</dd>
            </div>
          ))}
        </dl>
      </div>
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
        compact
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
  onOpenRecord,
  onTabChange,
  nextAction,
}: {
  item: RoomItem;
  side: Side;
  csrf: string;
  onChanged: () => Promise<void>;
  setError: (error: string) => void;
  initialTab: string;
  request: number;
  room?: Room;
  onOpenRecord: (kind: "submission" | "brief" | "overview", id?: number) => void;
  onTabChange: (tab: string) => void;
  nextAction?: ReactNode;
}) {
  const tab = ["terms", "schedule"].includes(initialTab) ? initialTab : "summary";
  const offer = item.offer;
  if (!offer) return null;
  return (
    <div className="management-context">
      <Tabs
        label="협업 정보"
        value={tab}
        items={[
          { key: "summary", label: "진행" },
          { key: "terms", label: "조건" },
          { key: "schedule", label: "일정" },
        ]}
        onChange={(value) => guardChatNavigation(() => onTabChange(value))}
      />
      <TabPanel label="협업 정보" value={tab}>
        {tab === "summary" ? (
          <>
            <ContextSummary offer={offer} item={item} room={room} />
            {nextAction}
            {room &&
            (room.brief ||
              room.submissions.length > 0 ||
              room.publication ||
              room.settlement ||
              room.history?.brief_before ||
              room.history?.submission_before) ? (
              <section className="management-section">
                <h3>협업 자료</h3>
                {room?.brief ? (
                  <button
                    type="button"
                    className="chat-context-resource"
                    onClick={() => onOpenRecord("brief", room.brief!.id)}
                  >
                    <strong>제작 가이드 · v{room.brief.version}</strong>
                    <small>{room.brief.acknowledged_at ? "확인 완료" : "확인 대기"}</small>
                  </button>
                ) : null}
                {room
                  ? [...room.submissions]
                      .sort((a, b) => b.version - a.version || b.id - a.id)
                      .filter(
                        (row, index, rows) =>
                          rows.findIndex((other) => other.kind === row.kind) === index,
                      )
                      .map((submission) => (
                        <button
                          key={submission.id}
                          type="button"
                          className="chat-context-resource"
                          onClick={() => onOpenRecord("submission", submission.id)}
                        >
                          <strong>
                            {submission.kind === "PLAN" ? "기획안" : "영상 초안"} · v
                            {submission.version}
                          </strong>
                          <small>{submission.status_label}</small>
                        </button>
                      ))
                  : null}
                {room?.publication ? (
                  <ExternalResourceLink url={room.publication.url} label="공개 영상" />
                ) : null}
                <button
                  type="button"
                  className="button quiet management-records-link"
                  onClick={() => onOpenRecord("overview")}
                >
                  전체 기록 보기
                </button>
              </section>
            ) : null}
          </>
        ) : tab === "terms" ? (
          <ContextTerms
            offer={offer}
            side={side}
            csrf={csrf}
            reload={onChanged}
            setError={setError}
          />
        ) : (
          <SchedulePanel
            offer={offer}
            side={side}
            room={room}
            csrf={csrf}
            onChanged={onChanged}
            onError={setError}
            revealRequest={request}
          />
        )}
      </TabPanel>
    </div>
  );
}
