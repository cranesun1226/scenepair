export type ReviewState = "met" | "issue" | "uncertain" | "not_applicable";
export type ReviewRange = { start: number; end: number };
export type ReviewSummary = {
  id: string;
  title: string;
  status: string;
  status_label: string;
  created_at: string;
  expires_at: string;
  error_code: string;
};
export type ReviewRequirement = {
  id: string;
  quote: string;
  requirement: string;
  condition?: string;
  applicability?: "applies" | "not_applicable" | "uncertain";
  applicability_reason?: string;
  verification_scope?: "presence" | "all_occurrences";
};
export type ReviewFinding = ReviewRange & {
  state: ReviewState;
  evidence: string;
  suggestion: string;
  requirement_id?: string;
  category?: string;
  source_ids?: string[];
  observed_evidence?: { observation_id: string; evidence: string; state: ReviewState }[];
  comparison?: "resolved" | "unresolved" | "new_issue" | "unchanged";
  carried?: boolean;
  measurement?: {
    text: string;
    visible_seconds: number;
    min_seconds: number;
    first_visible: number | null;
    last_visible: number | null;
    until_end?: boolean;
  };
  frame_ids?: number[];
  transcript_indices?: number[];
  revision_id?: string;
};
export type ReviewFrame = ReviewRange & {
  id: number;
  time: number;
  scope: string;
  segment: number;
  url: string;
};
export type ReviewShot = {
  alternatives?: { batch: number; state: ReviewState; observation: string; suggestion: string }[];
  frame_id: number;
  state: ReviewState;
  observation: string;
  suggestion: string;
};
export type ReviewSource = {
  id: string;
  title: string;
  url: string;
  checked_at: string;
  effective_date: string;
};
export type Review = ReviewSummary & {
  duration: number | null;
  category: string;
  guideline_name: string;
  video_name: string;
  video_url: string;
  guideline_url: string;
  clip_urls: string[];
  export_url: string;
  media: { fps?: string | null; variable?: boolean; start_timecode?: string };
  conversation?: ReviewFollowup[];
  revisions?: {
    id: string;
    at: string;
    reason: string;
    requirement_ids: string[];
    before: ReviewState[];
    after: ReviewState[];
  }[];
  followups?: { questions: number; reevaluations: number } | null;
  parent_id?: string | null;
  comparison?: {
    parent?: string;
    parent_title?: string;
    changed?: ReviewRange[];
    matched_ratio?: number;
    fallback?: string;
  };
  requirements: ReviewRequirement[];
  transcript: (ReviewRange & { text: string })[];
  transcription_language?: string;
  proposal: { segments?: ReviewRange[]; reason?: string };
  segments: ReviewRange[];
  frames: ReviewFrame[];
  attempts: number;
  result: {
    summary?: string;
    checklist?: ReviewFinding[];
    checks?: ReviewFinding[];
    shots?: ReviewShot[];
    limitations?: string[];
    sources?: ReviewSource[];
    human_review_required?: boolean;
  };
};
export type ReviewEvidence = {
  ref: string;
  kind: "frame" | "sample" | "transcript" | "measurement";
  start: number;
  end: number;
  note: string;
};
export type ReviewMeasurement = {
  ref: string;
  text: string;
  start: number;
  end: number;
  visible_seconds: number;
  first_visible: number | null;
  last_visible: number | null;
  method: string;
};
export type ReviewFollowup = {
  id: string;
  kind: "question" | "reevaluation";
  status: "PENDING" | "RUNNING" | "DONE" | "FAILED";
  created_at: string;
  question?: string;
  requirement_ids?: string[];
  reason?: string;
  answer?: string;
  grounded?: boolean;
  evidence?: ReviewEvidence[];
  measurements?: ReviewMeasurement[];
  samples?: Record<string, { time: number; url: string }>;
  error_code?: string;
  revision_id?: string;
};
export type ReviewCollection = {
  csrf_token?: string;
  available: boolean;
  reviews: ReviewSummary[];
  limitations: string[];
  sources: ReviewSource[];
};
export const REVIEW_ACTIVE = new Set([
  "QUEUED",
  "PREPARING",
  "TRANSCRIBING",
  "LOCATING",
  "QUEUED_REVIEW",
  "EXTRACTING",
  "REVIEWING",
]);
export const REVIEW_STATE_LABELS = {
  met: "확인됨",
  issue: "수정 필요",
  uncertain: "추가 확인",
  not_applicable: "해당 없음",
};
export const REVIEW_CATEGORY_LABELS: Record<string, string> = {
  flow: "영상 흐름",
  disclosure: "유료광고 표시",
  claims: "표현·효능·가격",
  rights: "권리·개인정보",
  safety: "안전·시청자 보호",
  sector: "업종별 추가 검토",
};
export const REVIEW_ERRORS: Record<string, string> = {
  GUEST_SESSION_EXPIRED: "브라우저 보관 정보가 만료됐어요. 새로고침 후 다시 시작해 주세요.",
  GUEST_REVIEW_LIMIT: "오늘의 무료 검수 한도에 도달했어요. 24시간 후 다시 이용해 주세요.",
  CSRF_EXPIRED: "요청이 만료되었습니다. 새로고침한 뒤 다시 시도해 주세요.",
  INVALID_AI_RESULT: "검수 응답의 근거와 형식을 충분히 확인하지 못했습니다. 다시 시도해 주세요.",
  INCOMPLETE_AI_RESULT:
    "일부 요구사항이나 컷의 피드백이 누락되어 결과를 확정하지 않았습니다. 다시 시도해 주세요.",
  UNGROUNDED_GUIDELINE:
    "가이드라인의 원문 근거를 확인하지 못했습니다. 문서를 확인한 뒤 다시 시도해 주세요.",
  MEDIA_PROCESSING_FAILED:
    "영상을 처리하지 못했습니다. 파일이 정상 재생되는지 확인하거나 MP4로 변환해 새 검수를 시작해 주세요.",
  REVIEW_UNAVAILABLE: "검수 서비스를 준비 중입니다. 잠시 후 다시 확인해 주세요.",
  REVIEW_INPUTS_REQUIRED: "가이드라인 문서와 유료광고 영상을 모두 선택해 주세요.",
  REVIEW_CONSENT_REQUIRED: "업로드 권한과 AI 분석 안내에 동의해 주세요.",
  REVIEW_LIMIT:
    "동시에 3건, 하루 10건까지 검수할 수 있습니다. 기존 검수를 완료한 뒤 다시 시도해 주세요.",
  FILE_TOO_LARGE: "영상은 200MB, 가이드라인은 10MB까지 업로드할 수 있습니다.",
  UNSUPPORTED_FILE: "안내된 형식의 문서와 영상 파일을 선택해 주세요.",
  INVALID_VIDEO: "영상 파일을 읽을 수 없습니다. MP4, MOV 또는 WebM 원본을 확인해 주세요.",
  VIDEO_AUDIO_REQUIRED: "영상과 음성 트랙이 모두 필요합니다. 음성이 포함된 영상을 올려 주세요.",
  VIDEO_LIMIT_EXCEEDED: "영상은 30분 이내, 최대 4K 해상도로 준비해 주세요.",
  VIDEO_DURATION_UNKNOWN:
    "영상 파일에 재생 길이 정보가 없습니다. MP4로 변환하거나 다시 내보내기한 파일을 올려 주세요.",
  TOO_MANY_REQUIREMENTS:
    "가이드라인의 검수 조건이 60개를 넘어 한 번에 검수할 수 없습니다. 문서를 나누어 새 검수를 시작해 주세요.",
  DOCUMENT_TEXT_REQUIRED:
    "문서에서 충분한 텍스트를 찾지 못했습니다. 스캔 PDF 대신 텍스트 PDF, DOCX, TXT를 올려 주세요.",
  DOCUMENT_TOO_LONG: "가이드라인은 텍스트 3만 자 이내로 준비해 주세요.",
  INVALID_DOCUMENT:
    "가이드라인을 읽을 수 없습니다. 암호를 해제한 문서나 UTF-8 텍스트로 다시 올려 주세요.",
  INVALID_SEGMENTS:
    "광고 구간을 확인해 주세요. 영상 범위 안에서 겹치지 않는 구간을 최대 6개, 합계 10분까지 선택할 수 있습니다.",
  TOO_MANY_SCENES: "장면이 많아 한 번에 검수할 수 없습니다. 광고 구간을 더 짧게 선택해 주세요.",
  VISUAL_COVERAGE_LIMIT:
    "화면 분석량이 지원 범위를 초과했습니다. 30분 이내의 원본 영상인지 확인해 주세요.",
  INVALID_EVIDENCE_REFERENCE:
    "검수 근거를 원본 자막·이미지와 연결하지 못했습니다. 저장된 단계부터 다시 시도해 주세요.",
  SYNTHESIS_COVERAGE_LIMIT:
    "관찰 결과가 종합 검토 범위를 초과했습니다. 광고 구간을 나누어 검수해 주세요.",
  NO_REVIEW_REQUIREMENTS:
    "문서에서 검수할 조건을 찾지 못했습니다. 영상 제작 조건이 담긴 가이드라인을 확인해 주세요.",
  INCOMPLETE_GUIDELINE:
    "가이드라인 일부를 검수 항목으로 연결하지 못했습니다. 조건을 명확히 나누어 다시 시도해 주세요.",
  EMPTY_OR_LONG_TRANSCRIPT:
    "음성을 인식하지 못했거나 자막이 너무 깁니다. 음질과 영상 길이를 확인해 주세요.",
  AI_RATE_LIMIT: "AI 처리 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.",
  AI_QUOTA_EXCEEDED:
    "AI 서비스의 예산·크레딧 한도에 도달했습니다. 운영자가 한도를 확인한 뒤 다시 시도해 주세요.",
  AI_CONFIGURATION_ERROR: "AI 서비스 인증·권한 설정을 확인해야 합니다. 운영자에게 문의해 주세요.",
  INVALID_TRANSCRIPT:
    "추출한 자막의 시각과 내용을 확인하지 못했습니다. 음질과 영상 길이를 확인해 주세요.",
  AI_UNAVAILABLE: "AI 서비스에 연결하지 못했습니다. 저장된 단계부터 다시 시도할 수 있습니다.",
  WORKER_INTERRUPTED: "처리가 중단됐습니다. 저장된 단계부터 다시 시도해 주세요.",
  WORKER_RESTARTED:
    "서비스 점검·업데이트로 처리가 중단됐습니다. 저장된 단계부터 다시 시도해 주세요. 이 재시도는 횟수에 포함되지 않습니다.",
  REVIEW_BUSY: "현재 처리 중입니다. 상태가 바뀐 뒤 다시 시도해 주세요.",
  RETRY_LIMIT:
    "재시도 횟수를 모두 사용했습니다. 파일과 광고 구간을 확인해 새 검수를 시작해 주세요.",
  NOT_FOUND: "검수를 찾을 수 없습니다. 보관 기간이 지났거나 삭제되었을 수 있습니다.",
  INVALID_QUESTION: "질문은 300자 이내로 입력해 주세요.",
  PARENT_UNAVAILABLE: "원본 검수가 완료 상태가 아니거나 보관 기간이 지났어요.",
  FOLLOWUP_BUSY: "이전 요청을 처리하고 있어요. 답변 후 다시 보내 주세요.",
  QUESTION_LIMIT: "질문 한도에 도달했어요. 내일 다시 이용해 주세요.",
  REEVALUATION_LIMIT: "재판정 요청 한도에 도달했어요.",
  REASON_REQUIRED: "재판정이 필요한 이유를 적어 주세요.",
  INVALID_REQUIREMENT: "재판정할 조항을 확인해 주세요.",
  REVIEW_NOT_COMPLETED: "검수가 완료된 뒤 이용할 수 있어요.",
  FILES_EXPIRED: "보관 기간이 지나 원본을 다시 확인할 수 없어요.",
};
export function openFollowup(review: Pick<Review, "conversation">) {
  return (review.conversation || []).some(
    (item) => item.status === "PENDING" || item.status === "RUNNING",
  );
}
// Mirrors the server: a restart the worker caused does not use up one of the two retries.
export const REVIEW_FREE_RETRY = ["WORKER_RESTARTED"];
export function canRetryReview(review: Pick<Review, "attempts" | "error_code">) {
  return review.attempts < 2 || REVIEW_FREE_RETRY.includes(review.error_code);
}
export function reviewTime(seconds: number) {
  const value = Math.max(0, Math.floor(seconds));
  return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
}
export function validReviewRanges(ranges: ReviewRange[], duration: number) {
  const sorted = [...ranges].sort((a, b) => a.start - b.start);
  return (
    sorted.length > 0 &&
    sorted.length <= 6 &&
    sorted.every(
      (row, i) =>
        Number.isFinite(row.start) &&
        Number.isFinite(row.end) &&
        row.start >= 0 &&
        row.start < row.end &&
        row.end <= duration &&
        (i === 0 || sorted[i - 1].end <= row.start),
    ) &&
    sorted.reduce((total, row) => total + row.end - row.start, 0) <= 600
  );
}

