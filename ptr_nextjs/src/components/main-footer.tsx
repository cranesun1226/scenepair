import { BusinessIdentity } from "./business-identity";
export function MainFooter() {
  return <footer className="site-footer">
    <span>© {new Date().getFullYear()} Porturun</span>
    <nav aria-label="서비스 안내"><a href="/privacy">개인정보처리방침</a><a href="/terms">이용약관</a><a href="/pricing">상품·환불 안내</a></nav>
    <BusinessIdentity />
  </footer>;
}
