import type { Metadata } from "next";
import { SeedPreparationList } from "./seed-preparation-list";

export const metadata: Metadata = { title: "내 Seed 광고 준비", robots: { index: false, follow: false } };

export default function SeedPage() {
  return <main id="main" className="wrap account-page seed-page"><SeedPreparationList /></main>;
}
