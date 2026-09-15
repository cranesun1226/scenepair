import Image from "next/image";
import symbol from "../../public/brand/symbol-color.png";
import { KakaoLogin } from "./kakao-login";

export function RoleEntry({ business = false, csrf, configured }: { business?: boolean; csrf: string; configured: boolean }) {
  return <section className={`role-entry ${business ? "role-entry--business" : "role-entry--creator"}`}>
    <Image src={symbol} alt="포투런" className="entry-symbol" sizes="88px" priority />
    <h1>{business ? <>예산과 타겟에 맞는<br />인플루언서를 연결해드립니다.</> : <>내 채널에 맞는<br />광고주를 연결해드립니다.</>}</h1>
    <p className="role-entry-description">{business ? "일일이 연락하지 말고, 원하는 조건만 알려주세요." : "광고 제안부터 조건 협의까지, 포투런에서."}</p>
    <KakaoLogin csrf={csrf} configured={configured} business={business} />
    <p className="small-muted">파일럿 플랫폼 이용료 무료{business ? " · 인플루언서 광고 보수 별도" : ""}</p>
  </section>;
}
