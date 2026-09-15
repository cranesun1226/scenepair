"use client";

import { useEffect } from "react";

export function KakaoLogin({ csrf, configured, business = false }: { csrf: string; configured: boolean; business?: boolean }) {
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.has("verify_contact") && window.location.hash) {
      sessionStorage.setItem("porturun_contact_proof", window.location.hash.slice(1));
      window.history.replaceState(null, "", "/?verify_contact=1");
    }
  }, []);
  return <form method="post" action={`${business ? "/api/business" : "/api"}/auth/kakao/start/`} className="oauth-form">
    <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
    <label className="consent"><input type="checkbox" name="consent" value="yes" required disabled={!configured} /><span><a href="/terms" target="_blank" rel="noreferrer">이용 안내</a>와 <a href="/privacy" target="_blank" rel="noreferrer">개인정보 처리 안내</a>를 확인하고 포투런 서비스 이용에 동의합니다.</span></label>
    <button className="button kakao-button" disabled={!configured || !csrf} type="submit"><svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 3C6.5 3 2 6.5 2 10.8c0 2.8 1.9 5.2 4.7 6.6l-1 3.7c-.1.3.2.5.5.3l4.3-2.9h1.5c5.5 0 10-3.5 10-7.7S17.5 3 12 3Z" /></svg>카카오로 시작하기</button>
    <p className="small-muted">카카오 계정 하나로 가입·로그인합니다. YouTube 연결과 기업 인증은 가입 후 진행합니다.</p>
    {!configured ? <p className="setup-notice" role="status">카카오 로그인 설정을 준비하고 있습니다.</p> : null}
  </form>;
}
