import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "계정 이용 안내", robots: { index: false, follow: false } };
export default function RestrictedPage() { return <main id="main" className="auth-page wrap"><section className="auth-panel"><h1>계정 상태를<br />확인하고 있어요.</h1><p>이용 제한 또는 탈퇴 처리가 진행 중인 계정이에요. 자세한 상태는 운영 문의를 통해 확인해주세요.</p><div className="notice">운영 문의 경로는 서비스 공개 전에 확정됩니다.</div><Link className="text-link" href="/">홈으로 이동</Link></section></main>; }
