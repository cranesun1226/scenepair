export type Surface = "main" | "influencer" | "advertiser";

function isLoopback(hostname: string) {
  return ["localhost", "127.0.0.1", "[::1]", "::1"].includes(hostname.toLowerCase());
}

/** 요청 Host가 역할별 서비스 주소에 해당하는지 판별한다. */
export function surfaceForHost(
  host: string | null,
  urls: Record<Surface, string>,
): Surface | "unknown" {
  if (!host) return "unknown";

  let request: URL;
  try {
    request = new URL(`http://${host}`);
  } catch {
    return "unknown";
  }

  return (Object.entries(urls).find(([, value]) => {
    const surface = new URL(value);
    return (
      surface.port === request.port &&
      (surface.hostname.toLowerCase() === request.hostname.toLowerCase() ||
        (isLoopback(surface.hostname) && isLoopback(request.hostname)))
    );
  })?.[0] || "unknown") as Surface | "unknown";
}
