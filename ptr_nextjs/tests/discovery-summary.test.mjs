import assert from "node:assert/strict";
import test from "node:test";
import { currentSummary } from "../src/lib/discovery-summary.ts";

test("숫자 스냅샷은 실제 0을 보존하며 누락·만료·미래 시각을 즉시 폐기한다", () => {
  const now = Date.parse("2026-10-14T07:00:00Z");
  const summary = {
    market: { videos: 0, channels: 0, advertisers: 0 },
    computed_at: new Date(now).toISOString(),
  };
  assert.equal(currentSummary(summary, now), summary);
  assert.equal(currentSummary(null, now), undefined);
  assert.equal(currentSummary({ ...summary, computed_at: "invalid" }, now), undefined);
  assert.equal(currentSummary(summary, now + 300_000), undefined);
  assert.equal(currentSummary(summary, now - 1), undefined);
});
