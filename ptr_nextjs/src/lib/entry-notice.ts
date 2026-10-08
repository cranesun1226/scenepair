const messages: Record<string, string> = {
  AUTH_RETRY: "로그인 요청이 만료되었거나 확인되지 않았어요. 처음부터 다시 시작해 주세요.",
  KAKAO_CANCELLED: "카카오 로그인을 취소했어요. 원할 때 다시 시작할 수 있어요.",
  KAKAO_UNAVAILABLE: "카카오 인증에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
  KAKAO_TERMS_REQUIRED:
    "카카오 가입에 필요한 약관을 확인하지 못했어요. 카카오로 다시 시작해 주세요.",
  KAKAO_SIGNUP_NOT_CONFIGURED: "카카오 회원가입을 준비 중이에요. 기존 회원은 로그인할 수 있어요.",
  INVALID_KAKAO_IDENTITY: "카카오 계정을 확인하지 못했어요. 다시 로그인해 주세요.",
  INVALID_OAUTH_RESPONSE: "카카오 인증 응답을 확인하지 못했어요. 처음부터 다시 시작해 주세요.",
  ACCOUNT_UNAVAILABLE: "이 계정으로 로그인할 수 없어요. 고객지원에 계정 이용을 문의해 주세요.",
};
export function entryNotice(code?: string, role?: "creator" | "business") {
  if (!code) return "";
  if (code === "ENTRY_ROLE_MISMATCH")
    return role === "business"
      ? "이 계정은 인플루언서 서비스에서 카카오로 로그인해 주세요."
      : "이 계정은 광고주 서비스에서 이메일로 로그인해 주세요.";
  const text = messages[code];
  return (
    (typeof text === "string" ? text : "") ||
    "로그인을 완료하지 못했어요. 다시 시도하고, 문제가 계속되면 고객지원에 문의해 주세요."
  );
}
