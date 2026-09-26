import assert from "node:assert/strict";
import test from "node:test";
import { formatTotalWatchMinutes, formatWatchMinutes } from "../src/lib/creator-api.ts";

test("분 단위 총계가 0이어도 조회와 평균 시청이 있으면 1분 미만으로 보여준다", () => {
  assert.equal(formatTotalWatchMinutes(0, 4, 4), "1분 미만");
  assert.equal(formatTotalWatchMinutes(0, 0, 0), "0분");
  assert.equal(formatTotalWatchMinutes(null, 4, 4), "—");
});

test("총 시청시간은 일반 분 단위 표시와 일치한다", () => {
  assert.equal(formatTotalWatchMinutes(3, 9, 34), formatWatchMinutes(3));
  assert.equal(formatTotalWatchMinutes(0.5, 9, 34), "1분 미만");
});
