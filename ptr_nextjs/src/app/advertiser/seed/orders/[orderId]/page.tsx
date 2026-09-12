import type { Metadata } from "next";
import { SeedOrderDetail } from "./seed-order-detail";

export const metadata: Metadata = { title: "Seed 테스트 참가 주문", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function SeedOrderPage({ params }: { params: Promise<{ orderId: string }> }) {
  const { orderId } = await params;
  return <main id="main" className="wrap account-page billing-page"><SeedOrderDetail orderId={orderId} /></main>;
}
