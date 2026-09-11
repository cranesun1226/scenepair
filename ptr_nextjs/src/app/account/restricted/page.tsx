import type { Metadata } from "next";
import { Suspense } from "react";
import { RestrictedPanel } from "./restricted-panel";

export const metadata: Metadata = { title: "계정 이용 안내", robots: { index: false, follow: false } };
export default function RestrictedPage() { return <main id="main" className="auth-page wrap"><Suspense fallback={<section className="auth-panel"><p className="loading-message" role="status">계정 상태를 확인하는 중…</p></section>}><RestrictedPanel /></Suspense></main>; }
