import type { Metadata } from "next";
import { Receipt } from "./receipt";

export const metadata: Metadata = { title: "접수 확인", referrer: "no-referrer", robots: { index: false, follow: false } };
export default async function ReceiptPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <main id="main" className="wrap receipt-page"><Receipt token={token} /></main>;
}
