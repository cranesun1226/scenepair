import { peekApi } from "./api-read";
import { matchingApi } from "./matching-api";
import { readAdvertiserParams } from "./advertiser-params";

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
  return matchingApi<T>(path, undefined, undefined, signal, { scope, maxAge, force });
}

export function prefetchDiscovery(path: string, scope: string, maxAge = DISCOVERY_CACHE_AGE) {
  if (!scope || !path) return;
  void readDiscovery(path, scope, undefined, maxAge).catch(() => {});
}

export function homeVideosPath(q = "", topic = "", offset = 0) {
  return `matching/videos/?${new URLSearchParams({ q, topic, limit: "9", offset: String(offset) })}`;
}

export function discoveryTabPath(tab: string, search: string, channelId = "") {
  const params = new URLSearchParams(search);
  if (tab === "home") return HOME_FEED_PATH;
  if (tab !== "market") return "";
  const filters = readAdvertiserParams(params);
  if (filters.videos)
    return `matching/videos/?${new URLSearchParams({ q: filters.keyword, limit: "20", offset: String((filters.page - 1) * 20) })}`;
  const query = new URLSearchParams({
    keyword: filters.keyword,
    ordering: filters.sort,
    limit: "20",
    offset: String((filters.page - 1) * 20),
  });
  if (filters.hideContacted) query.set("hide_contacted", "1");
  if (channelId) query.set("channel_id", channelId);
  return `matching/advertisers/?${query}`;
}
