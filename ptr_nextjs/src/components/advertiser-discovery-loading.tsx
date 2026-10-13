"use client";
import { Select } from "./ui";
import { LoadingCount } from "./loading-state";

export function AdvertiserPlaceholderRows() {
  return Array.from({ length: 4 }, (_, index) => (
    <div className="discovery-row company-row advertiser-skeleton" aria-hidden="true" key={index}>
      <span className="discovery-avatar advertiser-placeholder" />
      <div className="advertiser-info">
        <span className="advertiser-placeholder advertiser-placeholder-name" />
        <span className="advertiser-placeholder advertiser-placeholder-description" />
      </div>
      <div className="discovery-actions">
        <span className="advertiser-placeholder advertiser-placeholder-button" />
      </div>
    </div>
  ));
}

export function AdvertiserDiscoveryLoading() {
  return (
    <section
      className="creator-market discovery advertiser-discovery"
      aria-label="탐색"
      aria-busy="true"
    >
      <div className="section-header advertiser-heading">
        <h2>광고주 탐색</h2>
        <p className="discovery-count">
          <span role="status" className="sr-only">
            탐색을 불러오고 있습니다…
          </span>
          <LoadingCount />
        </p>
      </div>
      <p className="small-muted advertiser-intro">내 콘텐츠와 어울리는 광고주를 찾아보세요.</p>
      <div className="discovery-panel-layout">
        <div className="discovery-panel-results">
          <div className="discovery-toolbar" aria-hidden="true" inert>
            <div className="market-keyword-search">
              <label className="filter-keyword">
                <span className="sr-only">기업 검색</span>
                <input disabled placeholder="브랜드·제품 검색" />
              </label>
              <button className="button quiet" type="button" disabled>
                검색
              </button>
            </div>
            <div className="advertiser-filters">
              <Select
                label="정렬"
                hideLabel
                inlineLabel="정렬"
                value="ppl"
                options={[{ value: "ppl", label: "최근 PPL 확인순" }]}
                onChange={() => {}}
                disabled
              />
              <div className="advertiser-contact-filter">
                <label className="consent">
                  <input className="check" type="checkbox" disabled />
                  <span>진행 중 제외</span>
                </label>
              </div>
            </div>
          </div>
          <div className="discovery-list advertiser-list-loading">
            <AdvertiserPlaceholderRows />
          </div>
        </div>
      </div>
    </section>
  );
}
