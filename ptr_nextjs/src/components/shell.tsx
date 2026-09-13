"use client";

import Link from "next/link";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { BrandLogo } from "@/components/brand-logo";
import { getMe, type AuthMe, notifyLogout } from "@/lib/auth";
import { api } from "@/lib/api";

export function Header() {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [me, setMe] = useState<AuthMe | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const menuButton = useRef<HTMLButtonElement>(null);

  useEffect(() => { setOpen(false); }, [pathname]);
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") { setOpen(false); menuButton.current?.focus(); }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  useEffect(() => {
    let active = true;
    const refresh = () => { void getMe().then(result => { if (active) setMe(result); }).catch(() => { if (active) setMe({ authenticated: false }); }); };
    refresh();
    const channel = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("porturun:auth") : null;
    channel?.addEventListener("message", refresh);
    window.addEventListener("focus", refresh);
    return () => { active = false; channel?.close(); window.removeEventListener("focus", refresh); };
  }, [pathname]);

  async function signOut() {
    if (busy) return;
    setBusy(true); setError("");
    try {
      await api<void>("auth/logout/", { method: "POST" });
      setMe({ authenticated: false }); notifyLogout(); setOpen(false); router.replace("/login");
    } catch { setError("로그아웃하지 못했어요. 다시 시도해주세요."); }
    finally { setBusy(false); }
  }

  if (["/", "/en", "/login", "/signup"].includes(pathname)) return null;
  const active = me?.authenticated && me.status === "ACTIVE";
  const links = active ? [
    { href: "/advertiser", label: "내 광고", current: pathname.startsWith("/advertiser") && !pathname.includes("/orders/") && !pathname.endsWith("/enrollments") && !pathname.startsWith("/advertiser/billing") },
    ...(me.advertiser_account?.seed_billing_enabled ? [
      { href: "/advertiser/seed/enrollments", label: "테스트 참가", current: pathname.includes("/orders/") || pathname.endsWith("/enrollments") },
      { href: "/advertiser/billing", label: "광고비 내역", current: pathname.startsWith("/advertiser/billing") },
    ] : []),
    { href: "/find", label: "제품 찾기", current: pathname === "/find" },
    { href: "/account", label: "계정 설정", current: pathname.startsWith("/account") },
  ] : [{ href: "/find", label: "제품 찾기", current: pathname === "/find" }];

  const navigation = <>
    {links.map(link => <Link key={link.href} href={link.href} aria-current={link.current ? "page" : undefined} onClick={() => setOpen(false)}>{link.label}</Link>)}
    {me === null ? <span className="header-skeleton" aria-hidden="true" /> : active ? <button className="nav-button" type="button" onClick={() => void signOut()} disabled={busy}>{busy ? "로그아웃 중…" : "로그아웃"}</button> : <Link href={me.authenticated ? me.next_path ?? "/account" : "/login"} className="button small">{me.authenticated ? "계정 확인" : "카카오로 시작하기"}<ArrowUpRight aria-hidden="true" /></Link>}
  </>;

  return <header className="site-header wrap">
    <BrandLogo />
    <nav className="desktop-nav" aria-label="주 메뉴">{navigation}</nav>
    <button ref={menuButton} className="mobile-menu" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? "메뉴 닫기" : "메뉴 열기"}>{open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}</button>
    {open && <nav id="mobile-nav" className="mobile-nav" aria-label="모바일 메뉴">{navigation}</nav>}
    {error && <p className="header-error error" role="alert">{error}</p>}
  </header>;
}

export function Footer() {
  const pathname = usePathname();
  if (["/", "/en", "/login", "/signup"].includes(pathname)) return null;
  return <footer className="site-footer wrap"><div className="footer-identity"><BrandLogo placement="footer" /><span className="footer-tagline">좋은 제품과 필요한 사람 사이.</span></div><div className="footer-links"><Link href="/terms">이용약관</Link><Link href="/privacy">개인정보 처리방침</Link></div></footer>;
}
