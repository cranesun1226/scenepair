import type { Metadata } from "next";
import { KakaoLoginButton } from "@/components/kakao-login-button";

export const metadata: Metadata = { title: "카카오 재연결", robots: { index: false, follow: false } };
export default function ReconnectPage() { return <main id="main" className="auth-page wrap"><section className="auth-panel"><h1>카카오 연결을<br />다시 확인해주세요.</h1><p>카카오 연결이 해제되어 본인 확인이 필요해요. 기존 계정에 연결된 같은 카카오로 진행해주세요.</p><KakaoLoginButton intent="reconnect" returnTo="/account" /></section></main>; }
