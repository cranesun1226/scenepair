import type { Metadata } from "next";
import { ProductDetail } from "./product-detail";

export const metadata: Metadata = { title: "제품 상세", robots: { index: false, follow: false } };
export default async function ProductPage({ params }: { params: Promise<{ id: string }> }) { const { id } = await params; return <main id="main" className="wrap account-page narrow-account-page"><ProductDetail id={id} /></main>; }
