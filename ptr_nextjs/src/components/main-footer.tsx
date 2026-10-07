import { BusinessContact, BusinessIdentity } from "./business-identity";
export function MainFooter({
  serviceLink,
}: { serviceLink?: { href: string; label: string } } = {}) {
  return (
    <footer className="site-footer">
      <div className="site-footer-company">
        <strong className="site-footer-heading">Porturun</strong>
        <BusinessIdentity contact={false} />
      </div>
      <nav aria-label="서비스 안내">
        <strong className="site-footer-heading">서비스 안내</strong>
        <div className="site-footer-links">
          <a href="/privacy">개인정보처리방침</a>
          <a href="/terms">이용약관</a>
          <a href="/pricing">상품·환불 안내</a>
          {serviceLink ? <a href={serviceLink.href}>{serviceLink.label}</a> : null}
        </div>
      </nav>
      <div className="site-footer-support">
        <strong className="site-footer-heading">고객지원</strong>
        <BusinessContact label={false} />
      </div>
      <small className="site-footer-copyright">© {new Date().getFullYear()} Porturun</small>
    </footer>
  );
}
