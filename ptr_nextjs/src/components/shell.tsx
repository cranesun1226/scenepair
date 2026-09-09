"use client";

import Link from "next/link";
import { BrandLogo } from "@/components/brand-logo";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { getMe, AuthMe, notifyLogout } from "@/lib/auth";
import { api } from "@/lib/api";
import { getPublicConfig } from "@/lib/config";
import { useRouter } from "next/navigation";

export function Header() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [me, setMe] = useState<AuthMe | null>(null);
  const [accountEnabled, setAccountEnabled] = useState<boolean | null>(null);
  const menuButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        menuButton.current?.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  useEffect(() => {
    let active = true;
    const refresh = () => { void Promise.all([getMe(), getPublicConfig()]).then(([result, config]) => { if (active) { setMe(result); setAccountEnabled(config.advertiser_kakao_enabled); } }).catch(() => { if (active) { setMe({ authenticated: false }); setAccountEnabled(true); } }); };
    refresh();
    const channel = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("porturun:auth") : null;
    channel?.addEventListener("message", refresh);
    window.addEventListener("focus", refresh);
    return () => { active = false; channel?.close(); window.removeEventListener("focus", refresh); };
  }, []);

  async function signOut() {
    await api<void>("auth/logout/", { method: "POST" }).catch(() => undefined);
    setMe({ authenticated: false }); notifyLogout(); setOpen(false); router.replace("/login");
  }

  return <header className="site-header wrap">
    <BrandLogo />
    <nav className="desktop-nav" aria-label="주 메뉴">
      <Link href="/find">제품 찾기</Link>
      {me === null && <span className="header-skeleton" aria-hidden="true" />}
      {me?.authenticated && me.status === "ACTIVE" ? <><Link href="/advertiser">내 광고</Link><Link href="/account" className="account-menu-link">{me.user?.display_name || "계정"}</Link><button className="nav-button" type="button" onClick={signOut}>로그아웃</button></> : me && (accountEnabled ? <Link href="/login" className="button small">광고주 시작하기 <ArrowUpRight aria-hidden="true" /></Link> : <Link href="/#submit" className="button small">제품 제출 <ArrowUpRight aria-hidden="true" /></Link>)}
    </nav>
    <button ref={menuButton} className="mobile-menu" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? "메뉴 닫기" : "메뉴 열기"}>{open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}</button>
    {open && <nav id="mobile-nav" className="mobile-nav" aria-label="모바일 메뉴">
      <Link onClick={() => setOpen(false)} href="/find">제품 찾기</Link>
      {me?.authenticated && me.status === "ACTIVE" ? <><Link onClick={() => setOpen(false)} href="/advertiser">내 광고</Link><Link onClick={() => setOpen(false)} href="/account">계정 설정</Link><button type="button" onClick={signOut}>로그아웃</button></> : accountEnabled ? <Link onClick={() => setOpen(false)} href="/login">광고주 시작하기</Link> : <Link onClick={() => setOpen(false)} href="/#submit">제품 제출</Link>}
    </nav>}
  </header>;
}

export function Footer() {
  return <footer className="site-footer wrap"><div className="footer-identity"><BrandLogo placement="footer" /><span className="footer-tagline">좋은 제품과 필요한 사람 사이.</span></div><div className="footer-links"><Link href="/terms">이용약관</Link><Link href="/privacy">개인정보 처리방침</Link></div></footer>;
}
