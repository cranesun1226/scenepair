"use client";

import Link from "next/link";
import { PageHeading } from "@/components/page-heading";
import { LogOut } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { type AuthMe, getMe, notifyLogout } from "@/lib/auth";

export function AccountSettings() {
  const router = useRouter();
  const nameInput = useRef<HTMLInputElement>(null);
  const logoutDialog = useRef<HTMLDialogElement>(null);
  const logoutTrigger = useRef<HTMLButtonElement>(null);
  const [me, setMe] = useState<AuthMe | null>(null);
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [nameError, setNameError] = useState("");
  const [logoutError, setLogoutError] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const result = await getMe();
      if (!result.authenticated) { router.replace("/login?return_to=/account"); return; }
      if (result.status !== "ACTIVE" || !result.required_consents_current) { router.replace(result.next_path ?? "/account/restricted"); return; }
      setMe(result); setName(result.user?.display_name ?? "");
    } catch { setError("계정 정보를 불러오지 못했어요."); }
  }, [router]);
  useEffect(() => { void load(); }, [load]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setMessage(""); setError(""); setNameError("");
    if (!name.trim()) { setNameError("표시 이름을 입력해주세요."); nameInput.current?.focus(); return; }
    setBusy("save");
    try {
      const result = await api<{ display_name: string }>("account/profile/", { method: "PATCH", body: { display_name: name.trim() } });
      setName(result.display_name);
      setMe(current => current?.user ? { ...current, user: { ...current.user, display_name: result.display_name } } : current);
      setMessage("표시 이름을 저장했어요.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "저장하지 못했어요."); }
    finally { setBusy(""); }
  }
  async function allLogout() {
    if (busy) return;
    setBusy("logout"); setLogoutError("");
    try { await api<void>("auth/logout-all/", { method: "POST" }); notifyLogout(); router.replace("/login"); }
    catch { setLogoutError("로그아웃하지 못했어요. 연결을 확인하고 다시 시도해주세요."); }
    finally { setBusy(""); }
  }
  if (!me) return error ? <div className="seed-load-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}>다시 시도</button></div> : <p role="status">계정 정보를 불러오는 중…</p>;
  return <>
    <PageHeading title="계정 설정" description="표시 이름과 로그인 상태를 관리하세요." />
    {error && <p className="error" role="alert">{error}</p>}
    <section className="settings-section"><h2>프로필</h2><form className="account-form" onSubmit={save} noValidate><div className="field"><label htmlFor="account-name">표시 이름</label><input ref={nameInput} id="account-name" value={name} onChange={event => { setName(event.target.value); setNameError(""); setMessage(""); }} maxLength={30} disabled={Boolean(busy)} aria-invalid={Boolean(nameError)} aria-describedby={nameError ? "account-name-error" : "account-name-hint"} /><small id="account-name-hint">포투런에서 사용할 이름이에요. 최대 30자까지 입력할 수 있어요.</small>{nameError && <p id="account-name-error" className="field-error" role="alert">{nameError}</p>}</div><button className="button secondary" type="submit" disabled={Boolean(busy) || name.trim() === me.user?.display_name}>{busy === "save" ? "저장 중…" : "변경 저장"}</button>{message && <p className="success-message" role="status">{message}</p>}</form></section>
    <section className="settings-section"><h2>로그인과 개인정보</h2><dl className="settings-list"><div><dt>로그인 수단</dt><dd>카카오</dd></div><div><dt>필수 동의</dt><dd>{me.required_consents_current ? "최신 내용 동의 완료" : <Link href="/consents">확인 필요</Link>}</dd></div></dl><button ref={logoutTrigger} type="button" className="text-link" disabled={Boolean(busy)} onClick={() => { setLogoutError(""); logoutDialog.current?.showModal(); }}>모든 기기에서 로그아웃</button></section>
    <dialog ref={logoutDialog} className="disconnect-dialog logout-all-dialog" aria-labelledby="logout-all-title" onCancel={event => { if (busy === "logout") event.preventDefault(); }} onClose={() => logoutTrigger.current?.focus()}>
      <LogOut aria-hidden="true" />
      <h2 id="logout-all-title">모든 기기에서 로그아웃할까요?</h2>
      <p>현재 사용 중인 이 기기를 포함해 로그인된 모든 기기에서 로그아웃됩니다.</p>
      <p>다시 이용하려면 카카오 로그인이 필요해요.</p>
      {logoutError && <p className="error" role="alert">{logoutError}</p>}
      <div><button type="button" className="button secondary" disabled={busy === "logout"} onClick={() => logoutDialog.current?.close()}>계속 로그인</button><button type="button" className="danger-button solid" disabled={busy === "logout"} onClick={() => void allLogout()}>{busy === "logout" ? "로그아웃 중…" : "모든 기기에서 로그아웃"}</button></div>
    </dialog>
    <section className="settings-section danger-zone"><h2>계정 탈퇴</h2><p>등록한 제품과 진행 중인 참가 상태를 확인한 뒤 탈퇴를 진행할 수 있어요.</p><Link className="text-link danger-link" href="/account/withdraw">탈퇴 안내 확인</Link></section>
  </>;
}
