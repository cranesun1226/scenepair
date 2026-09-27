/** 탐색 필터·페이지와 URL 쿼리의 변환. 순수 함수만 두어 단위 테스트한다. */

export const MARKET_PARAM_KEYS = ["q", "ppl", "min", "max", "sort", "hide", "page", "campaign"];

/** 피드가 관리하는 키. 범위 밖 키는 읽지도 지우지도 않는다. */
export const DISCOVER_PARAM_KEYS = ["q", "ppl", "min", "max", "sort", "hide", "page"];
export const DISCOVERY_PARAM_KEYS = ["q", "ppl", "min", "max", "sort", "page", "campaign"];

export type MarketUrlState = {
  keyword: string;
  ppl: string[];
  min: string;
  max: string;
  ordering: string;
  hideContacted: boolean;
  page: number;
  campaign: string;
};

export type CompanyRegistration = "all" | "registered" | "external";

export function parseCompanyRegistrationParam(value: string | null): CompanyRegistration {
  return value === "registered" || value === "external" ? value : "all";
}

/** 검색어. 앞뒤 공백을 떼고 서버 상한(120자)으로 자른다. */
export function parseKeywordParam(value: string | null): string {
  return (value || "").trim().slice(0, 120);
}

/** PPL 다중 선택. 허용 코드만 순서대로, 중복 제거. */
export function parsePplParams(values: string[], allowed: string[]): string[] {
  const picked: string[] = [];
  for (const value of values) {
    if (allowed.includes(value) && !picked.includes(value)) picked.push(value);
  }
  return picked;
}

/** 금액 입력. 숫자 문자열만 살리고 앞 0을 정리한다. */
export function parseAmountParam(value: string | null): string {
  const trimmed = (value || "").trim();
  return /^\d{1,15}$/.test(trimmed) ? String(Number(trimmed)) : "";
}

/** 금액 범위. 최대가 최소보다 작으면 최대를 버린다. */
export function parseRangeParams(minRaw: string | null, maxRaw: string | null): { min: string; max: string } {
  const min = parseAmountParam(minRaw);
  let max = parseAmountParam(maxRaw);
  if (min !== "" && max !== "" && Number(max) < Number(min)) max = "";
  return { min, max };
}

/** 정렬. 허용 목록 밖이면 기본값. */
export function parseOrderingParam(value: string | null, allowed: string[], fallback: string): string {
  const trimmed = (value || "").trim();
  return allowed.includes(trimmed) ? trimmed : fallback;
}

/** 토글 플래그. 서버 판정(`1`·`true`)과 같은 기준이다. */
export function parseFlagParam(value: string | null): boolean {
  return ["1", "true"].includes((value || "").trim().toLowerCase());
}

/** 1-based 페이지. 무효하면 1. */
export function parsePageParam(value: string | null): number {
  const page = Number((value || "").trim());
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

/** URL에서 탐색 상태를 읽는다. 캠페인은 목록 대조가 필요해 원문을 둔다. */
export function readMarketParams(search: URLSearchParams, orderings: string[], orderingFallback: string, pplCodes: string[]): MarketUrlState {
  const { min, max } = parseRangeParams(search.get("min"), search.get("max"));
  return {
    keyword: parseKeywordParam(search.get("q")),
    ppl: parsePplParams(search.getAll("ppl"), pplCodes),
    min,
    max,
    ordering: parseOrderingParam(search.get("sort"), orderings, orderingFallback),
    hideContacted: parseFlagParam(search.get("hide")),
    page: parsePageParam(search.get("page")),
    campaign: (search.get("campaign") || "").trim(),
  };
}

function setOrDelete(params: URLSearchParams, key: string, value: string) {
  if (value) params.set(key, value);
  else params.delete(key);
}

function composeParams(state: MarketUrlState, orderingFallback: string, includePage: boolean, keys: string[]): URLSearchParams {
  const params = new URLSearchParams();
  if (keys.includes("q")) setOrDelete(params, "q", state.keyword);
  if (keys.includes("ppl")) for (const code of state.ppl) params.append("ppl", code);
  if (keys.includes("min")) setOrDelete(params, "min", state.min);
  if (keys.includes("max")) setOrDelete(params, "max", state.max);
  if (keys.includes("sort")) setOrDelete(params, "sort", state.ordering === orderingFallback ? "" : state.ordering);
  if (keys.includes("hide")) setOrDelete(params, "hide", state.hideContacted ? "1" : "");
  if (includePage && keys.includes("page")) setOrDelete(params, "page", state.page <= 1 ? "" : String(state.page));
  if (keys.includes("campaign")) setOrDelete(params, "campaign", state.campaign);
  return params;
}

/** 상태를 URL에 쓴다. 기본값은 생략하고 범위 밖 키는 손대지 않는다. */
export function writeMarketParams(url: URL, state: MarketUrlState, orderingFallback: string, keys: string[] = MARKET_PARAM_KEYS): void {
  for (const key of keys) url.searchParams.delete(key);
  const composed = composeParams(state, orderingFallback, true, keys);
  composed.forEach((value, key) => url.searchParams.append(key, value));
}

/** 상태의 정규 직렬화. URL 비교·페이지 단독 변경 판정에 쓴다. */
export function serializeMarketParams(state: MarketUrlState, orderingFallback: string, includePage = true, keys: string[] = MARKET_PARAM_KEYS): string {
  return composeParams(state, orderingFallback, includePage, keys).toString();
}

/** URL에서 범위 안 탐색 파라미터만 골라 직렬화한다. */
export function currentMarketParams(search: URLSearchParams, keys: string[] = MARKET_PARAM_KEYS): string {
  const picked = new URLSearchParams();
  for (const key of keys) {
    for (const value of search.getAll(key)) picked.append(key, value);
  }
  return picked.toString();
}
