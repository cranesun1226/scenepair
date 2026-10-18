import assert from "node:assert/strict";
import test from "node:test";
import { REVIEW_ERRORS, canRetryReview } from "../src/lib/video-review.ts";

test("a restart caused by the service does not use up the two user retries", () => {
  assert.equal(canRetryReview({ attempts: 1, error_code: "MEDIA_PROCESSING_FAILED" }), true);
  assert.equal(canRetryReview({ attempts: 2, error_code: "MEDIA_PROCESSING_FAILED" }), false);
  assert.equal(canRetryReview({ attempts: 2, error_code: "WORKER_INTERRUPTED" }), false);
  assert.equal(canRetryReview({ attempts: 2, error_code: "WORKER_RESTARTED" }), true);
  assert.match(REVIEW_ERRORS.WORKER_RESTARTED, /횟수에 포함되지 않습니다/);
});
