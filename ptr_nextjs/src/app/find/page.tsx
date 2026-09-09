import { Suspense } from "react";
import type { Metadata } from "next";
import { Finder } from "./finder";

export const metadata: Metadata = { title: "제품 찾기" };
export default function FindPage() {
  return <main id="main" className="wrap inner-page"><h1 className="page-title">필요한 제품을 찾아보세요.</h1><p className="page-intro">역할과 필요한 일을 선택해주세요.</p><Suspense fallback={<p className="muted loading-message" role="status">선택 항목을 불러오는 중…</p>}><Finder /></Suspense></main>;
}
