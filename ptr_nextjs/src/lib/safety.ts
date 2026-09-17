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

export const SHARED_DATA_OPTIONS = [
  { value: "summary", label: "최근 28일 성과 개요" },
  { value: "audience", label: "최근 28일 연령·성별·국가별 시청자" },
];

export const APPLICATION_LIMITS = { idea: 5000, schedule: 300 };

export function validateApplicationInput({ fee, idea, schedule, sharedFields }: { fee: number; idea: string; schedule: string; sharedFields: string[] }) {
  if (!Number.isInteger(fee) || fee <= 0) return "희망 보수를 확인해 주세요.";
  if (!idea.trim() || idea.trim().length > APPLICATION_LIMITS.idea) return "콘텐츠 아이디어를 1~5000자로 입력해 주세요.";
  if (!schedule.trim() || schedule.trim().length > APPLICATION_LIMITS.schedule) return "가능 일정을 1~300자로 입력해 주세요.";
  const allowed = new Set(SHARED_DATA_OPTIONS.map(option => option.value));
  if (!sharedFields.every(field => allowed.has(field))) return "공유 항목을 확인해 주세요.";
  return "";
}
