"use client";

import { useState } from "react";

import {
  REVIEW_COMPARISON_LABELS,
  REVIEW_STATE_LABELS,
  type Review,
  type ReviewFinding,
  type ReviewState,
  reviewTime,
} from "@/lib/video-review";

import { Badge } from "./ui";

const ORDER: Record<ReviewState, number> = { issue: 0, uncertain: 1, met: 2, not_applicable: 3 };
const MAX_FRAMES = 4;

export function StateBadge({ state }: { state: ReviewState }) {
  return (
    <Badge
      tone={
        state === "issue"
          ? "danger"
          : state === "uncertain"
            ? "warn"
            : state === "not_applicable"
              ? "neutral"
              : "success"
      }
    >
      {REVIEW_STATE_LABELS[state]}
    </Badge>
  );
}

export function sortClauses(rows: ReviewFinding[]) {
  return [...rows].sort((a, b) => ORDER[a.state] - ORDER[b.state] || a.start - b.start);
}

export function clauseVerdict(row: ReviewFinding) {
  return row.evidence.split("\n")[0]?.trim() || row.evidence;
}

export function ReviewClauses({
  review,
  rows,
  selected,
  onPlay,
  onInspect,
  reevaluation,
}: {
  review: Review;
  rows: ReviewFinding[];
  selected?: string;
  onPlay: (time: number) => void;
  onInspect: (title: string, row: ReviewFinding, origin: HTMLElement) => void;
  reevaluation?: {
    remaining: number;
    waiting: boolean;
    submit: (requirementId: string, reason: string) => Promise<boolean>;
  };
}) {
  const [asking, setAsking] = useState("");
  const [reason, setReason] = useState("");
  const frames = new Map(review.frames.map((frame) => [frame.id, frame]));
  return (
    <div className="review-clauses">
      {sortClauses(rows).map((row) => {
        const requirement = review.requirements.find((item) => item.id === row.requirement_id);
        const title = requirement?.requirement || "가이드라인";
        const open = row.state === "issue" || row.state === "uncertain";
        const evidence = (row.frame_ids || [])
          .map((id) => frames.get(id))
          .filter((frame) => frame !== undefined)
          .slice(0, MAX_FRAMES);
        return (
          <article
            key={row.requirement_id}
            className={open ? "review-clause" : "review-clause compact"}
            aria-current={selected === title ? "true" : undefined}
          >
            <header className="review-clause-head">
              <StateBadge state={row.state} />
              {row.revision_id ? <span className="review-clause-revised">재판정됨</span> : null}
              {row.comparison ? (
                <span className={`review-clause-compare ${row.comparison}`}>
                  {REVIEW_COMPARISON_LABELS[row.comparison]}
                </span>
              ) : null}
              <span className="review-clause-id">{row.requirement_id}</span>
              <strong className="review-clause-title">{title}</strong>
              <span className="review-clause-time">
                {reviewTime(row.start)}
                {row.end > row.start ? `–${reviewTime(row.end)}` : ""}
              </span>
            </header>
            {open ? (
              <>
                <div className="review-clause-flow">
                  {requirement?.quote ? (
                    <div>
                      <span className="review-clause-label">가이드 원문</span>
                      <blockquote>{requirement.quote}</blockquote>
                    </div>
                  ) : null}
                  <div>
                    <span className="review-clause-label">판단</span>
                    <p>{clauseVerdict(row)}</p>
                    {row.measurement ? (
                      <button
                        type="button"
                        className={
                          row.measurement.visible_seconds >= row.measurement.min_seconds
                            ? "review-clause-measure ok"
                            : "review-clause-measure short"
                        }
                        onClick={() => onPlay(row.measurement?.first_visible ?? row.start)}
                      >
                        노출 {row.measurement.visible_seconds.toFixed(1)}초
                        {row.measurement.until_end ? " 이상" : ""} · 기준{" "}
                        {row.measurement.min_seconds}초
                      </button>
                    ) : null}
                  </div>
                </div>
                {evidence.length ? (
                  <div className="review-clause-frames" aria-label="근거 장면">
                    {evidence.map((frame) => (
                      <button
                        key={frame.id}
                        type="button"
                        className="review-clause-frame"
                        onClick={() => onPlay(frame.time)}
                        aria-label={`${reviewTime(frame.time)} 장면 재생`}
                      >
                        {/* Authenticated private images must bypass the public image cache. */}
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={frame.url} alt="" loading="lazy" />
                        <span>{reviewTime(frame.time)}</span>
                      </button>
                    ))}
                  </div>
                ) : null}
                {row.suggestion ? (
                  <div className={`review-clause-fix ${row.state}`}>
                    <span className="review-clause-label">수정 제안</span>
                    <p>{row.suggestion}</p>
                  </div>
                ) : null}
              </>
            ) : null}
            <div className="review-clause-actions">
              <button className="button quiet" type="button" onClick={() => onPlay(row.start)}>
                ▶ {reviewTime(row.start)} 재생
              </button>
              <button
                className="button quiet"
                type="button"
                onClick={(event) => onInspect(title, row, event.currentTarget)}
              >
                근거 자세히
              </button>
              {reevaluation && row.requirement_id ? (
                <button
                  className="button quiet"
                  type="button"
                  aria-expanded={asking === row.requirement_id}
                  disabled={reevaluation.waiting || reevaluation.remaining <= 0}
                  onClick={() => {
                    setReason("");
                    setAsking(asking === row.requirement_id ? "" : row.requirement_id!);
                  }}
                >
                  재판정 요청
                </button>
              ) : null}
            </div>
            {reevaluation && asking === row.requirement_id ? (
              <form
                className="review-clause-reevaluate"
                onSubmit={async (event) => {
                  event.preventDefault();
                  const text = reason.trim();
                  if (!text || reevaluation.waiting) return;
                  if (await reevaluation.submit(row.requirement_id!, text)) setAsking("");
                }}
              >
                <label htmlFor={`reevaluate-${row.requirement_id}`}>다시 볼 이유</label>
                <textarea
                  id={`reevaluate-${row.requirement_id}`}
                  rows={2}
                  maxLength={500}
                  placeholder="예: 0:13에 고지가 보입니다"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                />
                <div>
                  <span className="small-muted">남은 재판정 {reevaluation.remaining}회</span>
                  <button
                    className="button"
                    type="submit"
                    disabled={!reason.trim() || reevaluation.waiting}
                  >
                    요청하기
                  </button>
                </div>
              </form>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}
