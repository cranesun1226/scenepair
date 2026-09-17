import assert from "node:assert/strict";
import test from "node:test";
import { REPORT_DETAIL_LIMIT, REPORT_REASONS, reportReasonLabel, validateApplicationInput, validateReportInput } from "../src/lib/safety.ts";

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
