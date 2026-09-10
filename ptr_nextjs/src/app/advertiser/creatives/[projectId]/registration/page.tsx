import type { Metadata } from "next";
import { CreativeRegistrationPanel } from "./registration-panel";

export const metadata: Metadata = { title: "Meta 광고 등록", robots: { index: false, follow: false } };

export default async function RegistrationPage({ params }: { params: Promise<{ projectId: string }> }) {
  const { projectId } = await params;
  return <main id="main" className="wrap account-page creative-page"><CreativeRegistrationPanel projectId={projectId} /></main>;
}
