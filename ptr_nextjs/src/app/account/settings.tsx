"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { AuthMe, getMe, notifyLogout } from "@/lib/auth";

export function AccountSettings() {
  const router = useRouter(); const [me, setMe] = useState<AuthMe | null>(null); const [name, setName] = useState(""); const [message, setMessage] = useState(""); const [error, setError] = useState("");
  useEffect(() => { void getMe().then(result => { if (!result.authenticated) router.replace("/login?return_to=/account"); else { setMe(result); setName(result.user?.display_name ?? ""); } }).catch(() => setError("계정 정보를 불러오지 못했어요.")); }, [router]);
  async function save(event: FormEvent) { event.preventDefault(); setMessage(""); setError(""); try { const result = await api<{ display_name: string }>("account/profile/", { method: "PATCH", body: { display_name: name } }); setName(result.display_name); setMessage("표시 이름을 저장했어요."); } catch (caught) { setError(caught instanceof Error ? caught.message : "저장하지 못했어요."); } }
  async function allLogout() { await api<void>("auth/logout-all/", { method: "POST" }); notifyLogout(); router.replace("/login"); }
  if (!me && !error) return <p role="status">계정 정보를 불러오는 중…</p>;
  return <><div className="account-heading"><div><h1>계정 설정</h1><p>광고주 계정 정보와 로그인 상태를 관리하세요.</p></div></div>{error && <p className="error" role="alert">{error}</p>}<section className="settings-section"><form className="account-form" onSubmit={save}><div className="field"><label htmlFor="account-name">표시 이름</label><input id="account-name" value={name} onChange={event => setName(event.target.value)} maxLength={30} /></div><button className="button secondary" type="submit">변경 저장</button>{message && <p className="success-message" role="status">{message}</p>}</form></section><section className="settings-section"><h2>로그인과 개인정보</h2><dl className="settings-list"><div><dt>로그인 수단</dt><dd>카카오</dd></div><div><dt>필수 동의</dt><dd>{me?.required_consents_current ? "최신 내용 동의 완료" : <Link href="/consents">확인 필요</Link>}</dd></div></dl><button type="button" className="text-link" onClick={allLogout}>모든 기기에서 로그아웃</button></section><section className="settings-section danger-zone"><h2>계정 탈퇴</h2><p>제품과 진행 중인 광고 상태를 확인한 뒤 탈퇴를 진행할 수 있어요.</p><Link className="text-link danger-link" href="/account/withdraw">탈퇴 알아보기</Link></section></>;
}
