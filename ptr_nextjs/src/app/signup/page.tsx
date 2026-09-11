import type { Metadata } from "next";
import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";
import { SignupForm } from "./signup-form";

export const metadata: Metadata = { title: "가입 정보 확인", robots: { index: false, follow: false } };
export default function SignupPage() { return <Suspense fallback={<main id="main" role="status">가입 화면을 준비하는 중…</main>}><EntryFunnel initialStep="signup"><SignupForm /></EntryFunnel></Suspense>; }
