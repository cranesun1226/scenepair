"use client";

import Link from "next/link";
import { ArrowUpRight, Menu, X } from "lucide-react";
import { useState } from "react";

export function Header() {
  const [open, setOpen] = useState(false);
  return <header className="site-header wrap">
    <Link href="/" className="brand" aria-label="Porturun 홈"><ArrowUpRight aria-hidden="true" /><span>porturun</span></Link>
    <nav className="desktop-nav" aria-label="주 메뉴">
      <Link href="/#how-it-works">How it works</Link><Link href="/find">Find a product</Link>
      <Link href="/#submit" className="button small">Submit your URL</Link>
    </nav>
    <button className="mobile-menu" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? "메뉴 닫기" : "메뉴 열기"}>{open ? <X /> : <Menu />}</button>
    {open && <nav id="mobile-nav" className="mobile-nav" aria-label="모바일 메뉴">
      <Link onClick={() => setOpen(false)} href="/#how-it-works">How it works</Link>
      <Link onClick={() => setOpen(false)} href="/find">Find a product</Link>
      <Link onClick={() => setOpen(false)} href="/#submit">Submit your URL</Link>
    </nav>}
  </header>;
}

export function Footer() {
  return <footer className="site-footer wrap"><span>Small teams. Real growth.</span><div><Link href="/privacy">개인정보 안내</Link><span className="footer-brand">porturun</span></div></footer>;
}
