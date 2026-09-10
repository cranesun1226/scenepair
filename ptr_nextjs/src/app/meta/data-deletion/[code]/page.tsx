import type { Metadata } from "next";
import { DeletionStatus } from "./status";

export const metadata: Metadata = { title: "Meta 데이터 삭제 상태", robots: { index: false, follow: false } };
export default async function DataDeletionPage({ params }: { params: Promise<{ code: string }> }) { const { code } = await params; return <main id="main" className="wrap legal-page"><DeletionStatus code={code}/></main>; }
