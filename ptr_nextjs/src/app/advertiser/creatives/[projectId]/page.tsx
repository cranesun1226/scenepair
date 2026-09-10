import type { Metadata } from "next";
import { CreativeWorkspace } from "./creative-workspace";

export const metadata: Metadata = { title: "AI 광고 소재", robots: { index: false, follow: false } };

export default async function CreativePage({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  return <main id="main" className="wrap account-page creative-page"><CreativeWorkspace projectId={projectId} /></main>;
}
