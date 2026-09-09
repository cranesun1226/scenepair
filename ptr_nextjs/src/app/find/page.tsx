import { Suspense } from "react";
import type { Metadata } from "next";
import { Finder } from "./finder";

export const metadata: Metadata = { title: "내게 맞는 제품 찾기" };
export default function FindPage() {
  return <main id="main" className="wrap inner-page"><h1 className="page-title">지금 필요한 제품을 찾아보세요.</h1><p className="page-intro">지금 어떤 제품이 필요한가요? 간단한 선택으로, 당신에게 맞는 제품을 찾아드립니다.</p><Suspense fallback={<p className="muted">제품 찾기를 준비하고 있어요…</p>}><Finder /></Suspense></main>;
}
