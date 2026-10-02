import assert from "node:assert/strict";
import test from "node:test";
import { applicationErrors, phoneLabel, REPORT_DETAIL_LIMIT, REPORT_REASONS, companyReputationLabel, creatorReputationLabel, normalizeWaitlistPhone, reportReasonLabel, validateApplicationInput, validatePitchInput, validateProposalInput, validateReportInput, validateScheduleInput, validateTermsInput, validateWaitlistInput } from "../src/lib/safety.ts";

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

test("지원 보수·유형·아이디어·일정·공유 항목을 전송 전에 검증한다", () => {
  const valid = { fee: 100000, pplType: "PLANNED", idea: "아이디어", schedule: "10월", sharedFields: ["summary"] };
  assert.equal(validateApplicationInput(valid), "");
  assert.equal(validateApplicationInput({ ...valid, fee: 0 }), "희망 보수 확정가를 1원 이상으로 입력해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, pplType: "BOGUS" }), "PPL 유형을 선택해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, idea: "" }), "콘텐츠 아이디어를 1~5000자로 입력해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, schedule: "" }), "");
  assert.equal(validateApplicationInput({ ...valid, schedule: " ".repeat(301) }), "");
  assert.equal(validateApplicationInput({ ...valid, schedule: "가".repeat(301) }), "가능 일정은 300자 이하로 입력해 주세요.");
  assert.equal(validateApplicationInput({ ...valid, sharedFields: ["unknown"] }), "공유 항목을 확인해 주세요.");
});

test("역제안 채널을 지원 검증보다 먼저 확인한다", () => {
  const valid = { channelId: "channel-1", fee: 100000, pplType: "SHORTS", idea: "아이디어", schedule: "10월", sharedFields: [] };
  assert.equal(validatePitchInput(valid), "");
  assert.equal(validatePitchInput({ ...valid, channelId: "" }), "역제안할 채널을 선택해 주세요.");
  assert.equal(validatePitchInput({ ...valid, pplType: "" }), "PPL 유형을 선택해 주세요.");
});

test("직접 제안 보수·메시지를 전송 전에 검증한다", () => {
  assert.equal(validateProposalInput({ feeMin: 100000, feeMax: 1000000, note: "함께 협업하고 싶습니다" }), "");
  assert.equal(validateProposalInput({ feeMin: "", feeMax: 1000000, note: "함께 협업하고 싶습니다" }), "제안 보수 최소 금액을 입력해 주세요.");
  assert.equal(validateProposalInput({ feeMin: 1000000, feeMax: 100000, note: "함께 협업하고 싶습니다" }), "제안 보수 최대 금액은 최소 금액 이상으로 입력해 주세요.");
  assert.equal(validateProposalInput({ feeMin: 100000, feeMax: 1000000, note: "  " }), "제안 메시지를 1~5000자로 입력해 주세요.");
  assert.equal(validateProposalInput({ feeMin: 100000, feeMax: 1000000, note: "가".repeat(5001) }), "제안 메시지를 1~5000자로 입력해 주세요.");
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
  assert.equal(companyReputationLabel({ completed_collabs: 2, active_collabs: 0 }), "완료한 협업 2건 · 진행 중 0건");
  assert.equal(creatorReputationLabel(null), "");
  assert.equal(companyReputationLabel(null), "");
});

test("담당자 전화번호를 국내 숫자 형식으로 통일한다", () => {
  assert.equal(normalizeWaitlistPhone("010-1234-5678"), "01012345678");
  assert.equal(normalizeWaitlistPhone("+82 10-1234-5678"), "01012345678");
  assert.equal(normalizeWaitlistPhone("02-123-4567"), "021234567");
  assert.equal(normalizeWaitlistPhone("1234"), "");
  assert.equal(normalizeWaitlistPhone(""), "");
});

test("상담 신청 광고주 정보와 담당자 연락처를 전송 전에 검증한다", () => {
  const valid = { name: "검증광고주", website: "https://company.co.kr", representative: "김담당", phone: "010-1234-5678", email: "manager@company.co.kr" };
  assert.equal(validateWaitlistInput(valid), "");
  assert.equal(validateWaitlistInput({ ...valid, name: "" }), "광고주명을 1~120자로 입력해 주세요.");
  assert.equal(validateWaitlistInput({ ...valid, website: "not-a-url" }), "광고주 사이트 URL을 https:// 형식으로 입력해 주세요.");
  assert.equal(validateWaitlistInput({ ...valid, representative: "  " }), "담당자 이름을 1~80자로 입력해 주세요.");
  assert.equal(validateWaitlistInput({ ...valid, phone: "1234" }), "담당자 전화번호를 확인해 주세요.");
  assert.equal(validateWaitlistInput({ ...valid, email: "not-an-email" }), "담당자 이메일을 확인해 주세요.");
});


test("보수는 브라우저가 원 단위로 정확하게 표현할 수 있는 정수만 허용한다", () => {
  for (const fee of [Number.MAX_SAFE_INTEGER + 1, 1.5, Infinity, NaN]) {
    assert.notEqual(validateApplicationInput({ fee, pplType: "PLANNED", idea: "아이디어", schedule: "협의", sharedFields: [] }), "");
    assert.notEqual(validateProposalInput({ feeMin: fee, feeMax: null, note: "제안" }), "");
    assert.notEqual(validateProposalInput({ feeMin: 1, feeMax: fee, note: "제안" }), "");
  }
});


test("광고주 신청은 필수 전화번호와 유효한 사이트를 필드별로 검증한다", () => {
  const valid = { name: "광고주", representative: "담당자", website: "https://example.com", contact_phone: "010-1234-5678", registration_number: "6223301831", registered_representative: "등록상 대표자" };
  assert.deepEqual(applicationErrors(valid), {});
  assert.equal(Object.keys(applicationErrors({ ...valid, contact_phone: "" }))[0], "contact_phone");
  assert.ok(applicationErrors({ ...valid, contact_phone: "abc", website: "javascript:alert(1)" }).website);
  assert.ok(applicationErrors({ ...valid, name: " ", representative: " " }).name);
  assert.equal(phoneLabel("01012345678"), "010-1234-5678");
  assert.equal(phoneLabel("0212345678"), "02-1234-5678");
  assert.equal(phoneLabel("0311234567"), "031-123-4567");
});
