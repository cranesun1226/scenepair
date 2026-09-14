import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "페이지를 찾을 수 없음",
  robots: { index: false, follow: false },
};

export default function NotFound() { return <main id="main" className="wrap inner-page"><h1 className="page-title">페이지를 찾을 수 없어요.</h1><p className="page-intro">주소를 확인해주세요.</p><Link href="/" className="button page-action">처음으로</Link></main>; }
