import { clearApiReads, readApi, retryAfter } from "./api-read.ts";

export type Row = Record<string, string | number | null>;
export type Report = {
  status: string;
  error_code?: string;
  rows: Row[];
  source: string;
  scope: string;
  requested_start: string;
  requested_end: string;
  query_end: string;
  actual_start: string | null;
  actual_end: string | null;
  collected_at: string;
  last_attempt_at?: string;
  comparison?: { start: string; end: string; row: Row };
};
export type Channel = {
  eligible_for_pitch?: boolean;
  id: string;
  youtube_id: string | null;
  status: string;
  metadata_at: string | null;
  last_synced_at: string | null;
  has_offers: boolean;
  metadata: {
    title?: string;
    description?: string;
    thumbnail?: string;
    country?: string;
    subscriber_count?: string | null;
    video_count?: string | null;
    view_count?: string | null;
  };
};
export type Video = {
  thumbnail?: string;
  youtube_id: string;
  title: string;
  published_at: string;
  duration: string;
  view_count: string | null;
  like_count: string | null;
  comment_count: string | null;
  collected_at: string;
};
export type Dashboard = {
  channel: Channel;
  period: number;
  reports: Record<string, Report>;
  section?: string;
  top_videos?: Video[];
};
export type CreatorContact = {
  email: string;
  email_enabled: boolean;
  email_verified: boolean;
  email_available: boolean;
};
export type CreatorSession = {
  unified_auth?: boolean;
  legal_state?: import("./legal").LegalState;
  user: { name: string } | null;
  analytics_id?: string | null;
  verified: boolean;
  verified_channel_count: number;
  matching_onboarded: boolean;
  matching_setup: boolean;
  contact: CreatorContact;
  csrf_token: string;
  oauth_configured: boolean;
  kakao_configured: boolean;
};

/** 로그인했지만 연결된 채널이 없어 인증 퍼널을 보여야 하는 세션인지 확인한다. */
export function needsCreatorVerification(session: CreatorSession) {
  return session.user !== null && !session.verified;
}

export function channelTitle(channel: Channel) {
  return (
    channel.metadata.title ||
    (channel.status === "PAUSED"
      ? "재연결이 필요한 채널"
      : channel.status === "REAUTH_REQUIRED"
        ? "재연결이 필요한 채널"
        : "채널 정보 수집 대기")
  );
}

/** 사이드바 정체성에 쓰는 대표 채널: 연결된 채널 우선, 없으면 첫 채널. */
export function identityChannel(channels: Channel[]): Channel | undefined {
  return channels.find((channel) => channel.status === "CONNECTED") ?? channels[0];
}

