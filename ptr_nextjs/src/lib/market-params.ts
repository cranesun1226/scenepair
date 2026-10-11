export const MARKET_PARAM_KEYS = ["q", "ppl", "min", "max", "sort", "hide", "page"];

export type MarketUrlState = {
  keyword: string;
  ppl: string[];
  min: string;
  max: string;
  ordering: string;
  hideContacted: boolean;
  page: number;
};

export function parseKeywordParam(value: string | null): string {
  return (value || "").trim().slice(0, 120);
}

export function parsePplParams(values: string[], allowed: string[]): string[] {
  const picked: string[] = [];
  for (const value of values) {
    if (allowed.includes(value) && !picked.includes(value)) picked.push(value);
  }
  return picked;
}

export function parseAmountParam(value: string | null): string {
  const trimmed = (value || "").trim();
  return /^\d{1,15}$/.test(trimmed) ? String(Number(trimmed)) : "";
}

export function parseRangeParams(
  minRaw: string | null,
  maxRaw: string | null,
): { min: string; max: string } {
  const min = parseAmountParam(minRaw);
  let max = parseAmountParam(maxRaw);
  if (min !== "" && max !== "" && Number(max) < Number(min)) max = "";
  return { min, max };
}

export function parseOrderingParam(
  value: string | null,
  allowed: string[],
  fallback: string,
): string {
  const trimmed = (value || "").trim();
  return allowed.includes(trimmed) ? trimmed : fallback;
}

/** 토글 플래그. 서버 판정(`1`·`true`)과 같은 기준이다. */
export function parseFlagParam(value: string | null): boolean {
  return ["1", "true"].includes((value || "").trim().toLowerCase());
}

export function parsePageParam(value: string | null): number {
  const page = Number((value || "").trim());
  return Number.isInteger(page) && page >= 1 ? page : 1;
}

export function readMarketParams(
  search: URLSearchParams,
  orderings: string[],
  orderingFallback: string,
  pplCodes: string[],
): MarketUrlState {
  const { min, max } = parseRangeParams(search.get("min"), search.get("max"));
  return {
    keyword: parseKeywordParam(search.get("q")),
    ppl: parsePplParams(search.getAll("ppl"), pplCodes),
    min,
    max,
    ordering: parseOrderingParam(search.get("sort"), orderings, orderingFallback),
    hideContacted: parseFlagParam(search.get("hide")),
    page: parsePageParam(search.get("page")),
  };
}

function setOrDelete(params: URLSearchParams, key: string, value: string) {
  if (value) params.set(key, value);
  else params.delete(key);
}

function composeParams(
  state: MarketUrlState,
  orderingFallback: string,
  keys: string[],
): URLSearchParams {
  const params = new URLSearchParams();
  if (keys.includes("q")) setOrDelete(params, "q", state.keyword);
  if (keys.includes("ppl")) for (const code of state.ppl) params.append("ppl", code);
  if (keys.includes("min")) setOrDelete(params, "min", state.min);
  if (keys.includes("max")) setOrDelete(params, "max", state.max);
  if (keys.includes("sort"))
    setOrDelete(params, "sort", state.ordering === orderingFallback ? "" : state.ordering);
  if (keys.includes("hide")) setOrDelete(params, "hide", state.hideContacted ? "1" : "");
  if (keys.includes("page")) setOrDelete(params, "page", state.page <= 1 ? "" : String(state.page));
  return params;
}

export function writeMarketParams(
  url: URL,
  state: MarketUrlState,
  orderingFallback: string,
  keys: string[] = MARKET_PARAM_KEYS,
): void {
  for (const key of keys) url.searchParams.delete(key);
  const composed = composeParams(state, orderingFallback, keys);
  composed.forEach((value, key) => url.searchParams.append(key, value));
}
