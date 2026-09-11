import type { Metadata } from "next";
import { SeedPreparationWorkspace } from "./seed-preparation-workspace";

export const metadata: Metadata = { title: "Seed 광고 준비 상세", robots: { index: false, follow: false } };

export default async function SeedDetailPage({ params }: { params: Promise<{ preparationId: string }> }) {
  const { preparationId } = await params;
  return <main id="main" className="wrap account-page seed-page"><SeedPreparationWorkspace preparationId={preparationId} /></main>;
}
