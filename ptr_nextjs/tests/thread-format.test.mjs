import assert from "node:assert/strict";
import test from "node:test";
import { chatSectionKey, consultationSectionKey, dDay, isOpenOfferRef, isPitchPending, offerHistoryResult, offerStage, timeAgo } from "../src/lib/thread-format.ts";

const NOW = new Date("2026-09-18T12:00:00+09:00").getTime();

test("상대 시간을 분·시간·일 단위로 표시한다", () => {
  assert.equal(timeAgo(new Date(NOW - 10_000).toISOString(), NOW), "방금 전");
  assert.equal(timeAgo(new Date(NOW - 5 * 60_000).toISOString(), NOW), "5분 전");
  assert.equal(timeAgo(new Date(NOW - 3 * 3_600_000).toISOString(), NOW), "3시간 전");
  assert.equal(timeAgo(new Date(NOW - 2 * 86_400_000).toISOString(), NOW), "2일 전");
});

test("7일이 지나면 월일로 표시하고 연도가 다르면 연도를 붙인다", () => {
  assert.equal(timeAgo(new Date(NOW - 10 * 86_400_000).toISOString(), NOW), "9월 8일");
  assert.equal(timeAgo("2025-12-25T12:00:00+09:00", NOW), "2025. 12월 25일");
});

test("비어 있거나 해석할 수 없는 시각은 빈 문자열을 반환한다", () => {
  assert.equal(timeAgo(null, NOW), "");
  assert.equal(timeAgo("", NOW), "");
  assert.equal(timeAgo("not-a-date", NOW), "");
});

test("제안 상태를 목록 뱃지용 5단계로 묶는다", () => {
  assert.deepEqual(offerStage("APPLIED"), { label: "검토 대기", tone: "info" });
  assert.deepEqual(offerStage("SENT"), { label: "응답 대기", tone: "warn" });
  assert.deepEqual(offerStage("COUNTER"), { label: "조율 중", tone: "warn" });
  assert.deepEqual(offerStage("INTERESTED"), { label: "협의 중", tone: "info" });
  assert.deepEqual(offerStage("SELECTED"), { label: "조건 확정 중", tone: "info" });
  assert.deepEqual(offerStage("CONFIRMED"), { label: "진행 중", tone: "success" });
  assert.deepEqual(offerStage("DECLINED"), { label: "종료", tone: "neutral" });
  assert.deepEqual(offerStage("WITHDRAWN"), { label: "종료", tone: "neutral" });
  assert.deepEqual(offerStage("EXPIRED"), { label: "종료", tone: "neutral" });
  assert.equal(offerStage("UNKNOWN"), null);
});

test("응답 기한을 D-day 뱃지로 표시한다", () => {
  assert.deepEqual(dDay(new Date(NOW - 1000).toISOString(), NOW), { label: "기한 만료", urgent: true });
  assert.deepEqual(dDay(new Date(NOW + 3 * 3_600_000).toISOString(), NOW), { label: "오늘 마감", urgent: true });
  assert.deepEqual(dDay(new Date(NOW + 2 * 86_400_000).toISOString(), NOW), { label: "D-2", urgent: true });
  assert.deepEqual(dDay(new Date(NOW + 9 * 86_400_000).toISOString(), NOW), { label: "D-9", urgent: false });
  assert.equal(dDay(null, NOW), null);
  assert.equal(dDay("not-a-date", NOW), null);
});

test("수락 전 역제안을 판정한다", () => {
  const live = { status: "APPLIED", source: "CREATOR_PITCHED", expires_at: new Date(NOW + 86_400_000).toISOString(), campaign: { status: "RECEIVED" } };
  assert.equal(isPitchPending(live, NOW), true);
  assert.equal(isPitchPending({ ...live, status: "INTERESTED" }, NOW), true);
  assert.equal(isPitchPending({ ...live, source: "CREATOR_APPLIED" }, NOW), false);
  assert.equal(isPitchPending({ ...live, status: "SELECTED" }, NOW), false);
  assert.equal(isPitchPending({ ...live, status: "DECLINED" }, NOW), false);
  assert.equal(isPitchPending({ ...live, expires_at: new Date(NOW - 1000).toISOString() }, NOW), false);
  assert.equal(isPitchPending({ ...live, campaign: { status: "CLOSED" } }, NOW), false);
  assert.equal(isPitchPending(null, NOW), false);
});

test("캠페인이 완료돼도 거절된 개별 제안은 무산으로 구분한다", () => {
  const result = (status, campaign) => offerHistoryResult({ status, campaign: { status: campaign } });
  assert.equal(result("CONFIRMED", "COMPLETED"), "완료");
  assert.equal(result("CONFIRMED", "CLOSED"), "중단");
  assert.equal(result("DECLINED", "COMPLETED"), "무산");
  assert.equal(result("EXPIRED", "COMPLETED"), "무산");
});

test("제안은 첫 대화 또는 확정부터 진행 중이며 종료가 우선한다", () => {
  const live = new Date(NOW + 86_400_000).toISOString();
  const past = new Date(NOW - 1000).toISOString();
  const offer = (status, hasTextMessage = false, expires_at = live, campaign = "RECEIVED") => ({ status, expires_at, campaign: { status: campaign }, room: { has_text_message: hasTextMessage } });
  for (const status of ["APPLIED", "SENT", "COUNTER", "INTERESTED", "SELECTED"]) {
    assert.equal(chatSectionKey(offer(status), NOW), "before");
    assert.equal(chatSectionKey(offer(status, true), NOW), "active");
  }
  assert.equal(chatSectionKey(offer("CONFIRMED"), NOW), "active");
  assert.equal(chatSectionKey(offer("DECLINED", true), NOW), "history");
  assert.equal(chatSectionKey(offer("WITHDRAWN", true), NOW), "history");
  assert.equal(chatSectionKey(offer("APPLIED", true, past), NOW), "history");
  assert.equal(chatSectionKey(offer("CONFIRMED", true, live, "CLOSED"), NOW), "history");
  assert.equal(chatSectionKey(offer("CONFIRMED", false, live, "COMPLETED"), NOW), "history");
});

test("상담방은 첫 대화 또는 확정부터 진행 중이며 종료가 우선한다", () => {
  assert.equal(consultationSectionKey("SOURCING"), "before");
  assert.equal(consultationSectionKey("NEEDS_INFO", true), "active");
  assert.equal(consultationSectionKey("AGREED"), "active");
  assert.equal(consultationSectionKey("CLOSED", true), "history");
  assert.equal(consultationSectionKey("COMPLETED", true), "history");
});

test("접촉 중 판정은 서버와 같은 기한형 4상태를 쓴다", () => {
  const live = new Date(NOW + 86_400_000).toISOString();
  const past = new Date(NOW - 1000).toISOString();
  for (const status of ["APPLIED", "SENT", "COUNTER", "INTERESTED"]) {
    assert.equal(isOpenOfferRef({ status, expires_at: live }, NOW), true);
    assert.equal(isOpenOfferRef({ status, expires_at: past }, NOW), false);
  }
  assert.equal(isOpenOfferRef({ status: "SELECTED", expires_at: past }, NOW), true);
  assert.equal(isOpenOfferRef({ status: "CONFIRMED", expires_at: past }, NOW), true);
  for (const status of ["DECLINED", "WITHDRAWN", "EXPIRED"]) {
    assert.equal(isOpenOfferRef({ status, expires_at: live }, NOW), false);
  }
  assert.equal(isOpenOfferRef(null, NOW), false);
});
