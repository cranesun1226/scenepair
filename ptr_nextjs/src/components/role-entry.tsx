import { KakaoLogin } from "./kakao-login";
import { EnrollmentLayout } from "./enrollment-layout";

export function RoleEntry({ csrf, configured }: { csrf: string; configured: boolean }) {
  return (
    <EnrollmentLayout role="creator" step={0}>
      <span className="enrollment-status">인플루언서</span>
      <h1>채널에 맞는 협업을 시작하세요</h1>
      <p className="enrollment-description">
        카카오 계정으로 시작하세요.
        <br />
        채널을 연결하고 협업 조건을 등록합니다.
      </p>
      <KakaoLogin csrf={csrf} configured={configured} business={false} />
    </EnrollmentLayout>
  );
}
