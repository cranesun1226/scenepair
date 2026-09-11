import type { Metadata } from "next";
import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";

export const metadata: Metadata = { title: "카카오 로그인", robots: { index: false, follow: false } };

export default function LoginPage() {
  return <Suspense fallback={<main id="main" role="status">로그인 화면을 준비하는 중…</main>}><EntryFunnel initialStep="login" /></Suspense>;
}
