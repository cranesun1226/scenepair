"use client";

import Image from "next/image";
import Link from "next/link";
import { Menu, X } from "lucide-react";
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
    <Link href="/" className="brand" aria-label="포투런 홈">
      <Image src="/brand/porturun-logo.png" width={40} height={40} sizes="(max-width: 767px) 36px, 40px" alt="" className="brand-logo" priority />
      <span>포투런</span>
    </Link>
    <nav className="desktop-nav" aria-label="주 메뉴">
      <Link href="/#how-it-works">이용 방법</Link><Link href="/find">제품 찾기</Link>
      <Link href="/#submit" className="button small secondary">제품 제출</Link>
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
  return <footer className="site-footer wrap"><span>포투런</span><Link href="/privacy">개인정보 안내</Link></footer>;
}
