import type { Metadata } from "next";
import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";

export const metadata: Metadata = {
  title: "포투런 · 제품 URL로 시작하는 첫 광고",
  description: "제품 URL을 등록하고 광고 소재를 준비하세요. 제품 분석과 운영팀 검토를 거쳐 직접 확인한 소재로 첫 광고를 준비합니다.",
};

export default function Home() {
  return <Suspense fallback={<main id="main" role="status">내 광고 화면을 준비하고 있어요…</main>}><EntryFunnel /></Suspense>;
}
