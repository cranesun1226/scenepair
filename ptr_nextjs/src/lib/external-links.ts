import type { AdvertisingEvidence } from "./matching-api";

export function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") &&
      url.hostname &&
      !url.username &&
      !url.password
      ? url.href
      : null;
  } catch {
    return null;
  }
}

export function youtubeChannelUrl(id: string | null | undefined): string | null {
  return id ? `https://www.youtube.com/channel/${encodeURIComponent(id)}` : null;
}

export function youtubeVideoId(value: string | null | undefined): string | null {
  const href = safeExternalUrl(value);
  if (!href) return null;
  const url = new URL(href);
  const host = url.hostname.replace(/^(www|m|music)\./, "");
  const id =
    host === "youtu.be"
      ? url.pathname.split("/")[1]
      : host === "youtube.com"
        ? url.pathname === "/watch"
          ? url.searchParams.get("v")
          : url.pathname.match(/^\/(?:shorts|embed|live|v)\/([^/]+)\/?$/)?.[1]
        : null;
  return id && /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
}

/** YouTube가 공개 제공하는 영상 썸네일. 영상 링크와 함께만 표시한다. */
export function youtubeThumbnail(
  value: string | null | undefined,
  size: "mq" | "hq" = "mq",
): string | null {
  const id = youtubeVideoId(value);
  return id ? `https://i.ytimg.com/vi/${id}/${size}default.jpg` : null;
}

export function latestPplVideo(
  evidence: readonly AdvertisingEvidence[],
): AdvertisingEvidence | null {
  return (
    evidence
      .filter((item) => item.source === "YOUTUBE" && safeExternalUrl(item.url))
      .sort(
        (a, b) =>
          (b.published_on || "").localeCompare(a.published_on || "") ||
          b.checked_on.localeCompare(a.checked_on),
      )[0] || null
  );
}
