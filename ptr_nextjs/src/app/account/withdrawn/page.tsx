import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "탈퇴 신청 완료", robots: { index: false, follow: false } };
export default function WithdrawnPage() { return <main id="main" className="auth-page wrap"><section className="auth-panel"><h1>탈퇴 신청이<br />완료됐어요.</h1><p>계정 이용이 종료되었으며 데이터 정리를 진행해요.</p><Link className="button account-submit reconnect-button" href="/">홈으로 이동</Link></section></main>; }
