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
  { value: "summary", label: "최근 28일 성과" },
  { value: "audience", label: "최근 28일 연령·성별·국가별 시청자" },
];

export const APPLICATION_LIMITS = { idea: 5000, schedule: 300 };

export function validateFeeRange(feeMin: number, feeMax: number | null, label: string) {
  if (!Number.isSafeInteger(feeMin) || feeMin < 0) return `${label} 최소 금액을 입력해 주세요.`;
  if (feeMax !== null && (!Number.isSafeInteger(feeMax) || feeMax < feeMin)) return `${label} 최대 금액은 최소 금액 이상으로 입력해 주세요.`;
  if (feeMin === 0 && (feeMax === null || feeMax === 0)) return `${label}을 입력해 주세요.`;
  return "";
}

export function validateExactFee(fee: number, label: string) {
  if (!Number.isSafeInteger(fee) || fee <= 0) return `${label} 확정가를 1원 이상으로 입력해 주세요.`;
  return "";
}

export function validatePplType(pplType: string) {
  if (!["BRANDED", "PLANNED", "SIMPLE", "SHORTS"].includes(pplType)) return "PPL 유형을 선택해 주세요.";
  return "";
}

export function validatePplPrices(prices: Record<string, number>) {
  const entries = Object.entries(prices);
  if (!entries.length) return "제공하는 PPL 유형의 확정가를 1개 이상 입력해 주세요.";
  for (const [code, amount] of entries) {
    const typeError = validatePplType(code);
    if (typeError) return typeError;
    const feeError = validateExactFee(amount, "희망 보수");
    if (feeError) return feeError;
  }
  return "";
}

export function validateApplicationInput({ fee, pplType, idea, schedule, sharedFields }: { fee: number; pplType: string; idea: string; schedule: string; sharedFields: string[] }) {
  const feeError = validateExactFee(fee, "희망 보수");
  if (feeError) return feeError;
  const typeError = validatePplType(pplType);
  if (typeError) return typeError;
  if (!idea.trim() || idea.trim().length > APPLICATION_LIMITS.idea) return "콘텐츠 아이디어를 1~5000자로 입력해 주세요.";
  if (!schedule.trim() || schedule.trim().length > APPLICATION_LIMITS.schedule) return "가능 일정을 1~300자로 입력해 주세요.";
  const allowed = new Set(SHARED_DATA_OPTIONS.map(option => option.value));
  if (!sharedFields.every(field => allowed.has(field))) return "공유 항목을 확인해 주세요.";
  return "";
}

export function validatePitchInput({ channelId, fee, pplType, idea, schedule, sharedFields }: { channelId: string; fee: number; pplType: string; idea: string; schedule: string; sharedFields: string[] }) {
  if (!channelId) return "역제안할 채널을 선택해 주세요.";
  return validateApplicationInput({ fee, pplType, idea, schedule, sharedFields });
}

export const PROPOSAL_LIMITS = { note: 5000 };

export function validateProposalInput({ feeMin, feeMax, note }: { feeMin: number; feeMax: number | null; note: string }) {
  const feeError = validateFeeRange(feeMin, feeMax, "제안 보수");
  if (feeError) return feeError;
  if (!note.trim() || note.trim().length > PROPOSAL_LIMITS.note) return "제안 메시지를 1~5000자로 입력해 주세요.";
  return "";
}

export const TERMS_LIMIT = 5000;

export function validateTermsInput(text: string) {
  const trimmed = text.trim();
  if (!trimmed || trimmed.length > TERMS_LIMIT) return "최종 조건을 1~5000자로 입력해 주세요.";
  return "";
}

export function creatorReputationLabel(reputation: { completed_collabs: number; active_collabs: number } | null) {
  if (!reputation) return "";
  return `완료한 협업 ${reputation.completed_collabs}건 · 진행 중 ${reputation.active_collabs}건`;
}

export function companyReputationLabel(reputation: { completed_collabs: number; active_collabs: number } | null) {
  if (!reputation) return "";
  return `완료한 협업 ${reputation.completed_collabs}건 · 진행 중 ${reputation.active_collabs}건`;
}

export const WAITLIST_LIMITS = { name: 120, representative: 80, email: 254 };

