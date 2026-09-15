import { KakaoLogin } from "./kakao-login";

export function RoleEntry({ business = false, csrf, configured }: { business?: boolean; csrf: string; configured: boolean }) {
  return <section className={`role-entry ${business ? "role-entry--business" : "role-entry--creator"}`}>
    <div className="role-entry-message">
      <h1><span>{business ? "예산과 타겟에 맞는" : "채널과 몸값에 맞는"}</span><span><span className="role-entry-highlight">{business ? "인플루언서를" : "광고주를"}</span></span><span>연결해드립니다.</span></h1>
      <p className="role-entry-description">{business ? "일일이 연락하지 말고, 원하는 조건만 알려주세요." : "광고 제안부터 조건 협의까지, 포투런에서."}</p>
    </div>
    <div className="role-entry-login"><KakaoLogin csrf={csrf} configured={configured} business={business} /></div>
  </section>;
}
