import assert from "node:assert/strict";
import test from "node:test";
import {
  monthDays,
  moveMonth,
  scheduleCompleted,
  scheduleDateLabel,
  scheduleDay,
  scheduleStatus,
} from "../src/lib/schedule-display.ts";

const empty = { brief: null, submissions: [], publication: null, settlement: null };
test("KST 날짜는 브라우저 시간대와 UTC 자정에 영향받지 않는다", () => {
  assert.equal(scheduleDay("2026-10-01T16:00:00Z"), "2026-10-02");
  assert.equal(scheduleDay("2026-10-01"), "2026-10-01");
  assert.match(scheduleDateLabel("2026-10-01"), /시간 미정/);
  assert.match(scheduleDateLabel("2027-10-01T16:00:00Z"), /2027/);
  assert.equal(scheduleDay("not-a-date"), "");
  assert.equal(scheduleDay("2026-02-30"), "");
  assert.equal(scheduleDateLabel("2026-02-30"), "기한 확인 필요");
});
test("과거 기한과 파일 존재는 완료를 증명하지 않는다", () => {
  assert.equal(
    scheduleStatus(
      "publication_due_at",
      "2026-10-01T00:00:00Z",
      empty,
      Date.parse("2026-10-02T00:00:00Z"),
    ),
    "overdue",
  );
  assert.equal(
    scheduleCompleted("publication_due_at", {
      ...empty,
      publication: { url: "https://example.test/", confirmed_at: null },
    }),
    false,
  );
  assert.equal(
    scheduleCompleted("settlement_due_at", {
      ...empty,
      settlement: { status: "PAID", confirmed_at: null },
    }),
    false,
  );
  assert.equal(
    scheduleCompleted("publication_due_at", {
      ...empty,
      publication: { confirmed_at: "2026-10-01T00:00:00Z" },
    }),
    true,
  );
});
test("최신 반려 버전은 과거 승인보다 우선하며 완료는 확인 기록으로 판단한다", () => {
  const submissions = [
    { kind: "PLAN", version: 1, status: "APPROVED" },
    { kind: "PLAN", version: 2, status: "CHANGES_REQUESTED" },
  ];
  assert.equal(scheduleCompleted("plan_review_due_at", { ...empty, submissions }), false);
  assert.equal(scheduleCompleted("plan_due_at", { ...empty, submissions }), false);
  assert.equal(
    scheduleStatus("brief_due_at", null, {
      ...empty,
      brief: { created_at: "2026-10-01", acknowledged_at: null },
    }),
    "completed",
  );
  assert.equal(
    scheduleStatus("settlement_due_at", "2026-09-01", {
      ...empty,
      settlement: { confirmed_at: "2026-09-02" },
    }),
    "completed",
  );
});
test("날짜만 있는 기한은 KST 해당 날짜 종료까지 경과하지 않는다", () => {
  assert.equal(
    scheduleStatus("brief_due_at", "2026-10-01", empty, Date.parse("2026-10-01T23:59:00+09:00")),
    "scheduled",
  );
  assert.equal(
    scheduleStatus("brief_due_at", "2026-10-01", empty, Date.parse("2026-10-02T00:00:00+09:00")),
    "overdue",
  );
});
test("월 격자는 윤년과 연도 전환을 포함해 일요일부터 완전한 주를 만든다", () => {
  const february = monthDays("2028-02");
  assert.equal(february.length % 7, 0);
  assert.ok(february.includes("2028-02-29"));
  assert.equal(new Date(`${february[0]}T00:00Z`).getUTCDay(), 0);
  assert.equal(moveMonth("2026-12", 1), "2027-01");
  assert.equal(moveMonth("2027-01", -1), "2026-12");
});
