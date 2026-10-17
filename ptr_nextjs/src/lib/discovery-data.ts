import { peekApi } from "./api-read";
import { matchingApi } from "./matching-api";
import { readAdvertiserParams } from "./advertiser-params";
import { createDiscoveryPrefetcher } from "./discovery-prefetch";
import { SUMMARY_PATH } from "./discovery-summary";
import {
  hasHomeVideoFilters,
  readHomeVideoFilters,
  type HomeVideoFilters,
} from "./home-video-params";

const speculative = createDiscoveryPrefetcher();

export const DISCOVERY_CACHE_AGE = 60_000;
export const INSIGHTS_CACHE_AGE = 300_000;
export const HOME_FEED_PATH = "matching/home/?section=feed";
export const HOME_INSIGHTS_PATH = "matching/home/?section=analysis";
export const HOME_TOPICS_PATH = "matching/home/topics/";

export function peekDiscovery<T>(path: string, scope: string, maxAge = DISCOVERY_CACHE_AGE) {
  return peekApi<T>(`/api/${path}`, { scope, maxAge });
}

export function readDiscovery<T>(
  path: string,
  scope: string,
  signal?: AbortSignal,
  maxAge = DISCOVERY_CACHE_AGE,
  force = false,
) {
  // A selected video page takes priority. Background summaries must not cancel
  // speculation and reopen its slot while the user moves across topic buttons.
  if (path.startsWith("matching/videos/")) speculative.cancelExcept(JSON.stringify([scope, path]));
  return matchingApi<T>(path, undefined, undefined, signal, {
    scope,
    maxAge,
    force,
    priority: path === SUMMARY_PATH || path.includes("counts_only=1") ? "high" : "auto",
  });
}

export function prefetchDiscovery(path: string, scope: string, maxAge = DISCOVERY_CACHE_AGE) {
  if (!scope || !path || peekDiscovery(path, scope, maxAge)) return;
  speculative.start(JSON.stringify([scope, path]), (signal) =>
    matchingApi(path, undefined, undefined, signal, { scope, maxAge }),
  );
}

export function homeVideosPath(
  q = "",
  topic = "",
  offset = 0,
  filters?: Pick<HomeVideoFilters, "ordering" | "days">,
) {
  const params = new URLSearchParams({ q, topic, limit: "12", offset: String(offset) });
  if (filters?.ordering && filters.ordering !== "latest") params.set("ordering", filters.ordering);
  if (filters?.days && filters.days !== "all") params.set("days", filters.days);
  return `matching/videos/?${params}`;
}

export function discoveryTabPath(tab: string, search: string, channelId = "") {
  const params = new URLSearchParams(search);
  if (tab === "home") {
    const filters = readHomeVideoFilters(params);
    return hasHomeVideoFilters(filters)
      ? homeVideosPath(filters.q, filters.topic, 0, filters)
      : HOME_FEED_PATH;
  }
  if (tab !== "market") return "";
  const filters = readAdvertiserParams(params);
  const query = new URLSearchParams({
    keyword: filters.keyword,
    ordering: filters.sort,
    limit: String(filters.pageSize || 12),
    offset: String((filters.page - 1) * (filters.pageSize || 12)),
  });
  if (channelId) query.set("channel_id", channelId);
  return `matching/advertisers/?${query}`;
}