/** 담당자 전화번호를 숫자만 남기고 국내 형식으로 통일한다. 실패하면 빈 문자열을 반환한다. */
export function normalizeWaitlistPhone(raw: string) {
  const digits = raw.replace(/\D/g, "");
  const compact = raw.replace(/[\s-]/g, "");
  const local = compact.startsWith("+82") && digits.startsWith("82") ? `0${digits.slice(2)}` : digits;
  return /^0\d{8,10}$/.test(local) ? local : "";
}

function isHttpUrl(value: string) {
  try {
    const url = new URL(value.trim());
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

function isEmail(value: string) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
}

export function validateWaitlistInput({ name, website, representative, phone, email }: { name: string; website: string; representative: string; phone: string; email: string }) {
  if (!name.trim() || name.trim().length > WAITLIST_LIMITS.name) return "광고주명을 1~120자로 입력해 주세요.";
  if (!isHttpUrl(website)) return "광고주 사이트 URL을 https:// 형식으로 입력해 주세요.";
  if (!representative.trim() || representative.trim().length > WAITLIST_LIMITS.representative) return "담당자 이름을 1~80자로 입력해 주세요.";
  if (!normalizeWaitlistPhone(phone)) return "담당자 전화번호를 확인해 주세요.";
  const trimmedEmail = email.trim();
  if (!isEmail(trimmedEmail) || trimmedEmail.length > WAITLIST_LIMITS.email) return "담당자 이메일을 확인해 주세요.";
  return "";
}

export const SCHEDULE_FIELDS = ["brief_due_at", "plan_due_at", "plan_review_due_at", "draft_due_at", "draft_review_due_at", "publication_due_at", "settlement_due_at"];

export function validateScheduleInput(dates: Record<string, string>) {
  const picked: number[] = [];
  for (const field of SCHEDULE_FIELDS) {
    const raw = (dates[field] || "").trim();
    if (!raw) continue;
    const time = Date.parse(raw);
    if (Number.isNaN(time)) return "일정 형식을 확인해 주세요.";
    picked.push(time);
  }
  if (!picked.length) return "적어도 하나의 단계 기한을 입력해 주세요.";
  for (let index = 1; index < picked.length; index++) {
    if (picked[index] < picked[index - 1]) return "단계별 기한을 진행 순서대로 입력해 주세요.";
  }
  return "";
}


export type BusinessApplication = { name: string; website: string; representative: string; contact_phone: string; registration_number?: string; registered_representative?: string };
export const EMPTY_APPLICATION: BusinessApplication = { name: "", website: "", representative: "", contact_phone: "", registration_number: "", registered_representative: "" };
export type ApplicationErrors = Partial<Record<keyof BusinessApplication, string>>;

export function applicationErrors(value: BusinessApplication): ApplicationErrors {
  const errors: ApplicationErrors = {};
  if (!value.name.trim() || value.name.trim().length > 120) errors.name = "광고주명을 1~120자로 입력해 주세요.";
  if (!value.representative.trim() || value.representative.trim().length > 80) errors.representative = "담당자 이름을 1~80자로 입력해 주세요.";
  if (!isHttpUrl(value.website) || value.website.length > 200) errors.website = "https://로 시작하는 광고주 사이트 주소를 입력해 주세요.";
  if (!normalizeWaitlistPhone(value.contact_phone)) errors.contact_phone = "연락 가능한 전화번호를 입력해 주세요. 예: 010-1234-5678";
  if (!/^\d{3}-?\d{2}-?\d{5}$/.test(value.registration_number || "")) errors.registration_number = "사업자등록번호 10자리를 입력해 주세요.";
  if (!value.registered_representative?.trim()) errors.registered_representative = "등록증의 대표자 이름을 입력해 주세요.";
  return errors;
}

export function phoneLabel(phone: string): string {
  const digits = normalizeWaitlistPhone(phone);
  if (digits.length === 11) return `${digits.slice(0, 3)}-${digits.slice(3, 7)}-${digits.slice(7)}`;
  if (digits.startsWith("02")) return `${digits.slice(0, 2)}-${digits.slice(2, -4)}-${digits.slice(-4)}`;
  return digits.length === 10 ? `${digits.slice(0, 3)}-${digits.slice(3, 6)}-${digits.slice(6)}` : phone;
}
