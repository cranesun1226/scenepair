import type { Metadata } from "next";
import { SignupForm } from "./signup-form";

export const metadata: Metadata = { title: "가입 정보 확인", robots: { index: false, follow: false } };
export default function SignupPage() { return <main id="main" className="auth-page wrap"><SignupForm /></main>; }
