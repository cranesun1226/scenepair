import type { Metadata } from "next";
import { AdvertiserDashboard } from "./dashboard";

export const metadata: Metadata = { title: "내 광고", robots: { index: false, follow: false } };
export default function AdvertiserPage() { return <main id="main" className="wrap account-page"><AdvertiserDashboard /></main>; }
