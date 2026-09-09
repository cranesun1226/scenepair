import type { Metadata } from "next";
import { WithdrawalPanel } from "./withdrawal-panel";

export const metadata: Metadata = { title: "계정 탈퇴", robots: { index: false, follow: false } };
export default function WithdrawPage() { return <main id="main" className="wrap account-page narrow-account-page"><WithdrawalPanel /></main>; }
