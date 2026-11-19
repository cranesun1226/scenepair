"use client";

import { useId, useState } from "react";

import {
  REVIEW_EXPORTS,
  type Review,
  type ReviewExportKind,
  reviewExportUrl,
  validTimecode,
} from "@/lib/video-review";

export function ReviewExport({ review }: { review: Review }) {
  const [kind, setKind] = useState<ReviewExportKind>("fcpxml");
  const [met, setMet] = useState(false);
  const [start, setStart] = useState("");
  const startId = useId();
  const markers = kind === "fcpxml" || kind === "xmeml" || kind === "edl" || kind === "csv";
  const findings = kind !== "transcript-srt";
  const valid = !markers || validTimecode(start);
  const approximate = !review.media?.fps || review.media.variable;
  const selected = REVIEW_EXPORTS.find((item) => item.kind === kind);
  return (
    <section
      className="review-rail-section review-info-section review-export"
      aria-labelledby={`${startId}-title`}
    >
      <h3 id={`${startId}-title`}>편집툴로 내보내기</h3>
      <label className="review-export-format">
        <span>형식</span>
        <select value={kind} onChange={(event) => setKind(event.target.value as ReviewExportKind)}>
          {REVIEW_EXPORTS.map((item) => (
            <option key={item.kind} value={item.kind}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <div className="review-export-options">
        {findings ? (
          <label className="review-export-check">
            <input
              type="checkbox"
              checked={met}
              onChange={(event) => setMet(event.target.checked)}
            />
            확인됨 항목 포함
          </label>
        ) : null}
        {markers ? (
          <label className="review-export-start" htmlFor={startId}>
            <span>시작 타임코드</span>
            <input
              id={startId}
              inputMode="numeric"
              placeholder={review.media?.start_timecode || "00:00:00:00"}
              value={start}
              aria-invalid={!valid}
              onChange={(event) => setStart(event.target.value.trim())}
            />
          </label>
        ) : null}
      </div>
      <p className="small-muted review-export-hint">
        {!valid
          ? "예: 01:00:00:00"
          : approximate && markers
            ? "가변 프레임은 근사 위치"
            : selected?.hint}
      </p>
      <div className="review-actions">
        <a
          className="button review-export-download"
          href={valid ? reviewExportUrl(review, kind, { met, start }) : undefined}
          aria-disabled={!valid}
          download
        >
          내려받기
        </a>
      </div>
    </section>
  );
}
