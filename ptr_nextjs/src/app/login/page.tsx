import type { Metadata } from "next";
import { Suspense } from "react";
import { LoginPanel } from "./login-panel";

export const metadata: Metadata = { title: "카카오 로그인", robots: { index: false, follow: false } };

export default function LoginPage() {
  return <main id="main" className="auth-page wrap"><Suspense fallback={<p role="status">로그인 화면을 준비하는 중…</p>}><LoginPanel /></Suspense></main>;
}
