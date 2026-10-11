export function consumeNoticeParam(url: URL): boolean {
  if (!url.searchParams.has("notice")) return false;
  url.searchParams.delete("notice");
  return true;
}
