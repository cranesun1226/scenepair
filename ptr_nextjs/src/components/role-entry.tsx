import { KakaoLogin } from "./kakao-login";

const CREATOR_STEPS = ["YouTube 채널을 연결합니다", "원하는 조건을 등록합니다", "채널에 맞는 광고 제안을 받습니다"];

export function RoleEntry({ csrf, configured }: { csrf: string; configured: boolean }) {
  return <section className="role-entry role-entry--creator" aria-labelledby="role-entry-creator-title">
    <div className="role-entry-message">
      <h1 id="role-entry-creator-title">채널에 맞는 협업을 시작하세요</h1>
      <p className="role-entry-description">광고 제안과 진행 중인 협업을 한곳에서.</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">이렇게 진행됩니다</h2>
      <ol className="role-entry-steps">{CREATOR_STEPS.map(step => <li key={step}>{step}</li>)}</ol>
      <KakaoLogin csrf={csrf} configured={configured} business={false} />
    </div></div>
  </section>;
}
