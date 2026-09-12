import type { Metadata } from "next";
import { EnrollmentList } from "./enrollment-list";

export const metadata: Metadata = { title: "Seed 테스트 참가 내역", robots: { index: false, follow: false } };

export default function EnrollmentListPage() {
  return <main id="main" className="wrap account-page billing-page"><EnrollmentList /></main>;
}
