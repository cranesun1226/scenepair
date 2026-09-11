"use client";

import { useSearchParams } from "next/navigation";
import { ChevronDown } from "lucide-react";
import { KakaoLoginButton } from "@/components/kakao-login-button";
import { allowedNextPath } from "@/lib/auth";

const reasons: Record<string, string> = {
  cancelled: "카카오 로그인이 취소됐어요. 원할 때 다시 시작할 수 있어요.",
  oauth_expired: "로그인 정보를 확인할 수 없어요. 쿠키를 허용하고 같은 브라우저에서 다시 시도해주세요.",
  provider_error: "카카오 연결이 원활하지 않아요. 잠시 후 다시 시도해주세요.",
  account_switch_required: "다른 카카오 계정으로 계속하려면 먼저 로그아웃해주세요.",
};

export function LoginPanel({ onPreview }: { onPreview: () => void }) {
  const search = useSearchParams();
  const returnTo = allowedNextPath(search.get("return_to") ?? undefined);
  const reason = search.get("reason") ?? "";

  return <section className="entry-welcome" aria-labelledby="login-title">
    <h2 id="login-title">흩어진 광고 관리,<br /><span>이제 한곳에서.</span></h2>
    <p>제품 등록부터 광고 운영, 성과 확인까지.<br />포투런에서 내 제품의 성장을 시작하세요.</p>
    <div className="entry-promotion"><span>포투런 시작 프로모션</span><strong>광고비 <em>10,000</em>원 지원</strong><p>첫 광고를 시작할 때, 부담은 조금 더 가볍게.</p></div>
    {reasons[reason] && <div className="notice auth-notice" role="alert">{reasons[reason]}</div>}
    <KakaoLoginButton returnTo={returnTo} label="카카오로 시작하기" />
    <p className="entry-auth-hint">처음이어도, 이미 가입했어도 같은 버튼으로.</p>
    <details className="entry-details"><summary>시작하면 무엇을 할 수 있나요? <ChevronDown size={16} aria-hidden="true" /></summary><div><p><strong>제품 등록</strong> URL 하나로 내 제품을 등록해요.</p><p><strong>광고 운영</strong> 준비부터 운영 현황까지 한곳에서 확인해요.</p><p><strong>성과 확인</strong> 광고 성과를 보고 다음 실험을 준비해요.</p><small>처음이라면 카카오 인증 후 이름과 필수 동의만 확인해요.</small></div></details>
    <button className="entry-preview" onClick={onPreview}>먼저 광고 관리 화면 둘러보기</button>
  </section>;
}
