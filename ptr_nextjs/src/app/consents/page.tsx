import type { Metadata } from "next";
import { ConsentRenewal } from "./renewal";

export const metadata: Metadata = { title: "변경 약관 확인", robots: { index: false, follow: false } };
export default function ConsentsPage() { return <main id="main" className="auth-page wrap"><ConsentRenewal /></main>; }
