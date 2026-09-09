import { Suspense } from "react";
import type { Metadata } from "next";
import { Finder } from "./finder";

export const metadata: Metadata = { title: "제품 찾기" };
export default function FindPage() {
  return <main id="main" className="wrap inner-page finder-page"><h1 className="page-title">지금, 어떤 제품이 필요한가요?</h1><p className="page-intro">어떤 일을 하고, 무엇이 필요한지. 두 가지를 알려주세요.</p><Suspense fallback={<p className="muted loading-message" role="status">선택 항목을 불러오는 중…</p>}><Finder /></Suspense></main>;
}
