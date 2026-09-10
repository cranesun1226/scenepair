import type { Metadata } from "next";
import { NewCreativeProject } from "./new-creative-project";

export const metadata: Metadata = { title: "AI 광고 소재 만들기", robots: { index: false, follow: false } };

export default async function NewCreativePage({ searchParams }: { searchParams: Promise<{ url?: string; product_id?: string }> }) {
  const query = await searchParams;
  return <main id="main" className="wrap account-page creative-page"><NewCreativeProject initialUrl={query.url ?? ""} productId={query.product_id ?? ""} /></main>;
}
