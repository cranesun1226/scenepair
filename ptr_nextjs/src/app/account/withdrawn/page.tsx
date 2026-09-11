import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "탈퇴 신청 완료", robots: { index: false, follow: false } };
export default function WithdrawnPage() { return <main id="main" className="auth-page wrap"><section className="auth-panel account-state-panel"><h1>탈퇴 신청이<br />완료됐어요.</h1><p>계정 이용과 제품 공개는 종료됐고 개인정보는 기본 24시간 안에 정리해요.</p><div className="account-state-policy"><strong>다시 가입하려면</strong><p>데이터 정리 후 안전 확인에 최대 24시간이 더 걸릴 수 있어요. 이후 카카오로 다시 시작하면 새 계정으로 가입되며 이전 제품은 복구되지 않아요.</p></div><Link className="button account-submit reconnect-button" href="/">홈으로 이동</Link></section></main>; }
