import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "페이지를 찾을 수 없음",
  robots: { index: false, follow: false },
};

export default function NotFound() {
  return (
    <main id="main" className="pivot-page error-page">
      <h1>페이지를 찾을 수 없습니다.</h1>
      <p>주소를 확인해 주세요.</p>
      <div className="empty-actions">
        <Link href="/" className="button primary">
          처음으로
        </Link>
      </div>
    </main>
  );
}
