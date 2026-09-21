"use client";

import { useState } from "react";
import type { Business } from "@/lib/matching-api";
import { validateWaitlistInput } from "@/lib/safety";
import { GateAccountActions } from "./gate-account";
import { LegalNotice } from "./ui";

export type WaitlistProfile = { name: string; website: string; representative: string; contact_phone: string; contact_email: string };

/** 승인 전 광고주를 상담 대기 등록으로 유도하는 전일 퍼널. 콘솔 내비게이션 없이 단독으로 그린다. */
export function AdvertiserWaitlistGate({ business, csrf, busy, onSubmit, onLogout }: { business: Business; csrf: string; busy: boolean; onSubmit: (profile: WaitlistProfile) => Promise<boolean>; onLogout: () => void }) {
  const [editing, setEditing] = useState(business.status !== "WAITLIST");
  const [name, setName] = useState(business.name);
  const [website, setWebsite] = useState(business.website);
  const [representative, setRepresentative] = useState(business.representative);
  const [phone, setPhone] = useState(business.contact_phone);
  const [email, setEmail] = useState(business.contact_email);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const invalid = validateWaitlistInput({ name, website, representative, phone, email });
    if (invalid) { setError(invalid); return; }
    setError("");
    const ok = await onSubmit({ name: name.trim(), website: website.trim(), representative: representative.trim(), contact_phone: phone.trim(), contact_email: email.trim() });
    if (ok) setEditing(false);
  }

  if (!editing) return <section className="role-entry role-entry--business" aria-labelledby="advertiser-gate-done-title">
    <div className="role-entry-message">
      <h1 id="advertiser-gate-done-title"><span>상담 신청이</span><span><span className="role-entry-highlight">접수되었습니다.</span></span></h1>
      <p className="role-entry-description">운영진이 담당자 연락처로 연락드린 뒤 콘솔을 열어드립니다.</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">신청 정보</h2>
      <dl className="detail-list">{[["기업명", business.name], ["기업 사이트", business.website], ["담당자", business.representative], ["전화번호", business.contact_phone], ["이메일", business.contact_email]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
      <div className="form-actions"><button type="button" className="button quiet" disabled={busy} onClick={() => setEditing(true)}>정보 수정하기</button></div>
      <GateAccountActions csrf={csrf} busy={busy} onLogout={onLogout} />
    </div></div>
  </section>;

  return <section className="role-entry role-entry--business" aria-labelledby="advertiser-gate-title">
    <div className="role-entry-message">
      <h1 id="advertiser-gate-title"><span>광고주 콘솔은</span><span><span className="role-entry-highlight">승인된 기업만</span></span><span>사용할 수 있습니다.</span></h1>
      <p className="role-entry-description">기업 정보와 담당자 연락처를 남겨주시면 운영진이 확인 후 연락드립니다.</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">상담 신청</h2>
      {business.status === "NEEDS_INFO" && business.review_note ? <div role="alert" className="notice">{business.review_note}</div> : null}
      {error ? <div role="alert" className="notice">{error}</div> : null}
      <form className="matching-form" onSubmit={submit}>
        <div className="form-grid">
          <label>기업명<input required maxLength={120} autoComplete="organization" value={name} disabled={busy} onChange={e => setName(e.target.value)} /></label>
          <label>담당자 이름<input required maxLength={80} autoComplete="name" value={representative} disabled={busy} onChange={e => setRepresentative(e.target.value)} /></label>
          <label className="full-width">기업 사이트 URL<input type="url" required autoComplete="url" value={website} disabled={busy} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label>
          <label>담당자 전화번호<input required inputMode="tel" autoComplete="tel" maxLength={16} value={phone} disabled={busy} onChange={e => setPhone(e.target.value)} placeholder="010-1234-5678" /></label>
          <label>담당자 이메일<input type="email" required autoComplete="email" maxLength={254} value={email} disabled={busy} onChange={e => setEmail(e.target.value)} /></label>
        </div>
        <p className="action-consent">제출하면 상담을 위한 기업 정보와 담당자 연락처 처리에 동의하는 것으로 처리됩니다.</p>
        <LegalNotice />
        <div className="form-actions"><button className="button primary" disabled={busy} type="submit">{busy ? "접수 중…" : business.status === "WAITLIST" ? "정보 수정하기" : "상담 신청하기"}</button></div>
      </form>
      <GateAccountActions csrf={csrf} busy={busy} onLogout={onLogout} />
    </div></div>
  </section>;
}