export type ReviewExportKind =
  "fcpxml" | "xmeml" | "edl" | "csv" | "findings-srt" | "transcript-srt";
export const REVIEW_EXPORTS: { kind: ReviewExportKind; label: string; hint: string }[] = [
  { kind: "fcpxml", label: "Final Cut", hint: "FCPXML·DaVinci" },
  { kind: "xmeml", label: "Premiere", hint: "XML 시퀀스 마커" },
  { kind: "edl", label: "DaVinci EDL", hint: "타임라인 마커" },
  { kind: "findings-srt", label: "지적 자막", hint: "SRT 자막 트랙" },
  { kind: "csv", label: "표", hint: "CSV" },
  { kind: "transcript-srt", label: "원문 자막", hint: "SRT" },
];
const TIMECODE = /^\d{2}:[0-5]\d:[0-5]\d[:;]\d{2}$/;
export function validTimecode(value: string) {
  return value === "" || TIMECODE.test(value);
}
export function reviewExportUrl(
  review: Pick<Review, "export_url">,
  kind: ReviewExportKind,
  options: { met?: boolean; start?: string } = {},
) {
  const query = new URLSearchParams();
  if (options.met && kind !== "transcript-srt") query.set("met", "1");
  if (options.start && kind !== "findings-srt" && kind !== "transcript-srt")
    query.set("start", options.start);
  const suffix = query.toString();
  return `${review.export_url}${kind}/${suffix ? `?${suffix}` : ""}`;
}

export const REVIEW_COMPARISON_LABELS = {
  resolved: "해결됨",
  unresolved: "미해결",
  new_issue: "새 문제",
  unchanged: "변경 없음",
};
