/** 광고주 요청이 공유하는 선택형 분류. 서버 `matching/constants.py`와 동일하게 유지한다. */

export const PPL_TYPES = [
  { value: "BRANDED", label: "브랜디드 PPL", description: "광고주·제품을 중심으로 콘텐츠 자체를 기획합니다. 영상 상당 부분 또는 전체가 브랜드 이야기입니다." },
  { value: "PLANNED", label: "기획 PPL", description: "기존 인플루언서 콘텐츠에 광고 구간을 기획해서 삽입합니다. 보통 1~3분, USP/소구점 전달·사용 장면을 담습니다." },
  { value: "SIMPLE", label: "단순 PPL", description: "기존 콘텐츠 속 짧은 제품 노출/사용/언급입니다. 대략 30초 안팎~1분입니다." },
  { value: "SHORTS", label: "쇼츠 PPL", description: "숏폼 자체를 광고 상품화합니다. 15~60초 내외 혹은 Shorts 한 편입니다." },
];

export function pplTypeLabel(value: string | null | undefined): string | null {
  return PPL_TYPES.find(item => item.value === value)?.label || null;
}

/** 단일 확정가를 표시용 한 줄로 바꾼다. 비어 있으면 null. */
export function feeWonLabel(value: number | string | null | undefined): string | null {
  if (value === "" || value == null || Number.isNaN(Number(value))) return null;
  const amount = Number(value);
  if (amount <= 0) return null;
  return `${amount.toLocaleString("ko-KR")}원`;
}

/** CPV(원/회)를 표시용 한 줄로 바꾼다. 비어 있으면 null. */
export function cpvLabel(value: number | string | null | undefined): string | null {
  if (value === "" || value == null || Number.isNaN(Number(value))) return null;
  return `${Number(value).toLocaleString("ko-KR")}원/회`;
}

export const CAMPAIGN_OBJECTIVES = [
  "브랜드·제품 인지도",
  "제품 리뷰·구매 유도",
  "신제품·서비스 런칭",
  "채널 방문·가입 유도",
  "기타",
];

export const AUDIENCE_AGE_OPTIONS = [
  { value: "age18-24", label: "18~24세" }, { value: "age25-34", label: "25~34세" },
  { value: "age35-44", label: "35~44세" }, { value: "age45-54", label: "45~54세" },
  { value: "age55-64", label: "55~64세" }, { value: "age65-", label: "65세 이상" },
];
export const AUDIENCE_AGES = AUDIENCE_AGE_OPTIONS.map(item => item.label);
export const AUDIENCE_GENDERS = ["전체", "여성", "남성"];

export const SECONDARY_USE = ["없음", "게시 후 30일", "게시 후 90일", "협의"];
export const COMPETITOR_LIMIT = ["없음", "게시 후 30일", "게시 후 90일", "협의"];

export const FEE_BOUNDARIES = [
  { value: "0", label: "0" },
  { value: "1000000", label: "100만" },
  { value: "3000000", label: "300만" },
  { value: "5000000", label: "500만" },
  { value: "10000000", label: "1,000만" },
  { value: "30000000", label: "3,000만" },
  { value: "50000000", label: "5,000만" },
  { value: "100000000", label: "1억" },
  { value: "inf", label: "∞" },
];

/** 금액 범위(최소·최대)를 목록 표시용 한 줄로 바꾼다. 비어 있으면 null. */
export function feeRangeLabel(min: number | string | null | undefined, max: number | string | null | undefined): string | null {
  const lo = min === "" || min == null || Number.isNaN(Number(min)) ? null : Number(min);
  const hi = max === "" || max == null || Number.isNaN(Number(max)) ? null : Number(max);
  if (lo == null) return null;
  if (hi == null) return lo === 0 ? null : `${lo.toLocaleString("ko-KR")}원~`;
  if (hi <= 0) return null;
  if (lo === 0) return `${hi.toLocaleString("ko-KR")}원 이하`;
  if (lo === hi) return `${lo.toLocaleString("ko-KR")}원`;
  return `${lo.toLocaleString("ko-KR")}~${hi.toLocaleString("ko-KR")}원`;
}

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
  if (!trimmed || trimmed === "상관 없음") return { ages: [] as string[], gender: "전체" };
  const parts = trimmed.split("·").map(item => item.trim()).filter(Boolean);
  const ages = parts.filter(part => (AUDIENCE_AGES as string[]).includes(part));
  const gender = parts.find(part => (AUDIENCE_GENDERS as string[]).includes(part)) || "전체";
  if (ages.length + (gender === "전체" ? 0 : 1) === parts.length) return { ages, gender };
  return { ages: [] as string[], gender: "전체", legacy: trimmed };
}

export function composeAudience(state: { ages: string[]; gender: string }) {
  const parts = [...state.ages, ...(state.gender !== "전체" ? [state.gender] : [])];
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
