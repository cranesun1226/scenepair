"use client";

import { useEffect, useState } from "react";
import { matchingApi, type BusinessSession } from "@/lib/matching-api";

/** 재설정 메일 링크 목적지. 광고주 진입점에서만 열린다. */
export function ResetPasswordForm({ uid, token }: { uid?: string; token?: string }) {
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

  return <main id="main" className="entry-page"><section className="role-entry role-entry--business ph-no-capture" aria-labelledby="reset-password-title">
    <div className="role-entry-message">
      <h1 id="reset-password-title">광고주 비밀번호 재설정</h1>
      <p className="role-entry-description">새 비밀번호는 8자 이상 입력해 주세요.</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      {error ? <div role="alert" className="notice">{error}</div> : null}
      {done ? <div role="status" className="notice">비밀번호를 변경했습니다. <a href="/">로그인 화면으로 이동</a></div> : <form className="matching-form" onSubmit={submit}>
        <div className="form-grid">
          <label className="full-width">새 비밀번호<input type="password" required autoComplete="new-password" minLength={8} maxLength={128} value={password} disabled={busy || !csrf} onChange={e => setPassword(e.target.value)} /></label>
          <label className="full-width">새 비밀번호 확인<input type="password" required autoComplete="new-password" minLength={8} maxLength={128} value={confirm} disabled={busy || !csrf} onChange={e => setConfirm(e.target.value)} /></label>
        </div>
        <div className="form-actions"><button className="button primary" disabled={busy || !csrf} type="submit">{busy ? "변경 중…" : "비밀번호 변경"}</button></div>
      </form>}
    </div></div>
  </section></main>;
}
