import { parseFlagParam, parseKeywordParam, parsePageParam } from "./market-params.ts";
/** 기본은 최근 PPL 확인순. 근거가 없는 기업은 뒤로 간다. */
export type AdvertiserSort = "ppl" | "recent";
export type AdvertiserFilters = {
  keyword: string;
  hideContacted: boolean;
  page: number;
  sort: AdvertiserSort;
};
export const ADVERTISER_SORTS: { value: AdvertiserSort; label: string }[] = [
  { value: "ppl", label: "최근 PPL 확인순" },
  { value: "recent", label: "새로 공개된 순" },
];
export function readAdvertiserParams(params: URLSearchParams): AdvertiserFilters {
  return {
    keyword: parseKeywordParam(params.get("q")),
    hideContacted: parseFlagParam(params.get("hide")),
    page: parsePageParam(params.get("page")),
    sort: params.get("sort") === "recent" ? "recent" : "ppl",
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
  if (filters.sort === "recent") url.searchParams.set("sort", "recent");
}
