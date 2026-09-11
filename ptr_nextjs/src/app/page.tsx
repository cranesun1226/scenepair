import { Suspense } from "react";
import { EntryFunnel } from "@/components/entry-funnel";

export default function Home() {
  return <Suspense fallback={<main id="main" role="status">내 광고 화면을 준비하고 있어요…</main>}><EntryFunnel /></Suspense>;
}
