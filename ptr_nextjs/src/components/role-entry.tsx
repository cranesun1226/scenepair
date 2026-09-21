import { KakaoLogin } from "./kakao-login";

const CREATOR_STEPS = ["YouTube 채널을 연결합니다", "원하는 조건을 등록합니다", "채널에 맞는 광고 제안을 받습니다"];
const BUSINESS_STEPS = ["기업 정보로 상담을 신청합니다", "운영진 확인 후 콘솔이 열립니다", "예산과 조건으로 매칭 요청을 접수합니다"];

export function RoleEntry({ business = false, csrf, configured }: { business?: boolean; csrf: string; configured: boolean }) {
  const headingId = business ? "role-entry-business-title" : "role-entry-creator-title";
  return <section className={`role-entry ${business ? "role-entry--business" : "role-entry--creator"}`} aria-labelledby={headingId}>
    <div className="role-entry-message">
      <h1 id={headingId}><span>{business ? "예산과 타겟에 맞는" : "채널과 몸값에 맞는"}</span><span><span className="role-entry-highlight">{business ? "인플루언서를" : "광고주를"}</span></span><span>연결해드립니다.</span></h1>
      <p className="role-entry-description">{business ? "일일이 연락하지 말고, 원하는 조건만 알려주세요." : "광고 제안부터 조건 협의까지, 포투런에서."}</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">이렇게 진행됩니다</h2>
      <ol className="role-entry-steps">{(business ? BUSINESS_STEPS : CREATOR_STEPS).map(step => <li key={step}>{step}</li>)}</ol>
      <KakaoLogin csrf={csrf} configured={configured} business={business} />
    </div></div>
  </section>;
}
