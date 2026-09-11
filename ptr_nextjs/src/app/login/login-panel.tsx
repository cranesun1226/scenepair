"use client";

import Link from "next/link";
import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { KakaoLoginButton } from "@/components/kakao-login-button";
import { allowedNextPath, getMe } from "@/lib/auth";

const reasons: Record<string, string> = {
  cancelled: "카카오 로그인이 취소됐어요. 원할 때 다시 시작할 수 있어요.",
  oauth_expired: "로그인 정보를 확인할 수 없어요. 쿠키를 허용하고 같은 브라우저에서 다시 시도해주세요.",
  provider_error: "카카오 연결이 원활하지 않아요. 잠시 후 다시 시도해주세요.",
  account_switch_required: "다른 카카오 계정으로 계속하려면 먼저 로그아웃해주세요.",
};

export function LoginPanel() {
  const router = useRouter();
  const search = useSearchParams();
  const returnTo = allowedNextPath(search.get("return_to") ?? undefined);
  const reason = search.get("reason") ?? "";

  useEffect(() => {
    void getMe().then(me => {
      if (!me.authenticated) return;
      if (me.status === "PENDING_SIGNUP") return router.replace("/signup");
      if (me.status === "REAUTH_REQUIRED") return router.replace("/account/reconnect");
      if (me.status === "SUSPENDED" || me.status === "WITHDRAWAL_PENDING") {
        return router.replace("/account/restricted");
      }
      if (me.status === "ACTIVE" && me.required_consents_current === false) return router.replace("/consents");
      router.replace(allowedNextPath(me.next_path));
    }).catch(() => undefined);
  }, [router]);

  return <section className="auth-panel" aria-labelledby="login-title">
    <h1 id="login-title">카카오로 간편하게<br /><span className="highlight">시작하세요.</span></h1>
    <p>가입과 로그인 모두 카카오 계정 하나로.<br />처음이라면 인증 후 가입 정보를 확인해요.</p>
    {reasons[reason] && <div className="notice auth-notice" role="alert">{reasons[reason]}</div>}
    <KakaoLoginButton returnTo={returnTo} />
    <div className="auth-links"><Link href="/terms">이용약관</Link><span aria-hidden="true" /><Link href="/privacy">개인정보 처리방침</Link></div>
  </section>;
}
