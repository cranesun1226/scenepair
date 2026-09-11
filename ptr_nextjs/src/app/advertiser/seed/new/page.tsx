import type { Metadata } from "next";
import { SeedPreparationForm } from "./seed-preparation-form";

export const metadata: Metadata = { title: "Seed 제품 준비", robots: { index: false, follow: false } };

export default async function NewSeedPage({ searchParams }: { searchParams: Promise<{ url?: string; product_id?: string }> }) {
  const params = await searchParams;
  return <main id="main" className="wrap account-page seed-page"><SeedPreparationForm initialUrl={params.url ?? ""} productId={params.product_id ?? ""} /></main>;
}
