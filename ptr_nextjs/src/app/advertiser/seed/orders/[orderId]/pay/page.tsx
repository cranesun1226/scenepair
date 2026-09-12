import type { Metadata } from "next";
import { SeedPayment } from "./seed-payment";

export const metadata: Metadata = { title: "Seed 테스트 결제", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function SeedPaymentPage({ params }: { params: Promise<{ orderId: string }> }) {
  const { orderId } = await params;
  return <main id="main" className="wrap account-page billing-page"><SeedPayment orderId={orderId} /></main>;
}
