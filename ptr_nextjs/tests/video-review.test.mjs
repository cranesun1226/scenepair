import assert from "node:assert/strict";
import test from "node:test";
import {
  REVIEW_ERRORS,
  REVIEW_EXPORTS,
  canRetryReview,
  reviewExportUrl,
  validTimecode,
} from "../src/lib/video-review.ts";

test("a restart caused by the service does not use up the two user retries", () => {
  assert.equal(canRetryReview({ attempts: 1, error_code: "MEDIA_PROCESSING_FAILED" }), true);
  assert.equal(canRetryReview({ attempts: 2, error_code: "MEDIA_PROCESSING_FAILED" }), false);
  assert.equal(canRetryReview({ attempts: 2, error_code: "WORKER_INTERRUPTED" }), false);
  assert.equal(canRetryReview({ attempts: 2, error_code: "WORKER_RESTARTED" }), true);
  assert.match(REVIEW_ERRORS.WORKER_RESTARTED, /횟수에 포함되지 않습니다/);
});

test("export links carry only the options each format uses", () => {
  const review = { export_url: "/api/matching/video-reviews/r1/exports/" };
  assert.equal(reviewExportUrl(review, "fcpxml"), "/api/matching/video-reviews/r1/exports/fcpxml/");
  assert.equal(
    reviewExportUrl(review, "xmeml", { met: true, start: "01:00:00;00" }),
    "/api/matching/video-reviews/r1/exports/xmeml/?met=1&start=01%3A00%3A00%3B00",
  );
  assert.equal(
    reviewExportUrl(review, "findings-srt", { met: true, start: "01:00:00:00" }),
    "/api/matching/video-reviews/r1/exports/findings-srt/?met=1",
  );
  assert.equal(
    reviewExportUrl(review, "transcript-srt", { met: true, start: "01:00:00:00" }),
    "/api/matching/video-reviews/r1/exports/transcript-srt/",
  );
  assert.ok(REVIEW_EXPORTS.every((item) => item.label.length <= 16 && item.hint.length <= 16));
});

test("start timecodes use hh:mm:ss:ff or drop-frame semicolons", () => {
  for (const value of ["", "01:00:00:00", "00:59:59;29"]) assert.equal(validTimecode(value), true);
  for (const value of ["1:00:00:00", "00:60:00:00", "01:00:00", "aa:bb:cc:dd"])
    assert.equal(validTimecode(value), false);
});
