/** 현재 PPL 분류·탐색 연령대와 보수 표시. 서버 `matching/constants.py`와 PPL 분류를 맞춘다. */

export const PPL_TYPES = [
  {
    value: "BRANDED",
    label: "브랜디드 PPL",
    description:
      "광고주·제품을 중심으로 콘텐츠 자체를 기획합니다. 영상 상당 부분 또는 전체가 브랜드 이야기입니다.",
  },
  {
    value: "PLANNED",
    label: "기획 PPL",
    description:
      "기존 인플루언서 콘텐츠에 광고 구간을 기획해서 삽입합니다. 보통 1~3분, USP/소구점 전달·사용 장면을 담습니다.",
  },
  {
    value: "SIMPLE",
    label: "단순 PPL",
    description: "기존 콘텐츠 속 짧은 제품 노출/사용/언급입니다. 대략 30초 안팎~1분입니다.",
  },
  {
    value: "SHORTS",
    label: "쇼츠 PPL",
    description: "숏폼 자체를 광고 상품화합니다. 15~60초 내외 혹은 Shorts 한 편입니다.",
  },
];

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

export const AUDIENCE_AGE_OPTIONS = [
  { value: "age18-24", label: "18~24세" },
  { value: "age25-34", label: "25~34세" },
  { value: "age35-44", label: "35~44세" },
  { value: "age45-54", label: "45~54세" },
  { value: "age55-64", label: "55~64세" },
  { value: "age65-", label: "65세 이상" },
];

/** 금액 범위(최소·최대)를 목록 표시용 한 줄로 바꾼다. 비어 있으면 null. */
export function feeRangeLabel(
  min: number | string | null | undefined,
  max: number | string | null | undefined,
): string | null {
  const lo = min === "" || min == null || Number.isNaN(Number(min)) ? null : Number(min);
  const hi = max === "" || max == null || Number.isNaN(Number(max)) ? null : Number(max);
  if (lo == null) return null;
  if (hi == null) return lo === 0 ? null : `${lo.toLocaleString("ko-KR")}원~`;
  if (hi <= 0) return null;
  if (lo === 0) return `${hi.toLocaleString("ko-KR")}원 이하`;
  if (lo === hi) return `${lo.toLocaleString("ko-KR")}원`;
  return `${lo.toLocaleString("ko-KR")}~${hi.toLocaleString("ko-KR")}원`;
}
