"use client";

import { useEffect, useId, useRef, useState } from "react";

import { REVIEW_ERRORS, type Review, reviewTime } from "@/lib/video-review";

export function ReviewRevision({
  review,
  path,
  csrf,
  available,
  onCreated,
  onOpen,
}: {
  review: Review;
  path: string;
  csrf: string;
  available: boolean;
  onCreated: (review: Review) => void;
  onOpen: (id: string) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState("");
  const key = useRef("");
  const xhr = useRef<XMLHttpRequest | null>(null);
  useEffect(() => () => xhr.current?.abort(), []);
  const comparison = review.comparison;
  const changed = comparison?.changed || [];

  function upload() {
    if (!file || progress !== null) return;
    key.current ||= crypto.randomUUID();
    const body = new FormData();
    body.set("client_key", key.current);
    body.set("parent", review.id);
    body.set("video", file);
    setError("");
    setProgress(0);
    const request = new XMLHttpRequest();
    xhr.current = request;
    request.open("POST", path);
    request.setRequestHeader("X-CSRFToken", csrf);
    request.timeout = 20 * 60 * 1000;
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) setProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onload = () => {
      setProgress(null);
      try {
        const data = JSON.parse(request.responseText);
        if (request.status >= 200 && request.status < 300 && data.review?.id) {
          setFile(null);
          key.current = "";
          onCreated(data.review);
        } else setError(REVIEW_ERRORS[data.error] || "수정본을 올리지 못했어요.");
      } catch {
        setError("수정본을 올리지 못했어요.");
      }
    };
    request.onerror = request.ontimeout = () => {
      setProgress(null);
      setError("수정본을 올리지 못했어요.");
    };
    request.send(body);
  }

  return (
    <section className="review-section review-revision" aria-labelledby={id}>
      {review.parent_id ? (
        <div className="review-revision-summary">
          <span className="review-revision-chip">수정본</span>
          <button
            type="button"
            className="review-revision-parent"
            onClick={() => onOpen(review.parent_id!)}
          >
            원본: {comparison?.parent_title || "이전 검수"}
          </button>
          {comparison?.fallback ? (
            <span className="small-muted">원본 없이 전체 검수</span>
          ) : comparison?.matched_ratio !== undefined ? (
            <span className="small-muted">
              바뀐 구간 {changed.length}곳
              {changed.length
                ? ` · ${changed
                    .slice(0, 3)
                    .map((range) => `${reviewTime(range.start)}–${reviewTime(range.end)}`)
                    .join(", ")}${changed.length > 3 ? " 외" : ""}`
                : ""}
            </span>
          ) : null}
        </div>
      ) : null}
      {review.status === "COMPLETED" ? (
        <div className="review-revision-upload">
          <h3 id={id}>수정본 비교 재검수</h3>
          <p className="small-muted">바뀐 구간과 지적 조항만 다시 봐요</p>
          <div className="review-revision-row">
            <label className="button quiet review-revision-file">
              <input
                type="file"
                accept="video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm"
                disabled={!available || progress !== null}
                onChange={(event) => {
                  setError("");
                  setFile(event.target.files?.[0] || null);
                }}
              />
              <span>{file ? file.name : "수정본 영상 선택"}</span>
            </label>
            <button
              className="button"
              type="button"
              disabled={!file || !available || progress !== null}
              onClick={upload}
            >
              {progress === null ? "수정본 올리기" : `올리는 중 ${progress}%`}
            </button>
          </div>
          {error ? (
            <p className="review-revision-error" role="alert">
              {error}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
