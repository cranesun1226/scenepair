"use client";

import { useId, useState } from "react";

import {
  REVIEW_ERRORS,
  type Review,
  type ReviewFollowup,
  openFollowup,
  reviewTime,
} from "@/lib/video-review";

const QUESTION_LIMIT = 300;
const EXAMPLES = ["고지 문구가 몇 초 보여?", "이 장면이 왜 문제야?"];

function Evidence({ item, onPlay }: { item: ReviewFollowup; onPlay: (time: number) => void }) {
  if (!item.evidence?.length) return null;
  return (
    <ul className="review-ask-evidence" aria-label="답변 근거">
      {item.evidence.map((row) => {
        const sample = row.kind === "sample" ? item.samples?.[row.ref] : undefined;
        return (
          <li key={row.ref}>
            <button type="button" onClick={() => onPlay(row.start)} title={row.note || undefined}>
              {sample ? (
                // Authenticated private images must bypass the public image cache.
                // eslint-disable-next-line @next/next/no-img-element
                <img src={sample.url} alt="" loading="lazy" />
              ) : null}
              <span>
                {row.ref} · {reviewTime(row.start)}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Answer({
  item,
  review,
  onPlay,
}: {
  item: ReviewFollowup;
  review: Review;
  onPlay: (time: number) => void;
}) {
  if (item.kind === "reevaluation") {
    const titles = (item.requirement_ids || [])
      .map((id) => review.requirements.find((row) => row.id === id)?.requirement || id)
      .join(", ");
    return (
      <li className="review-ask-item reevaluation">
        <p className="review-ask-question">재판정 요청 · {titles}</p>
        <p className="small-muted">
          {item.status === "DONE"
            ? "재판정을 반영했어요"
            : item.status === "FAILED"
              ? REVIEW_ERRORS[item.error_code || ""] || "재판정을 마치지 못했어요"
              : "재판정 중…"}
        </p>
      </li>
    );
  }
  return (
    <li className="review-ask-item">
      <p className="review-ask-question">{item.question}</p>
      {item.status === "DONE" ? (
        <>
          <p className={item.grounded ? "review-ask-answer" : "review-ask-answer ungrounded"}>
            {item.answer}
          </p>
          {item.measurements?.map((row) => (
            <p key={row.ref} className="review-ask-measure">
              {row.ref} “{row.text}” {row.visible_seconds.toFixed(1)}초 노출
            </p>
          ))}
          <Evidence item={item} onPlay={onPlay} />
        </>
      ) : item.status === "FAILED" ? (
        <p className="review-ask-answer ungrounded">
          {REVIEW_ERRORS[item.error_code || ""] || "답변하지 못했어요. 다시 질문해 주세요."}
        </p>
      ) : (
        <p className="small-muted" role="status">
          근거를 확인하는 중…
        </p>
      )}
    </li>
  );
}

export function ReviewAsk({
  review,
  busy,
  onAsk,
  onPlay,
}: {
  review: Review;
  busy: boolean;
  onAsk: (question: string) => Promise<boolean>;
  onPlay: (time: number) => void;
}) {
  const [question, setQuestion] = useState("");
  const id = useId();
  const items = review.conversation || [];
  const remaining = review.followups?.questions ?? 0;
  const waiting = openFollowup(review);
  const text = question.trim();
  const disabled = busy || waiting || remaining <= 0 || !text || text.length > QUESTION_LIMIT;
  return (
    <section className="review-rail-section review-info-section review-ask" aria-labelledby={id}>
      <h3 id={id}>이 결과에 질문하기</h3>
      {items.length ? (
        <ol className="review-ask-list">
          {items.map((item) => (
            <Answer key={item.id} item={item} review={review} onPlay={onPlay} />
          ))}
        </ol>
      ) : (
        <div className="review-ask-examples">
          {EXAMPLES.map((example) => (
            <button key={example} type="button" onClick={() => setQuestion(example)}>
              {example}
            </button>
          ))}
        </div>
      )}
      <form
        className="review-ask-form"
        onSubmit={async (event) => {
          event.preventDefault();
          if (disabled) return;
          if (await onAsk(text)) setQuestion("");
        }}
      >
        <label className="visually-hidden" htmlFor={`${id}-input`}>
          질문
        </label>
        <textarea
          id={`${id}-input`}
          rows={2}
          maxLength={QUESTION_LIMIT}
          placeholder="예: 고지 문구가 몇 초 보여?"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <div className="review-ask-actions">
          <span className="small-muted">
            {waiting ? "답변 준비 중" : `남은 질문 ${remaining}회`}
          </span>
          <button className="button" type="submit" disabled={disabled}>
            보내기
          </button>
        </div>
      </form>
      <p className="small-muted review-ask-note">답은 근거와 함께 · 판정은 안 바뀜</p>
    </section>
  );
}
