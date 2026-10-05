import type { CreatorSession } from "./creator-api";
import type { BusinessSession } from "./matching-api";

/** 미들웨어가 SSR에 초기 세션을 전달할 때 쓰는 내부 요청 헤더. */
export const SESSION_HEADER = "x-porturun-session";

/** 클라이언트가 보낸 내부 세션 헤더를 제거한 뒤 프록시가 조회한 값만 전달한다. */
export function requestHeadersWithoutSession(headers: Headers): Headers {
  const forwarded = new Headers(headers);
  forwarded.delete(SESSION_HEADER);
  return forwarded;
}

export function sessionEndpointForSurface(
  surface: string,
): "auth/me/" | "business/auth/me/" | null {
  if (surface === "influencer") return "auth/me/";
  if (surface === "advertiser") return "business/auth/me/";
  return null;
}

/** 로그인했지만 운영 승인이 없어 상담 대기 퍼널을 보여야 하는 광고주 세션인지 확인한다. */
export function needsBusinessVerification(session: BusinessSession) {
  return session.user !== null && session.business !== null && !session.business.verified;
}

export function encodeSessionHeader(value: unknown): string {
  return Buffer.from(JSON.stringify(value), "utf8").toString("base64url");
}

export function decodeSessionHeader(value: string | null): unknown {
  if (!value) return null;
  try {
    return JSON.parse(Buffer.from(value, "base64url").toString("utf8"));
  } catch {
    return null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isUser(value: unknown): boolean {
  return value === null || isRecord(value);
}

function isAnalyticsId(value: unknown): boolean {
  return value === undefined || value === null || typeof value === "string";
}

export function asCreatorSession(value: unknown): CreatorSession | null {
  if (!isRecord(value) || !isUser(value.user)) return null;
  if (typeof value.csrf_token !== "string" || !value.csrf_token) return null;
  if (!isRecord(value.contact)) return null;
  if (typeof value.oauth_configured !== "boolean" || typeof value.kakao_configured !== "boolean")
    return null;
  if (typeof value.matching_onboarded !== "boolean") return null;
  if (typeof value.matching_setup !== "boolean") return null;
  if (!isAnalyticsId(value.analytics_id)) return null;
  return value as unknown as CreatorSession;
}

export function asBusinessSession(value: unknown): BusinessSession | null {
  if (!isRecord(value) || !isUser(value.user)) return null;
  if (typeof value.csrf_token !== "string" || !value.csrf_token) return null;
  if (value.business !== null && !isRecord(value.business)) return null;
  if (typeof value.oauth_configured !== "boolean") return null;
  if (
    typeof value.password_auth !== "boolean" ||
    typeof value.email_verified !== "boolean" ||
    typeof value.needs_password_setup !== "boolean"
  )
    return null;
  if (!isRecord(value.contact)) return null;
  if (!isAnalyticsId(value.analytics_id)) return null;
  return value as unknown as BusinessSession;
}

export type ParsedSetCookie = {
  name: string;
  value: string;
  options: {
    path?: string;
    maxAge?: number;
    expires?: Date;
    httpOnly?: boolean;
    secure?: boolean;
    sameSite?: "lax" | "strict" | "none";
  };
};

/** Django가 내려준 Set-Cookie 한 줄을 Next 응답 쿠키로 옮기기 위해 파싱한다. */
export function parseSetCookie(header: string): ParsedSetCookie | null {
  const parts = header
    .split(";")
    .map((part) => part.trim())
    .filter(Boolean);
  const first = parts.shift();
  if (!first) return null;
  const separator = first.indexOf("=");
  if (separator <= 0) return null;
  const name = first.slice(0, separator).trim();
  const value = first.slice(separator + 1).trim();
  if (!name) return null;
  const options: ParsedSetCookie["options"] = {};
  for (const part of parts) {
    const [rawKey, ...rest] = part.split("=");
    const key = rawKey.trim().toLowerCase();
    const option = rest.join("=").trim();
    if (key === "path" && option) options.path = option;
    else if (key === "max-age" && option && Number.isFinite(Number(option)))
      options.maxAge = Number(option);
    else if (key === "expires" && option) {
      const expires = new Date(option);
      if (!Number.isNaN(expires.getTime())) options.expires = expires;
    } else if (key === "httponly") options.httpOnly = true;
    else if (key === "secure") options.secure = true;
    else if (key === "samesite" && ["lax", "strict", "none"].includes(option.toLowerCase())) {
      options.sameSite = option.toLowerCase() as "lax" | "strict" | "none";
    }
  }
  return { name, value, options };
}
