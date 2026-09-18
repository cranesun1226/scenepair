/** 광고주 요청과 크리에이터 협업 조건이 공유하는 선택형 분류. 서버 `matching/constants.py`와 동일하게 유지한다. */

export const CATEGORIES = [
  "뷰티·패션",
  "테크·가전·IT",
  "식품·음료",
  "건강·운동",
  "생활·리빙",
  "게임",
  "여행·아웃도어",
  "육아·키즈",
  "교육·자기계발",
  "금융·재테크",
  "반려동물",
  "자동차",
  "엔터테인먼트·미디어",
  "기타",
];

export const CONTENT_FORMATS = [
  { value: "롱폼 영상 PPL", label: "롱폼 영상 PPL", hint: "기존 콘텐츠 흐름 속 제품 노출·언급" },
  { value: "브랜디드 전용 영상", label: "브랜디드 전용 영상", hint: "제품이 주제인 단독 영상 (리뷰·언박싱·튜토리얼)" },
  { value: "Shorts", label: "Shorts", hint: "60초 이하 숏폼" },
  { value: "상관 없음", label: "상관 없음" },
];

export const CAMPAIGN_OBJECTIVES = [
  "브랜드·제품 인지도",
  "제품 리뷰·구매 유도",
  "신제품·서비스 런칭",
  "채널 방문·가입 유도",
  "기타",
];

export const AUDIENCE_AGES = ["10~20대", "30~40대", "50대 이상"];
export const AUDIENCE_GENDERS = ["무관", "여성 중심", "남성 중심"];

export const SECONDARY_USE = ["없음", "게시 후 30일", "게시 후 90일", "협의"];
export const COMPETITOR_LIMIT = ["없음", "게시 후 30일", "게시 후 90일", "협의"];

export const AVAILABILITY = [
  { value: "ALWAYS", label: "상시 가능" },
  { value: "RANGE", label: "기간 지정" },
  { value: "FLEXIBLE", label: "제안별 협의" },
];

export const SCHEDULE_TYPES = [
  { value: "DATE", label: "게시 희망일" },
  { value: "RANGE", label: "기간 지정" },
  { value: "FLEXIBLE", label: "협의" },
];

export const REVISIONS = [0, 1, 2, 3];

// 이전 자유 입력값을 새 분류로 연결한다.
const LEGACY_FORMATS: Record<string, string> = { "YouTube 롱폼 PPL": "롱폼 영상 PPL" };

export function splitList(value: string): string[] {
  return (value || "")
    .split(",")
    .map(item => item.trim())
    .filter(Boolean)
    .map(item => LEGACY_FORMATS[item] || item);
}

const DATE_RANGE = /^(\d{4}-\d{2}-\d{2}) ~ (\d{4}-\d{2}-\d{2})$/;
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** 협업 가능 일정 문자열을 화면 상태로 되돌린다. */
export function parseAvailability(value: string) {
  const trimmed = (value || "").trim();
  if (trimmed === "상시 가능") return { type: "ALWAYS", from: "", until: "" };
  const range = DATE_RANGE.exec(trimmed);
  if (range) return { type: "RANGE", from: range[1], until: range[2] };
  if (trimmed === "제안별 협의") return { type: "FLEXIBLE", from: "", until: "" };
  return { type: "", from: "", until: "", legacy: trimmed };
}

export function composeAvailability(state: { type: string; from: string; until: string }) {
  if (state.type === "ALWAYS") return "상시 가능";
  if (state.type === "FLEXIBLE") return "제안별 협의";
  if (state.type === "RANGE" && state.from && state.until) return `${state.from} ~ ${state.until}`;
  return "";
}

/** 캠페인 희망 일정 문자열을 화면 상태로 되돌린다. */
export function parseSchedule(value: string) {
  const trimmed = (value || "").trim();
  if (trimmed === "협의" || trimmed === "상시 가능") return { type: "FLEXIBLE", date: "", from: "", until: "" };
  if (DATE_ONLY.test(trimmed)) return { type: "DATE", date: trimmed, from: "", until: "" };
  const range = DATE_RANGE.exec(trimmed);
  if (range) return { type: "RANGE", date: "", from: range[1], until: range[2] };
  return { type: "", date: "", from: "", until: "", legacy: trimmed };
}

export function composeSchedule(state: { type: string; date: string; from: string; until: string }) {
  if (state.type === "FLEXIBLE") return "협의";
  if (state.type === "DATE" && state.date) return state.date;
  if (state.type === "RANGE" && state.from && state.until) return `${state.from} ~ ${state.until}`;
  return "";
}

/** 목표 시청자 문자열을 연령대·성별 선택으로 되돌린다. */
export function parseAudience(value: string) {
  const trimmed = (value || "").trim();
  if (!trimmed || trimmed === "상관 없음") return { ages: [] as string[], gender: "무관" };
  const parts = trimmed.split("·").map(item => item.trim()).filter(Boolean);
  const ages = parts.filter(part => (AUDIENCE_AGES as string[]).includes(part));
  const gender = parts.find(part => (AUDIENCE_GENDERS as string[]).includes(part)) || "무관";
  if (ages.length + (gender === "무관" ? 0 : 1) === parts.length) return { ages, gender };
  return { ages: [] as string[], gender: "무관", legacy: trimmed };
}

export function composeAudience(state: { ages: string[]; gender: string }) {
  const parts = [...state.ages, ...(state.gender !== "무관" ? [state.gender] : [])];
  return parts.length ? parts.join(" · ") : "상관 없음";
}

/** 활용 권리 문자열을 2차 활용·경쟁사 제한 선택으로 되돌린다. */
export function parseRights(value: string) {
  const trimmed = (value || "").trim();
  const match = /^2차 활용: (.+) · 경쟁사 제한: (.+)$/.exec(trimmed);
  if (match) return { use: match[1], competitor: match[2] };
  if (!trimmed) return { use: "없음", competitor: "없음" };
  return { use: "협의", competitor: "없음", legacy: trimmed };
}

export function composeRights(state: { use: string; competitor: string }) {
  return `2차 활용: ${state.use} · 경쟁사 제한: ${state.competitor}`;
}

export function formatWon(value: number | null | undefined) {
  if (value === null || value === undefined || !value) return "";
  return value.toLocaleString("ko-KR");
}
