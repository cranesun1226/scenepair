import type { HomeCategory } from "./matching-api";

export type DiscoverySummary = {
  market: { videos: number; advertisers: number; channels: number };
  directory_advertisers: number;
  categories: HomeCategory[];
  category_version: number;
  computed_at: string;
};

export const SUMMARY_PATH = "matching/summary/";
export const SUMMARY_CACHE_AGE = 30_000;
export const SUMMARY_MAX_AGE = 300_000;

export function currentSummary(summary?: DiscoverySummary | null, now = Date.now()) {
  if (!summary) return;
  const age = now - Date.parse(summary.computed_at);
  return age >= 0 && age < SUMMARY_MAX_AGE ? summary : undefined;
}
