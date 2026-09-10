import type { Metadata } from "next";
import { ExperimentDashboard } from "./experiment-dashboard";

export const metadata: Metadata = { title: "실험 성과", robots: { index: false, follow: false } };
export default async function ExperimentPage({ params }: { params: Promise<{ id: string }> }) { const { id } = await params; return <main id="main" className="wrap account-page report-page"><ExperimentDashboard id={id}/></main>; }
