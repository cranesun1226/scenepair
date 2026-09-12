import type { Metadata } from "next";
import { redirect } from "next/navigation";

export const metadata: Metadata = { title: "AI 광고 소재 만들기", robots: { index: false, follow: false } };

export default async function NewCreativePage({ searchParams }: { searchParams: Promise<{ url?: string; product_id?: string }> }) {
  const query = await searchParams;
  const params = new URLSearchParams();
  if (query.url) params.set("url", query.url);
  if (query.product_id) params.set("product_id", query.product_id);
  redirect(`/advertiser/seed/new${params.size ? `?${params}` : ""}`);
}
