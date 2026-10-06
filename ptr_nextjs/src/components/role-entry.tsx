import { KakaoLogin } from "./kakao-login";
import { EnrollmentLayout } from "./enrollment-layout";

export function RoleEntry({
  mainHomeUrl,
  csrf,
  configured,
  unified = false,
}: {
  mainHomeUrl: string;
  csrf: string;
  configured: boolean;
  unified?: boolean;
}) {
  return (
    <EnrollmentLayout role="creator" step={0}>
      <span className="enrollment-status">인플루언서</span>
      <h1>채널에 맞는 협업을 시작하세요</h1>
      <p className="enrollment-description">
        홈에서 카카오 또는 이메일로 시작하세요.
        <br />
        채널을 연결하고 협업 조건을 등록합니다.
      </p>
      {unified ? (
        <a className="button primary" href={mainHomeUrl}>
          로그인 · 가입하기
        </a>
      ) : (
        <KakaoLogin csrf={csrf} configured={configured} />
      )}
    </EnrollmentLayout>
  );
}
