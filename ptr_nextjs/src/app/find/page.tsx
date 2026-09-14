import { Suspense } from "react";
import type { Metadata } from "next";
import { PageHeading } from "@/components/page-heading";
import { Finder } from "./finder";

export const metadata: Metadata = {
  title: "필요에 맞는 디지털 제품 찾기",
  description: "역할과 필요한 일을 선택하고 포투런이 소개하는 SaaS, 앱, 웹 서비스와 디지털 제품을 찾아보세요.",
  alternates: { canonical: "/find" },
  openGraph: { url: "/find", title: "필요에 맞는 디지털 제품 찾기 | 포투런", description: "역할과 필요한 일을 기준으로 포투런이 소개하는 디지털 제품을 찾아보세요." },
};
export default function FindPage() {
  return <main id="main" className="wrap inner-page finder-page"><PageHeading title="어떤 제품이 필요한가요?" description="하는 일과 필요한 기능을 선택하면 맞는 제품을 찾아드려요." /><Suspense fallback={<p className="muted loading-message" role="status">선택 항목을 불러오는 중…</p>}><Finder /></Suspense></main>;
}
