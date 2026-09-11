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

export function LoginPanel({ onPreview, defaultReturnTo = "/advertiser/seed/new" }: { onPreview: () => void; defaultReturnTo?: string }) {
  const search = useSearchParams();
  const returnTo = allowedNextPath(search.get("return_to") ?? defaultReturnTo);
  const reason = search.get("reason") ?? "";

  return <section className="entry-welcome" aria-labelledby="login-title">
    <h2 id="login-title">좋은 제품의 첫 광고,<br /><span>검토부터 차근차근.</span></h2>
    <p>제품 URL을 분석하고 서로 다른 광고 방향을 준비하세요.<br />운영팀이 제품과 승인 소재를 직접 확인합니다.</p>
    <div className="entry-promotion"><span>Seed 광고 준비</span><strong>소재당 향후 광고비 안내 <em>10,000</em>원</strong><p>현재 결제액 0원 · 광고 집행 전 조건을 다시 승인합니다.</p></div>
    {reasons[reason] && <div className="notice auth-notice" role="alert">{reasons[reason]}</div>}
    <KakaoLoginButton returnTo={returnTo} label="카카오로 시작하기" />
    <p className="entry-auth-hint">처음이어도, 이미 가입했어도 같은 버튼으로 시작해요.</p>
    <details className="entry-details"><summary>시작하면 무엇을 할 수 있나요? <ChevronDown size={16} aria-hidden="true" /></summary><div><p><strong>제품 분석</strong> URL과 직접 입력한 근거를 구분해요.</p><p><strong>운영 검토</strong> 제품 적합성과 경쟁군을 먼저 확인해요.</p><p><strong>소재 승인</strong> 실제 이미지와 문구를 보고 1~3개를 선택해요.</p><small>이번 단계에서는 결제·광고 집행·성과 생성을 하지 않습니다.</small></div></details>
    <button className="entry-preview" onClick={onPreview}>먼저 광고 관리 화면 둘러보기</button>
  </section>;
}
