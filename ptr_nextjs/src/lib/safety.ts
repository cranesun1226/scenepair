export const REPORT_REASONS = [
  { value: "SPAM", label: "스팸·도배" },
  { value: "OFF_PLATFORM", label: "외부 유도" },
  { value: "ABUSE", label: "폭언·협박" },
  { value: "INAPPROPRIATE", label: "부적절한 제안" },
  { value: "OTHER", label: "기타" },
];

export const REPORT_DETAIL_LIMIT = 1000;

export function reportReasonLabel(value: string) {
  return REPORT_REASONS.find(reason => reason.value === value)?.label || "신고";
}

export function validateReportInput({ reason, detail }: { reason: string; detail: string }) {
  if (!REPORT_REASONS.some(reason_ => reason_.value === reason)) return "신고 사유를 선택해 주세요.";
  if (detail.trim().length > REPORT_DETAIL_LIMIT) return "신고 내용은 1000자 이하로 입력해 주세요.";
  return "";
}
