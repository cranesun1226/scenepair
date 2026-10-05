import { parseFlagParam, parseKeywordParam, parsePageParam } from "./market-params";
export type AdvertiserFilters = { keyword: string; hideContacted: boolean; page: number };
export function readAdvertiserParams(params: URLSearchParams): AdvertiserFilters {
  return {
    keyword: parseKeywordParam(params.get("q")),
    hideContacted: parseFlagParam(params.get("hide")),
    page: parsePageParam(params.get("page")),
  };
}
export function writeAdvertiserParams(url: URL, filters: AdvertiserFilters) {
  for (const key of [
    "q",
    "hide",
    "page",
    "ppl",
    "min",
    "max",
    "budget_min",
    "budget_max",
    "budget",
    "sort",
    "campaign",
    "registration",
    "view",
    "company",
    "opportunity",
  ])
    url.searchParams.delete(key);
  if (filters.keyword) url.searchParams.set("q", filters.keyword);
  if (filters.hideContacted) url.searchParams.set("hide", "1");
  if (filters.page > 1) url.searchParams.set("page", String(filters.page));
}
