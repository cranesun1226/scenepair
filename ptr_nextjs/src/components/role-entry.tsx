import { KakaoLogin } from "./kakao-login";

const CREATOR_STEPS = ["YouTube 채널을 연결합니다", "원하는 조건을 등록합니다", "채널에 맞는 광고 제안을 받습니다"];
const BUSINESS_STEPS = ["기업 정보로 상담을 신청합니다", "운영진 확인 후 콘솔이 열립니다", "예산과 조건으로 매칭 요청을 접수합니다"];

export function RoleEntry({ business = false, csrf, configured }: { business?: boolean; csrf: string; configured: boolean }) {
  const headingId = business ? "role-entry-business-title" : "role-entry-creator-title";
  return <section className={`role-entry ${business ? "role-entry--business" : "role-entry--creator"}`} aria-labelledby={headingId}>
    <div className="role-entry-message">
      <h1 id={headingId}>{business ? "브랜드에 맞는 협업을 시작하세요" : "채널에 맞는 협업을 시작하세요"}</h1>
      <p className="role-entry-description">{business ? "크리에이터 탐색부터 조건 협의까지 한곳에서." : "광고 제안과 진행 중인 협업을 한곳에서."}</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">이렇게 진행됩니다</h2>
      <ol className="role-entry-steps">{(business ? BUSINESS_STEPS : CREATOR_STEPS).map(step => <li key={step}>{step}</li>)}</ol>
      <KakaoLogin csrf={csrf} configured={configured} business={business} />
    </div></div>
  </section>;
}
