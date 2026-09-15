"use client";

import { useEffect, useState } from "react";
import { matchingApi } from "@/lib/matching-api";

type Contact = { email: string; email_verified: boolean; email_enabled: boolean; email_available: boolean; phone: string; phone_source: string };

export function AccountContact({ csrf, onSaved }: { csrf: string; onSaved?: () => Promise<void> }) {
  const [contact, setContact] = useState<Contact>();
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [consent, setConsent] = useState(false);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [expanded, setExpanded] = useState(false);

  async function reload(signal?: AbortSignal) {
    const result = await matchingApi<Contact>("account/contact/", undefined, undefined, signal);
    if (signal?.aborted) return;
    setContact(result); setEmail(result.email); setPhone(result.phone); setEnabled(result.email_enabled);
    if (!contact && !result.email && !result.phone) setExpanded(true);
  }

  useEffect(() => {
    const controller = new AbortController();
    const proof = new URLSearchParams(window.location.search).has("verify_contact") ? window.location.hash.slice(1) : "";
    const pendingProof = proof || sessionStorage.getItem("porturun_contact_proof") || "";
    if (pendingProof) {
      setToken(pendingProof); setExpanded(true);
      sessionStorage.setItem("porturun_contact_proof", pendingProof);
      window.history.replaceState(null, "", "/?verify_contact=1");
    }
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, []);

  async function act(path: string, data: unknown, result: string) {
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`account/contact/${path}`, csrf, data); await reload(); await onSaved?.(); setConsent(false); setSuccess(result); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  const verified = !!contact?.email_verified && email.trim().toLowerCase() === contact.email;
  return <details className="matching-card account-contact" open={expanded} onToggle={e => setExpanded(e.currentTarget.open)}><summary>계정 연락처</summary><p>인증·매칭 진행과 운영팀 연락에 사용할 연락처를 관리합니다. 카카오가 제공하지 않은 정보는 직접 등록할 수 있습니다. 광고성 안내에는 사용하지 않습니다.</p>
    {error ? <p className="notice" role="alert">{error}</p> : null}{success ? <p className="success-notice" role="status">{success}</p> : null}
    {!contact ? <p role="status">연락처를 불러오고 있습니다…</p> : <>
      {token ? <div className="setup-notice"><p>연락 이메일의 인증 링크를 확인합니다.</p><button className="button quiet" disabled={busy} onClick={() => void act("email/confirm/", { token }, "이메일 수신 확인을 완료했습니다.").then(ok => { if (ok) { setToken(""); sessionStorage.removeItem("porturun_contact_proof"); window.history.replaceState(null, "", "/"); } })}>이메일 인증 완료하기</button></div> : null}
      <form className="matching-form" onSubmit={e => { e.preventDefault(); void act("save/", { email, phone, consent, email_enabled: verified && enabled }, "연락처를 저장했습니다."); }}>
        <div className="form-grid"><label>연락 이메일 (선택)<input type="email" maxLength={254} autoComplete="email" value={email} onChange={e => { setEmail(e.target.value); setEnabled(false); }} /></label><label>연락 전화번호 (선택)<input type="tel" maxLength={32} autoComplete="tel" value={phone} onChange={e => setPhone(e.target.value)} placeholder="010-1234-5678" /></label></div>
        <p className="small-muted">이메일: {verified ? "수신 확인 완료" : "수신 확인 전"} · 전화번호: {contact.phone_source === "kakao" && phone === contact.phone ? "카카오에서 제공" : "직접 입력 · 별도 본인 인증 없음"}. 전화·문자·카카오톡 자동 발송은 제공하지 않습니다.</p>
        <label className="consent"><input type="checkbox" className="check" checked={consent} onChange={e => setConsent(e.target.checked)} /><span>등록한 연락처를 서비스 진행 연락에 사용하는 데 동의합니다. 연락처 변경 시 확인해 주세요.</span></label>
        <label className="consent"><input type="checkbox" className="check" checked={enabled} disabled={!verified} onChange={e => setEnabled(e.target.checked)} /><span>서비스 내 알림 외에 인증 결과·매칭 진행 안내를 이메일로도 받겠습니다. (선택)</span></label>
        {!contact.email_available ? <p className="small-muted">이메일 발송을 준비 중입니다. 현재 진행 안내는 서비스 내 알림에서 확인해 주세요.</p> : null}
        <div className="form-actions"><button className="button primary" disabled={busy} type="submit">연락처 저장</button>{contact.email && !contact.email_verified ? <button className="button quiet" disabled={busy || !contact.email_available || email !== contact.email} type="button" onClick={() => void act("email/", {}, "인증 메일을 보냈습니다. 요청한 계정으로 로그인한 브라우저에서 링크를 열어주세요.")}>이메일 수신 확인</button> : null}</div>
      </form>
    </>}
  </details>;
}