export const MESSAGES: Record<string, string> = {
  LEGAL_REQUIRED: "가입 전 이용약관과 만 14세 이상 확인을 완료해 주세요.",
  BUSINESS_NOT_READY: "사업자·상품 승인 확인을 진행 중입니다.",
  KAKAO_NOT_CONFIGURED: "카카오 로그인 설정을 준비하고 있습니다.",
  KAKAO_SIGNUP_NOT_CONFIGURED: "카카오 회원가입을 준비 중입니다. 기존 회원은 로그인할 수 있습니다.",
  KAKAO_TERMS_REQUIRED:
    "회원가입에 필요한 약관 동의를 확인하지 못했습니다. 카카오로 다시 시작해 주세요.",
  KAKAO_CANCELLED: "카카오 로그인을 취소했습니다. 원할 때 다시 시작할 수 있습니다.",
  KAKAO_UNAVAILABLE: "카카오 인증에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.",
  INVALID_KAKAO_IDENTITY: "카카오 계정을 확인하지 못했습니다. 다시 로그인해 주세요.",
  INVALID_OAUTH_RESPONSE: "카카오 인증 응답을 확인하지 못했습니다. 카카오로 다시 시작해 주세요.",
  KAKAO_ACCOUNT_MISMATCH: "현재 계정과 다른 카카오 계정입니다. 로그아웃한 뒤 다시 시작해 주세요.",
  CONSENT_REQUIRED: "이용 안내와 개인정보 처리 안내를 확인하고 동의해 주세요.",
  OAUTH_NOT_CONFIGURED:
    "YouTube 연결을 준비하고 있습니다. 설정이 완료되면 채널을 연결할 수 있습니다.",
  INVALID_OAUTH_STATE: "인증 시간이 지났거나 이미 사용된 요청입니다. 다시 시작해 주세요.",
  CONSENT_CANCELLED: "YouTube 연결을 취소했습니다. 원할 때 다시 시작할 수 있습니다.",
  PARTIAL_PERMISSION: "채널 분석을 위해 YouTube와 시청 통계의 읽기 권한을 허용해 주세요.",
  NO_CHANNEL: "선택한 YouTube 계정에서 연결 가능한 YouTube 채널을 찾지 못했습니다.",
  REAUTH_REQUIRED: "YouTube 접근 권한이 만료되었습니다. 채널을 다시 연결해 주세요.",
  CHANNEL_CONFLICT:
    "이 채널은 다른 Porturun 계정에 연결되어 있습니다. 기존 계정으로 로그인해 주세요.",
  CONNECTION_CONFLICT: "연결 요청이 겹쳤습니다. 다시 로그인해 주세요.",
  WRONG_CHANNEL: "선택한 채널과 다른 채널입니다. 원래 채널을 선택해 다시 연결해 주세요.",
  CONNECTION_EXPIRED: "채널 확인 시간이 지났습니다. YouTube 연결을 다시 시작해 주세요.",
  LOGIN_REQUIRED: "로그인이 필요합니다. 카카오 계정으로 다시 시작해 주세요.",
  CSRF_EXPIRED: "요청이 만료되었습니다. 다시 시도해 주세요.",
  VERIFICATION_REQUIRED:
    "콘솔을 이용하려면 인증이 필요합니다. 인증을 완료한 뒤 다시 시도해 주세요.",
  QUOTA_EXCEEDED: "YouTube 수집 한도에 도달했습니다. 다음 자동 갱신에서 다시 시도합니다.",
  ACCESS_DENIED:
    "이 보고서에 대한 접근 권한을 확인하지 못했습니다. 채널 소유 권한을 확인해 주세요.",
  TRANSIENT_ERROR: "YouTube 연결이 잠시 원활하지 않습니다. 잠시 후 다시 시도해 주세요.",
  TOKEN_UNAVAILABLE: "저장된 연결 정보를 사용할 수 없습니다. 채널을 다시 연결해 주세요.",
  INVALID_IDENTITY: "YouTube 연결 권한을 확인하지 못했습니다. 다시 시작해 주세요.",
  CHANNEL_UNAVAILABLE:
    "YouTube 채널을 확인할 수 없습니다. 채널 상태를 확인하고 다시 연결해 주세요.",
  UNSUPPORTED_REPORT: "YouTube에서 이 분석 항목을 제공하지 않습니다. 다른 보고서를 확인해 주세요.",
  PARTIAL_DATA:
    "일부 보고서를 수집하지 못했습니다. 수집된 데이터와 각 보고서의 상태를 확인해 주세요.",
  LOGIN_DISABLED: "사용할 수 없는 계정입니다.",
  ACCOUNT_SEPARATED:
    "인플루언서와 광고주 계정이 분리됐습니다. 각 콘솔에서 해당 계정으로 로그인해 주세요.",
  EMAIL_LOGIN_REQUIRED: "광고주는 이메일로 로그인합니다. 아래에서 로그인하거나 가입해 주세요.",
  EMAIL_VERIFIED: "이메일 인증이 완료됐습니다. 로그인해 주세요.",
  INVALID_VERIFY_LINK: "인증 링크가 만료됐거나 올바르지 않습니다. 인증 메일을 다시 발송해 주세요.",
  EMAIL_TAKEN: "이미 가입된 이메일입니다. 로그인하거나 비밀번호를 재설정해 주세요.",
  EMAIL_NOT_FOUND: "가입되지 않은 이메일입니다.",
  EMAIL_NOT_VERIFIED: "이메일 인증을 먼저 완료해 주세요.",
  ENROLLMENT_EXPIRED:
    "가입 확인 시간이 지났습니다. 가입한 이메일과 비밀번호로 로그인해 이어서 진행해 주세요.",
  EMAIL_UNAVAILABLE: "이메일 발송을 준비 중입니다. 잠시 후 다시 시도해 주세요.",
  INVALID_CREDENTIALS: "이메일 또는 비밀번호를 확인해 주세요.",
  PASSWORD_SETUP_REQUIRED:
    "비밀번호 설정 메일을 보냈습니다. 메일의 링크로 비밀번호를 설정해 주세요.",
  PASSWORD_SETUP_UNAVAILABLE: "비밀번호 설정 메일을 보내지 못했습니다. 운영진에게 문의해 주세요.",
  INVALID_RESET_LINK: "재설정 링크가 만료됐거나 올바르지 않습니다. 다시 요청해 주세요.",
  FEATURE_REMOVED: "서비스 구조가 변경되었습니다. 화면을 새로고침해 광고주 탐색을 이용해 주세요.",
  RATE_LIMITED: "요청이 많습니다. 잠시 후 다시 시도해 주세요.",
};
export function message(code: string) {
  return MESSAGES[code] || "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.";
}

