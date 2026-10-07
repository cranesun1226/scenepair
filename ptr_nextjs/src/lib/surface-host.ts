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

  // 메인과 인플루언서 주소가 같으면 인플루언서 서비스가 우선한다.
  return (
    (["influencer", "advertiser", "main"] as const).find((key) => {
      const value = urls[key];
      const surface = new URL(value);
      return (
        surface.port === request.port &&
        (surface.hostname.toLowerCase() === request.hostname.toLowerCase() ||
          (isLoopback(surface.hostname) && isLoopback(request.hostname)))
      );
    }) || "unknown"
  );
}

export function hostMatchesUrl(host: string | null, url: string): boolean {
  return surfaceForHost(host, { main: url, influencer: url, advertiser: url }) !== "unknown";
}

/** 이전 인플루언서 화면 링크를 새 홈으로 옮긴다. */
export function legacySurfaceRedirect(
  host: string | null,
  path: string,
  urls: Record<Surface, string>,
  legacyUrl: string,
): string | null {
  if (!hostMatchesUrl(new URL(urls.main).host, urls.influencer)) return null;
  if (hostMatchesUrl(host, urls.influencer) || !hostMatchesUrl(host, legacyUrl)) return null;
  const incoming = new URL(path, urls.influencer);
  const target = new URL(urls.influencer);
  target.pathname = incoming.pathname;
  target.search = incoming.search;
  // 인증 code·token을 새 callback으로 전달하지 않고 다시 로그인하도록 한다.
  if (/^\/(?:api|stamp)(?:\/|$)/.test(target.pathname))
    return new URL("/?notice=AUTH_RETRY", urls.influencer).toString();
  for (const key of ["code", "state", "token", "uid"]) target.searchParams.delete(key);
  return target.toString();
}
