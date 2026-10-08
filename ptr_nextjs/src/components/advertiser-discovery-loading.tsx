"use client";
import { useContext } from "react";
import { ConsoleLoadingContext } from "./console-loading-context";
import { Select } from "./ui";
import { LoadingCount } from "./loading-state";

/** 청크·API 로딩 모두 최종 탐색의 프레임과 반응형 행을 사용한다. */
export function AdvertiserPlaceholderRows() {
  return Array.from({ length: 4 }, (_, index) => (
    <div className="discovery-row company-row advertiser-skeleton" aria-hidden="true" key={index}>
      <span className="discovery-avatar company advertiser-placeholder" />
      <div className="advertiser-info">
        <span className="advertiser-placeholder advertiser-placeholder-name" />
        <span className="advertiser-placeholder advertiser-placeholder-description" />
      </div>
      <div className="advertiser-media">
        <span className="advertiser-thumb advertiser-placeholder" />
      </div>
      <span className="advertiser-status" />
      <div className="discovery-actions">
        <span className="advertiser-placeholder advertiser-placeholder-button" />
      </div>
    </div>
  ));
}

export function AdvertiserDiscoveryLoading() {
  const { proposalChannelPicker } = useContext(ConsoleLoadingContext);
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
              {proposalChannelPicker ? (
                <Select
                  label="제안 채널"
                  hideLabel
                  inlineLabel="제안 채널"
                  value=""
                  options={[]}
                  onChange={() => {}}
                  disabled
                  placeholder=""
                />
              ) : null}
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
