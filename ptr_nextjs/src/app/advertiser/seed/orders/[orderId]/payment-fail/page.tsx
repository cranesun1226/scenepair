import type { Metadata } from "next";
import { Suspense } from "react";
import { PaymentFail } from "./payment-fail";

export const metadata: Metadata = { title: "테스트 결제 안내", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function PaymentFailPage({ params }: { params: Promise<{ orderId: string }> }) {
  const { orderId } = await params;
  return <main id="main" className="wrap account-page billing-page"><Suspense fallback={<p role="status">주문 상태를 확인하고 있어요…</p>}><PaymentFail orderId={orderId} /></Suspense></main>;
}
