import type { Metadata } from "next";
import { Suspense } from "react";
import { MetaIntegration } from "./meta-integration";

export const metadata: Metadata = { title: "Meta 연결 설정", robots: { index: false, follow: false } };
export default function MetaIntegrationPage() { return <main id="main" className="wrap account-page meta-integration-page"><Suspense fallback={<p className="loading-message" role="status">Meta 연결 화면을 준비하는 중…</p>}><MetaIntegration/></Suspense></main>; }
