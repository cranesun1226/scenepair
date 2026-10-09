import type { LegalState } from "./legal";

export const SIGNUP_COMPLETION_PATH = "/signup/complete";
export function needsSignupCompletion(
  session: { user: unknown; legal_state?: LegalState | null } | null | undefined,
) {
  return Boolean(
    session?.user &&
    (!session.legal_state ||
      !Array.isArray(session.legal_state.required) ||
      session.legal_state.required.length),
  );
}

/** 복귀는 알려진 같은 역할 화면으로 제한한다. 인증/완료 경로로 되돌아가지 않는다. */
export function signupReturnTarget(value: string | null | undefined): string {
  if (
    typeof value !== "string" ||
    !value ||
    value.length > 500 ||
    /[\\\r\n]/.test(value) ||
    /%(?:5c|0a|0d)/i.test(value) ||
    !value.startsWith("/") ||
    value.startsWith("//")
  )
    return "/";
  let url: URL;
  try {
    url = new URL(value, "https://porturun.invalid");
  } catch {
    return "/";
  }
  if (
    url.origin !== "https://porturun.invalid" ||
    ![
      "/",
      "/connect",
      "/payments/return",
      "/console",
      "/console/chat",
      "/console/discover",
      "/console/channels",
      "/console/company",
      "/console/credits",
      "/settings",
      "/onboarding",
      "/onboarding/channel",
    ].includes(url.pathname)
  )
    return "/";
  url.searchParams.delete("notice");
  return url.pathname + url.search;
}
export function signupCompletionUrl(target = "/") {
  return (
    SIGNUP_COMPLETION_PATH +
    "?" +
    new URLSearchParams({ next: signupReturnTarget(target) }).toString()
  );
}
