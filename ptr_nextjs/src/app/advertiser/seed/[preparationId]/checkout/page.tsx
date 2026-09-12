import type { Metadata } from "next";
import { SeedCheckout } from "./seed-checkout";

export const metadata: Metadata = { title: "Seed 테스트 참가 신청", robots: { index: false, follow: false }, referrer: "no-referrer" };

export default async function SeedCheckoutPage({ params }: { params: Promise<{ preparationId: string }> }) {
  const { preparationId } = await params;
  return <main id="main" className="wrap account-page billing-page"><SeedCheckout preparationId={preparationId} /></main>;
}
