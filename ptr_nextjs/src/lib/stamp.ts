/** 메인 라우터의 역할 힌트 쿠키. 콘솔 로그인·로그아웃 시 경유 찍고·지운다. */

export const STAMP_COOKIE = "porturun_roles";
/** 세션 유지기간과 동일하게 2주. 만료된 힌트는 자동 이동하지 않는다. */
export const STAMP_MAX_AGE = 60 * 60 * 24 * 14;

export type StampRole = "creator" | "business";

export function parseStampRoles(value: string | undefined | null): StampRole[] {
  if (!value) return [];
  const roles = value
    .split("+")
    .filter((role): role is StampRole => role === "creator" || role === "business");
  return [...new Set(roles)];
}

/** 스탬프 요청을 쿠키 값에 반영한다. 잘못된 요청이면 null. */
export function applyStampAction(
  current: string | undefined | null,
  role: string,
  action: string,
): StampRole[] | null {
  if (role !== "creator" && role !== "business") return null;
  if (action !== "set" && action !== "remove") return null;
  const roles = parseStampRoles(current);
  if (action === "set" && !roles.includes(role)) roles.push(role);
  return action === "remove" ? roles.filter((entry) => entry !== role) : roles;
}

/** 스탬프 복귀 주소가 두 콘솔 중 하나인지 확인한다. */
export function isStampTarget(
  next: string | null,
  urls: { influencer: string; advertiser: string },
): boolean {
  if (!next) return false;
  try {
    const target = new URL(next);
    return [urls.influencer, urls.advertiser].some((origin) => {
      try {
        return target.origin === new URL(origin).origin;
      } catch {
        return false;
      }
    });
  } catch {
    return false;
  }
}
