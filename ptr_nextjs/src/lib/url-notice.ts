/** 읽은 notice를 주소에서 지운다. 바뀐 경우 true. */
export function consumeNoticeParam(url: URL): boolean {
  if (!url.searchParams.has("notice")) return false;
  url.searchParams.delete("notice");
  return true;
}
