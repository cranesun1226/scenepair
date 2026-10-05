import type { AdvertisingEvidence } from "./matching-api";

/** 등록된 외부 주소를 안전한 HTTP(S) 링크로만 렌더링한다. */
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

/** 게시일을 우선하고, 게시일이 없거나 같으면 광고 이력 확인일로 비교한다. */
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
