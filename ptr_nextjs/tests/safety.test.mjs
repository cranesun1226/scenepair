import assert from "node:assert/strict";
import test from "node:test";
import { REPORT_DETAIL_LIMIT, REPORT_REASONS, companyReputationLabel, creatorReputationLabel, reportReasonLabel, validateApplicationInput, validateProposalInput, validateReportInput, validateScheduleInput, validateTermsInput } from "../src/lib/safety.ts";

test("신고 사유 다섯 가지와 내용 길이 제한을 제공한다", () => {
  assert.deepEqual(REPORT_REASONS.map(reason => reason.value), ["SPAM", "OFF_PLATFORM", "ABUSE", "INAPPROPRIATE", "OTHER"]);
  assert.equal(REPORT_DETAIL_LIMIT, 1000);
  assert.equal(reportReasonLabel("OFF_PLATFORM"), "외부 유도");
  assert.equal(reportReasonLabel("UNKNOWN"), "신고");
});

test("사유 미선택과 초과 내용을 전송 전에 막는다", () => {
  assert.equal(validateReportInput({ reason: "", detail: "" }), "신고 사유를 선택해 주세요.");
  assert.equal(validateReportInput({ reason: "SPAM", detail: "가".repeat(1001) }), "신고 내용은 1000자 이하로 입력해 주세요.");
  assert.equal(validateReportInput({ reason: "SPAM", detail: "도배가 계속됩니다" }), "");
});

test("지원 보수·아이디어·일정·공유 항목을 전송 전에 검증한다", () => {
  const valid = { fee: 1000000, idea: "아이디어", schedule: "10월", sharedFields: ["summary"] };
  assert.equal(validateApplicationInput(valid), "");
  assert.equal(validateApplicationInput({ ...valid, fee: 0 }), "희망 보수를 확인해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, idea: "" }), "콘텐츠 아이디어를 1~5000자로 입력해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, schedule: " ".repeat(301) }), "가능 일정을 1~300자로 입력해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, sharedFields: ["unknown"] }), "공유 항목을 확인해 주세요.");
});

test("직접 제안 보수·메시지를 전송 전에 검증한다", () => {
  assert.equal(validateProposalInput({ fee: 1000000, note: "함께 협업하고 싶습니다" }), "");
  assert.equal(validateProposalInput({ fee: 0, note: "함께 협업하고 싶습니다" }), "제안 보수를 확인해 주세요.");
  assert.equal(validateProposalInput({ fee: 1000000, note: "  " }), "제안 메시지를 1~5000자로 입력해 주세요.");
  assert.equal(validateProposalInput({ fee: 1000000, note: "가".repeat(5001) }), "제안 메시지를 1~5000자로 입력해 주세요.");
});

test("최종 조건 길이를 전송 전에 검증한다", () => {
  assert.equal(validateTermsInput("보수 100만원"), "");
  assert.equal(validateTermsInput("  "), "최종 조건을 1~5000자로 입력해 주세요.");
  assert.equal(validateTermsInput("가".repeat(5001)), "최종 조건을 1~5000자로 입력해 주세요.");
});

test("일정안은 최소 하나의 기한과 진행 순서를 전송 전에 검증한다", () => {
  assert.equal(validateScheduleInput({}), "적어도 하나의 단계 기한을 입력해 주세요.");
  assert.equal(validateScheduleInput({ brief_due_at: "not-a-date" }), "일정 형식을 확인해 주세요.");
  assert.equal(validateScheduleInput({ brief_due_at: "2026-12-10T10:00", plan_due_at: "2026-12-01T10:00" }), "단계별 기한을 진행 순서대로 입력해 주세요.");
  assert.equal(validateScheduleInput({ brief_due_at: "2026-12-01T10:00", plan_due_at: "2026-12-10T10:00" }), "");
});

test("평판 지표를 한 줄 문구로 표시한다", () => {
  assert.equal(creatorReputationLabel({ completed_collabs: 3, active_collabs: 1 }), "완료한 협업 3건 · 진행 중 1건");
  assert.equal(companyReputationLabel({ completed_campaigns: 2, active_campaigns: 0 }), "완료한 캠페인 2건 · 진행 중 0건");
  assert.equal(creatorReputationLabel(null), "");
  assert.equal(companyReputationLabel(null), "");
});
