"use client";

import { useState } from "react";
import { ApiError } from "@/lib/creator-api";
import { matchingApi } from "@/lib/matching-api";
import { LegalNotice } from "./ui";

const STEPS = ["이메일로 가입하고 인증합니다", "기업 정보로 상담을 신청합니다", "운영진 확인 후 콘솔이 열립니다"];

type Mode = "login" | "signup" | "reset";

const MODE_LABEL: Record<Mode, string> = { login: "로그인", signup: "가입하기", reset: "비밀번호 찾기" };

/** 광고주 이메일 인증 진입 화면. 로그인 성공 시 스탬프를 경유해 복귀한다. */
export function BusinessEntry({ csrf }: { csrf: string }) {
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [needsResend, setNeedsResend] = useState(false);

  function switchMode(next: Mode) {
    setMode(next); setError(""); setInfo(""); setNeedsResend(false); setPassword(""); setConfirm("");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(""); setInfo(""); setNeedsResend(false);
    try {
      if (mode === "login") {
        const result = await matchingApi<{ stamp_url: string }>("business/auth/login/", csrf, { email: email.trim(), password });
        window.location.assign(result.stamp_url);
      } else if (mode === "signup") {
        if (password !== confirm) { setError("비밀번호가 일치하지 않습니다."); return; }
        await matchingApi("business/auth/signup/", csrf, { email: email.trim(), password });
        setInfo("인증 메일을 보냈습니다. 메일의 링크를 눌러 인증을 완료해 주세요.");
      } else {
        await matchingApi("business/auth/password-reset/", csrf, { email: email.trim() });
        setInfo("비밀번호 재설정 메일을 보냈습니다. 메일의 링크를 눌러 주세요.");
      }
    } catch (e) {
      const code = e instanceof ApiError ? e.code : "";
      // 설정 메일이 발송된 경우는 안내로 보여준다.
      if (code === "PASSWORD_SETUP_REQUIRED") setInfo((e as Error).message);
      else setError((e as Error).message);
      setNeedsResend(code === "EMAIL_NOT_VERIFIED");
    } finally { setBusy(false); }
  }

  async function resend() {
    if (busy) return;
    setBusy(true); setError(""); setInfo("");
    try {
      await matchingApi("business/auth/verify-email/resend/", csrf, { email: email.trim() });
      setInfo("인증 메일을 다시 보냈습니다."); setNeedsResend(false);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="role-entry role-entry--business ph-no-capture" aria-labelledby="role-entry-business-title">
    <div className="role-entry-message">
      <h1 id="role-entry-business-title">브랜드에 맞는 협업을 시작하세요</h1>
      <p className="role-entry-description">크리에이터 탐색부터 조건 협의까지 한곳에서.</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">이렇게 진행됩니다</h2>
      <ol className="role-entry-steps">{STEPS.map(step => <li key={step}>{step}</li>)}</ol>
      <div className="form-actions" role="group" aria-label="광고주 인증 방식">
        {(Object.keys(MODE_LABEL) as Mode[]).map(key => <button key={key} type="button" className={mode === key ? "button primary" : "button quiet"} disabled={busy} onClick={() => switchMode(key)}>{MODE_LABEL[key]}</button>)}
      </div>
      {error ? <div role="alert" className="notice">{error}</div> : null}
      {info ? <div role="status" className="notice">{info}</div> : null}
      {needsResend ? <div className="form-actions"><button type="button" className="button quiet" disabled={busy} onClick={() => void resend()}>인증 메일 다시 보내기</button></div> : null}
      <form className="matching-form" onSubmit={submit}>
        <div className="form-grid">
          <label className="full-width">이메일<input type="email" required autoComplete="email" maxLength={254} value={email} disabled={busy} onChange={e => setEmail(e.target.value)} /></label>
          {mode !== "reset" ? <label className="full-width">비밀번호<input type="password" required autoComplete={mode === "login" ? "current-password" : "new-password"} minLength={8} maxLength={128} value={password} disabled={busy} onChange={e => setPassword(e.target.value)} /></label> : null}
          {mode === "signup" ? <label className="full-width">비밀번호 확인<input type="password" required autoComplete="new-password" minLength={8} maxLength={128} value={confirm} disabled={busy} onChange={e => setConfirm(e.target.value)} /></label> : null}
        </div>
        {mode !== "login" ? <p className="action-consent">{mode === "signup" ? "비밀번호는 8자 이상 입력해 주세요. 가입하면 상담을 위한 이메일 처리에 동의하는 것으로 처리됩니다." : "가입한 이메일로 재설정 링크를 보내드립니다."}</p> : null}
        <LegalNotice />
        <div className="form-actions"><button className="button primary" disabled={busy} type="submit">{busy ? "처리 중…" : MODE_LABEL[mode]}</button></div>
      </form>
    </div></div>
  </section>;
}
