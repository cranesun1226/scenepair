import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { BetaWorkspace } from "@/components/beta-workspace";
import { ScenePairLanding } from "@/components/scenepair-landing";
import { publicBetaEnabled } from "@/lib/public-beta";
import { productLocationTab, productQuery, type EntryParams } from "@/lib/product-routing";
import { scenePairRoutes } from "@/lib/scenepair-routes";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ role: string }>;
}): Promise<Metadata> {
  const { role } = await params;
  const title =
    role === "advertiser"
      ? "광고주 · 씬페어"
      : role === "creator"
        ? "인플루언서 · 씬페어"
        : "씬페어 · ScenePair";
  return { title, robots: { index: false, follow: false } };
}

export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ role: string; view?: string[] }>;
  searchParams: Promise<EntryParams>;
}) {
  if (!scenePairRoutes || !publicBetaEnabled()) notFound();
  const { role, view } = await params;
  if (role !== "main" && role !== "creator" && role !== "advertiser") notFound();
  if (!view?.length) return <ScenePairLanding role={role} />;
  if (role === "main") notFound();

  const query = productQuery(await searchParams);
  const path = `/${view.join("/")}`;
  const tab = productLocationTab("creator", new URL(path + query, "http://localhost"));
  if (!tab) notFound();
  return <BetaWorkspace routeProduct={role} initialTab={tab} initialSearch={query} />;
}
