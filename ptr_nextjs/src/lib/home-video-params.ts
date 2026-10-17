export type VideoOrdering = "latest" | "views";
export type VideoDays = "all" | "7" | "30";
export type HomeVideoFilters = {
  q: string;
  topic: string;
  ordering: VideoOrdering;
  days: VideoDays;
};

export function readHomeVideoFilters(params: URLSearchParams): HomeVideoFilters {
  return {
    q: params.get("home_q") || "",
    topic: params.get("home_topic") || "",
    ordering: params.get("home_ordering") === "views" ? "views" : "latest",
    days: params.get("home_days") === "7" ? "7" : params.get("home_days") === "30" ? "30" : "all",
  };
}

export function hasHomeVideoFilters(filters: HomeVideoFilters) {
  return !!filters.q || !!filters.topic || filters.ordering !== "latest" || filters.days !== "all";
}
