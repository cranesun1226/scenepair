import { legalContent } from "@/lib/legal";

/** 국내 서비스의 일반적인 하단 순서: 약관 링크 → 사업자 정보 → 저작권. 값은 공개 원본(content.json)을 따른다. */
export function MainFooter({
  serviceLink,
}: { serviceLink?: { href: string; label: string } } = {}) {
  const info = legalContent.operator;
  return (
    <footer className="site-footer">
      <nav aria-label="서비스 안내" className="site-footer-links">
        <a href="/terms">이용약관</a>
        <a href="/privacy" className="site-footer-privacy">
          개인정보처리방침
        </a>
        <a href="/pricing">상품·환불 안내</a>
        {serviceLink ? <a href={serviceLink.href}>{serviceLink.label}</a> : null}
      </nav>
      <div className="site-footer-info">
        <p>
          <span>상호 {info.name}</span>
          <span>대표 {info.representative}</span>
          <span>사업자등록번호 {info.registration_number}</span>
          {info.commerce_number ? (
            <span>
              통신판매업 신고 {info.commerce_number}{" "}
              {info.commerce_lookup_url ? (
                <a href={info.commerce_lookup_url} target="_blank" rel="noreferrer">
                  사업자정보 확인
                </a>
              ) : null}
            </span>
          ) : null}
        </p>
        <p>
          <span>주소 {info.address}</span>
          {info.hosting_provider ? <span>호스팅 {info.hosting_provider}</span> : null}
        </p>
        <p>
          <span>
            고객센터 <a href={`tel:${info.phone}`}>{info.phone}</a>
          </span>
          <span>
            이메일 <a href={`mailto:${info.email}`}>{info.email}</a>
          </span>
          <span>개인정보보호책임자 {info.privacy_officer}</span>
        </p>
      </div>
      <small className="site-footer-copyright">
        © {new Date().getFullYear()} Porturun. All rights reserved.
      </small>
    </footer>
  );
}
