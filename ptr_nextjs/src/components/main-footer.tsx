import { BusinessContact, BusinessIdentity } from "./business-identity";
export function MainFooter() {
  return <footer className="site-footer">
    <div className="site-footer-company"><strong className="site-footer-heading">Porturun</strong><BusinessIdentity contact={false} /><small className="site-footer-copyright">© {new Date().getFullYear()} Porturun</small></div>
    <nav aria-label="서비스 안내"><strong className="site-footer-heading">서비스 안내</strong><a href="/privacy">개인정보처리방침</a><a href="/terms">이용약관</a><a href="/pricing">상품·환불 안내</a></nav>
    <div className="site-footer-support"><strong className="site-footer-heading">문의</strong><BusinessContact /></div>
  </footer>;
}
