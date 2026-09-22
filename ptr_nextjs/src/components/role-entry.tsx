import { KakaoLogin } from "./kakao-login";
import { EnrollmentLayout } from "./enrollment-layout";

export function RoleEntry({ csrf, configured }: { csrf: string; configured: boolean }) {
  return <EnrollmentLayout role="creator" step={0}>
    <span className="enrollment-status">YouTube 크리에이터</span>
    <h1>채널에 맞는 협업을 시작하세요</h1>
    <p className="enrollment-description">카카오로 가입과 로그인을 한 번에.<br />이어서 YouTube 채널과 협업 조건을 등록합니다.</p>
    <KakaoLogin csrf={csrf} configured={configured} business={false} />
    <p className="field-hint">이미 가입했다면 같은 카카오 계정으로 계속해 주세요.</p>
  </EnrollmentLayout>;
}
