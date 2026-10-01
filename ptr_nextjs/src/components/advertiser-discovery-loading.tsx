import { LoadingCount } from "./loading-state";
import { InfoTip, Select } from "./ui";
import { AdvertiserDirectoryNotice } from "./unlinked-company-notice";

/** 청크·API 로딩 모두 최종 탐색의 프레임과 반응형 행을 사용한다. */
export function AdvertiserPlaceholderRows() {
  return Array.from({ length: 4 }, (_, index) => <div className="discovery-row company-row advertiser-skeleton" aria-hidden="true" key={index}>
    <div className="discovery-row-main"><span className="discovery-avatar company advertiser-placeholder" /><span className="discovery-name"><span className="advertiser-placeholder advertiser-placeholder-name" /></span><span className="discovery-description advertiser-placeholder advertiser-placeholder-description" /></div>
    <div className="advertiser-links"><span className="advertiser-placeholder advertiser-placeholder-link" /><span className="advertiser-placeholder advertiser-placeholder-link" /></div>
    <div className="discovery-actions"><span className="advertiser-placeholder advertiser-placeholder-button" /></div>
  </div>);
}

export function AdvertiserDiscoveryLoading() {
  return <section className="creator-market discovery advertiser-discovery" aria-label="탐색" aria-busy="true">
    <div className="section-header advertiser-heading"><h2>광고주 탐색</h2><p className="discovery-count"><span role="status" className="sr-only">탐색을 불러오고 있습니다…</span><LoadingCount /></p></div>
    <AdvertiserDirectoryNotice />
    <div className="discovery-toolbar" aria-hidden="true" inert>
      <div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">기업 검색</span><input disabled placeholder="기업명·사업·제품 검색" /></label><button className="button quiet" type="button" disabled>검색</button></div>
      <div className="advertiser-contact-filter"><label className="consent"><input className="check" type="checkbox" disabled /><span>진행 중 제외</span></label><InfoTip label="진행 중 제외 안내">내 계정의 모든 채널에서 문의·제안·협업이 진행 중인 기업을 숨깁니다.</InfoTip></div>
      <Select label="제안 채널" hideLabel inlineLabel="제안 채널" value="" options={[]} onChange={() => {}} disabled placeholder="" />
    </div>
    <div className="discovery-list advertiser-list-loading"><AdvertiserPlaceholderRows /></div>
  </section>;
}
