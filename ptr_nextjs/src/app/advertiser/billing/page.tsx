import type { Metadata } from "next";
import { BillingHistory } from "./billing-history";

export const metadata: Metadata = { title: "테스트 광고비 내역", robots: { index: false, follow: false } };

export default function BillingPage() {
  return <main id="main" className="wrap account-page billing-page"><BillingHistory /></main>;
}
