import type { Metadata } from "next";
import { ReconnectPanel } from "./reconnect-panel";

export const metadata: Metadata = { title: "카카오 재연결", robots: { index: false, follow: false } };
export default function ReconnectPage() { return <main id="main" className="auth-page wrap"><ReconnectPanel /></main>; }
