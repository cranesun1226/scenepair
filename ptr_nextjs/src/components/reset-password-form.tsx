"use client";

import { useEffect, useState } from "react";
import { AppShell } from "./app-shell";
import { EnrollmentLayout } from "./enrollment-layout";
import { matchingApi, type BusinessSession } from "@/lib/matching-api";

/** 재설정 메일 링크 목적지. 광고주 진입점에서만 열린다. */
export function ResetPasswordForm({ uid, token, mainHomeUrl }: { uid?: string; token?: string; mainHomeUrl: string }) {
  const [csrf, setCsrf] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(!uid || !token ? "재설정 링크가 올바르지 않습니다. 다시 요청해 주세요." : "");
  const [done, setDone] = useState(false);

  useEffect(() => {
    let cancelled = false;
    matchingApi<BusinessSession>("business/auth/me/").then(me => { if (!cancelled) setCsrf(me.csrf_token); }).catch(e => { if (!cancelled) setError((e as Error).message); });
    return () => { cancelled = true; };
  }, []);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !uid || !token) return;
    if (password !== confirm) { setError("비밀번호가 일치하지 않습니다."); return; }
    setBusy(true); setError("");
    try {
      await matchingApi("business/auth/password-reset/confirm/", csrf, { uid, token, new_password: password });
      setDone(true);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <AppShell mainHomeUrl={mainHomeUrl}><div className="ph-no-capture"><EnrollmentLayout role="business" step={0} compact>
      <h1>새 비밀번호를 설정하세요</h1>
      <p className="enrollment-description">8자 이상, 흔한 조합을 피해 입력해 주세요.</p>
      {error ? <div role="alert" className="notice">{error}</div> : null}
      {done ? <div role="status" className="success-notice">비밀번호를 변경했습니다. <a href="/?auth=login">로그인 화면으로 이동</a></div> : <form className="matching-form enrollment-form" onSubmit={submit}>
        <div className="form-grid">
          <label className="full-width">새 비밀번호<input type="password" required autoComplete="new-password" minLength={8} maxLength={128} value={password} disabled={busy || !csrf} onChange={e => setPassword(e.target.value)} /></label>
          <label className="full-width">새 비밀번호 확인<input type="password" required autoComplete="new-password" minLength={8} maxLength={128} value={confirm} disabled={busy || !csrf} onChange={e => setConfirm(e.target.value)} /></label>
        </div>
        <div className="form-actions"><button className="button primary enrollment-primary" disabled={busy || !csrf || !uid || !token} type="submit">{busy ? "변경 중…" : "비밀번호 변경"}</button></div>
      </form>}
      {!done ? <a className="enrollment-link" href="/?auth=reset">재설정 메일 다시 요청하기</a> : null}
  </EnrollmentLayout></div></AppShell>;
}
