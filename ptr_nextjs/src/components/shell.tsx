"use client";

import Link from "next/link";
import { BrandLogo } from "@/components/brand-logo";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function Header() {
  const [open, setOpen] = useState(false);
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

  return <header className="site-header wrap">
    <BrandLogo />
    <nav className="desktop-nav" aria-label="주 메뉴">
      <Link href="/#how-it-works">이용 방법</Link><Link href="/find">제품 찾기</Link>
      <Link href="/#submit" className="button small">제품 제출 <ArrowUpRight aria-hidden="true" /></Link>
    </nav>
    <button ref={menuButton} className="mobile-menu" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? "메뉴 닫기" : "메뉴 열기"}>{open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}</button>
    {open && <nav id="mobile-nav" className="mobile-nav" aria-label="모바일 메뉴">
      <Link onClick={() => setOpen(false)} href="/#how-it-works">이용 방법</Link>
      <Link onClick={() => setOpen(false)} href="/find">제품 찾기</Link>
      <Link onClick={() => setOpen(false)} href="/#submit">제품 제출</Link>
    </nav>}
  </header>;
}

export function Footer() {
  return <footer className="site-footer wrap"><div className="footer-identity"><BrandLogo placement="footer" /><span className="footer-tagline">좋은 제품과 필요한 사람 사이.</span></div><Link href="/privacy">개인정보 안내</Link></footer>;
}
