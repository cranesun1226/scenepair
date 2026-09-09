import type { Metadata } from "next";
import { AccountSettings } from "./settings";

export const metadata: Metadata = { title: "계정 설정", robots: { index: false, follow: false } };
export default function AccountPage() { return <main id="main" className="wrap account-page narrow-account-page"><AccountSettings /></main>; }
