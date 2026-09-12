import type { Metadata } from "next";
import { Suspense } from "react";
import { PaymentReturn } from "./payment-return";

export const metadata: Metadata = { title: "테스트 결제 결과 확인", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function PaymentReturnPage({ params }: { params: Promise<{ orderId: string }> }) {
  const { orderId } = await params;
  return <main id="main" className="wrap account-page billing-page"><Suspense fallback={<p role="status">결제 결과를 확인하고 있어요…</p>}><PaymentReturn orderId={orderId} /></Suspense></main>;
}
