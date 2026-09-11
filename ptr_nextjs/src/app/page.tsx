import type { Metadata } from "next";
import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";

export const metadata: Metadata = {
  title: "포투런 · 광고의 시작부터 성과까지, 한곳에서",
  description: "제품 등록부터 광고 운영, 성과 확인까지 포투런에서 통합 관리하세요. 광고비 1만원 지원 프로모션으로 시작하세요.",
};

export default function Home() {
  return <Suspense fallback={<main id="main" role="status">내 광고 화면을 준비하고 있어요…</main>}><EntryFunnel /></Suspense>;
}
