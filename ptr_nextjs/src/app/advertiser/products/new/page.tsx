import type { Metadata } from "next";
import { NewProductForm } from "./product-form";

export const metadata: Metadata = { title: "제품 등록", robots: { index: false, follow: false } };
export default function NewProductPage() { return <main id="main" className="wrap account-page narrow-account-page"><NewProductForm /></main>; }
