import { legalContent } from "@/lib/legal";

export function BusinessIdentity() {
  const info = legalContent.operator;
  return <div className="business-identity small-muted"><span>{info.name} · 대표 {info.representative} · 사업자등록번호 {info.registration_number}</span><span>{info.address}</span><span className="business-identity-contact">고객지원 <a href={`tel:${info.phone}`}>{info.phone}</a> · <a href={`mailto:${info.email}`}>{info.email}</a></span>{info.commerce_number ? <span>통신판매업 신고 {info.commerce_number} · <a href={info.commerce_lookup_url} target="_blank" rel="noreferrer">사업자정보 확인</a></span> : null}{info.hosting_provider ? <span>호스팅 {info.hosting_provider}</span> : null}</div>;
}
