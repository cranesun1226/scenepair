"use client";

import { useEffect, useState } from "react";
import { LegalNotice } from "./ui";

export function KakaoLogin({ csrf, configured, business = false }: { csrf: string; configured: boolean; business?: boolean }) {
  // 로그인 후 복귀 경로. 하이드레이션 mismatch를 피하려고 마운트 후 읽는다.
  const [next, setNext] = useState("/");
  useEffect(() => { setNext(window.location.pathname + window.location.search); }, []);
  return <form method="post" action={`${business ? "/api/business" : "/api"}/auth/kakao/start/`} className="oauth-form" onSubmit={e => { e.currentTarget.querySelector("button[type=submit]")?.setAttribute("disabled", ""); }}>
    <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
    <input type="hidden" name="next" value={next} />
    <p className="action-consent">계속하면 로그인을 위한 카카오 계정 정보 처리에 동의하는 것으로 처리됩니다.</p>
    <LegalNotice />
    <button className="button kakao-button" disabled={!configured || !csrf} type="submit"><svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 3C6.5 3 2 6.5 2 10.8c0 2.8 1.9 5.2 4.7 6.6l-1 3.7c-.1.3.2.5.5.3l4.3-2.9h1.5c5.5 0 10-3.5 10-7.7S17.5 3 12 3Z" /></svg>카카오로 시작하기</button>
    {!configured ? <p className="setup-notice" role="status">카카오 로그인 설정을 준비하고 있습니다.</p> : null}
  </form>;
}
