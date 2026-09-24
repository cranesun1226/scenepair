/** 등록된 외부 주소를 안전한 HTTP(S) 링크로만 렌더링한다. */
export function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && url.hostname && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

export function youtubeChannelUrl(id: string | null | undefined): string | null {
  return id ? `https://www.youtube.com/channel/${encodeURIComponent(id)}` : null;
}
