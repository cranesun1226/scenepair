/** 읽은 notice를 주소에서 지운다. 바뀐 경우 true. */
export function consumeNoticeParam(url: URL): boolean {
  if (!url.searchParams.has("notice")) return false;
  url.searchParams.delete("notice");
  return true;
}

/** 상세 URL 반영 방식. 목록→상세 진입만 push하고 나머지는 replace다. */
export function detailHistoryAction(current: string | null, next: string | null, wasOpen: boolean | null): "push" | "replace" | "none" {
  if (current === next) return "none";
  if (next && wasOpen === false) return "push";
  return "replace";
}
