import { parseKeywordParam, parsePageParam } from "./market-params.ts";
export type AdvertiserSort = "ppl" | "recent" | "videos";
export type AdvertiserFilters = {
  keyword: string;
  page: number;
  sort: AdvertiserSort;
  pageSize?: number;
};
export const ADVERTISER_SORTS: { value: AdvertiserSort; label: string }[] = [
  { value: "ppl", label: "최근 PPL 확인순" },
  { value: "videos", label: "PPL 영상 많은 순" },
  { value: "recent", label: "새로 발견한 광고주순" },
];
export function advertiserPageSize() {
  return typeof window !== "undefined" && window.matchMedia("(max-width: 600px)").matches ? 6 : 12;
}
export function readAdvertiserParams(params: URLSearchParams): AdvertiserFilters {
  return {
    pageSize: [6, 12].includes(Number(params.get("page_size")))
      ? Number(params.get("page_size"))
      : advertiserPageSize(),
    keyword: parseKeywordParam(params.get("q")),
    page: parsePageParam(params.get("page")),
    sort:
      params.get("sort") === "recent"
        ? "recent"
        : params.get("sort") === "videos"
          ? "videos"
          : "ppl",
  };
}
export function writeAdvertiserParams(url: URL, filters: AdvertiserFilters) {
  for (const key of [
    "q",
    "hide",
    "page",
    "page_size",
    "ppl",
    "min",
    "max",
    "budget_min",
    "budget_max",
    "budget",
    "sort",
    "show",
    "campaign",
    "registration",
    "view",
    "company",
    "opportunity",
  ])
    url.searchParams.delete(key);
  if (filters.pageSize) url.searchParams.set("page_size", String(filters.pageSize));
  if (filters.keyword) url.searchParams.set("q", filters.keyword);
  if (filters.page > 1) url.searchParams.set("page", String(filters.page));
  if (filters.sort !== "ppl") url.searchParams.set("sort", filters.sort);
}