/** 서버 에러 코드를 보존하는 API 에러. 화면 문구는 message(code)로 변환한다. */
export class ApiError extends Error {
  code: string;
  fieldErrors: Record<string, string[]>;
  retryAfterMs?: number;
  status?: number;
  constructor(code: string, message?: string, fields?: unknown, response?: Response) {
    super(message ?? code);
    this.name = "ApiError";
    this.code = code;
    this.retryAfterMs = response ? retryAfter(response) : undefined;
    this.status = response?.status;
    this.fieldErrors =
      fields && typeof fields === "object"
        ? Object.fromEntries(
            Object.entries(fields).filter(
              (entry): entry is [string, string[]] =>
                Array.isArray(entry[1]) && entry[1].every((value) => typeof value === "string"),
            ),
          )
        : {};
  }
}
export function isLoginRequired(error: unknown): boolean {
  return error instanceof ApiError && error.code === "LOGIN_REQUIRED";
}
export function resetProtectedState(reason = "SESSION_CHANGED") {
  clearApiReads();
  if (typeof window !== "undefined" && window.dispatchEvent)
    window.dispatchEvent(new CustomEvent("porturun:access-reset", { detail: reason }));
}
/** 손상된 응답 본문에서도 안전하게 서버 에러 코드를 읽는다. */
export function responseErrorCode(payload: unknown): string {
  if (
    payload &&
    typeof payload === "object" &&
    typeof (payload as { error?: unknown }).error === "string" &&
    (payload as { error: string }).error
  ) {
    return (payload as { error: string }).error;
  }
  return "REQUEST_FAILED";
}
/** 무효 세션의 401은 어느 화면에서든 로그인 화면으로 돌려보낸다. */
export function redirectHomeIfLoginRequired(code: string): void {
  if (
    ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED", "SIGNUP_REQUIRED"].includes(code)
  )
    resetProtectedState(code);
  if (code === "LOGIN_REQUIRED" && typeof window !== "undefined") {
    const path = window.location.pathname || "/";
    const productPage =
      path.startsWith("/console") || path === "/settings" || path.startsWith("/onboarding");
    window.location.assign(
      productPage ? `/login?${new URLSearchParams({ next: path + window.location.search })}` : "/",
    );
  }
  // 열린 콘솔은 세션을 다시 확인해 같은 문서에서 동의 폼을 표시한다.
  // 이전 요청의 늦은 거절이 이미 시작한 새 문서 탐색을 취소하지 않는다.
}
export async function api<T>(
  path: string,
  csrf?: string,
  data?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = csrf
    ? await fetch(`/api/${path}`, {
        method: csrf ? "POST" : "GET",
        credentials: "same-origin",
        cache: "no-store",
        signal,
        headers: csrf ? { "Content-Type": "application/json", "X-CSRFToken": csrf } : undefined,
        body: csrf ? JSON.stringify(data || {}) : undefined,
      })
    : undefined;
  const result = response
    ? { response, payload: await response.json().catch(() => null) }
    : await readApi(`/api/${path}`, signal);
  const payload: unknown = result.payload;
  if (!result.response.ok || !payload || typeof payload !== "object") {
    const code = responseErrorCode(payload);
    redirectHomeIfLoginRequired(code);
    throw new ApiError(code, undefined, undefined, result.response);
  }
  if (csrf && ["auth/logout/", "account/withdraw/"].includes(path)) resetProtectedState();
  return payload as T;
}
export function number(value: string | number | null | undefined, digits = 0) {
  return value === undefined || value === null || value === ""
    ? "—"
    : Number(value).toLocaleString("ko-KR", { maximumFractionDigits: digits });
}
type MetricValue = string | number | null | undefined;

export function formatWatchMinutes(value: MetricValue) {
  if (value == null) return "—";
  const minutes = Number(value);
  if (!Number.isFinite(minutes)) return "—";
  if (minutes === 0) return "0분";
  if (minutes > 0 && minutes < 1) return "1분 미만";
  if (minutes < 60) return `${number(minutes, 1)}분`;
  const hours = Math.floor(minutes / 60);
  const rest = Math.floor(minutes % 60);
  return rest ? `${number(hours)}시간 ${rest}분` : `${number(hours)}시간`;
}

export function formatTotalWatchMinutes(
  minutes: MetricValue,
  views: MetricValue,
  averageSeconds: MetricValue,
) {
  // 제공자가 분 단위 총계를 0으로 반올림했더라도 실제 시청이 있었다면 0분으로 단정하지 않는다.
  if (minutes != null && Number(minutes) === 0 && Number(views) > 0 && Number(averageSeconds) > 0)
    return "1분 미만";
  return formatWatchMinutes(minutes);
}
export function timestamp(value?: string | null) {
  return value
    ? new Date(value).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })
    : "아직 수집되지 않음";
}
export function dateLabel(value?: string | null) {
  if (!value) return "아직 수집되지 않음";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "아직 수집되지 않음";
  const year = Number(
    new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", year: "numeric" })
      .format(date)
      .replace(/\D/g, ""),
  );
  const currentYear = Number(
    new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", year: "numeric" })
      .format(new Date())
      .replace(/\D/g, ""),
  );
  return date.toLocaleDateString("ko-KR", {
    timeZone: "Asia/Seoul",
    ...(year === currentYear ? {} : { year: "numeric" }),
    month: "long",
    day: "numeric",
  });
}
