"use client";
import { useDiscoverySummary, useDiscoverySummaryParams } from "./discovery-summary-provider";
import { number } from "@/lib/creator-api";

import { ConsolePageHeader } from "./console-page-header";
import { ContextPanel } from "./chat-detail-panel";
import { DiscoveryPagination } from "./discovery-shared";
import { Placeholder } from "./loading-state";
import { ADVERTISER_SORTS, advertiserPageSize } from "@/lib/advertiser-params";
import { LoadingCount } from "./loading-state";

export function AdvertiserPlaceholderRows({
  count = advertiserPageSize(),
  reserve = false,
}: {
  count?: number;
  reserve?: boolean;
}) {
  return Array.from({ length: count }, (_, index) => (
    <div
      className={`discovery-row company-row ${reserve ? "advertiser-space-slot" : "advertiser-skeleton"}`}
      aria-hidden="true"
      inert
      key={index}
    >
      <div className="advertiser-info">
        <h3 className="advertiser-name">
          <Placeholder />
        </h3>
        <ul className="keyword-chips">
          <li>
            <Placeholder />
          </li>
          <li>
            <Placeholder />
          </li>
        </ul>
      </div>
      <dl className="advertiser-card-metrics">
        <div>
          <dt>PPL 영상</dt>
          <dd>
            <LoadingCount />
          </dd>
        </div>
        <div>
          <dt>최근 확인</dt>
          <dd>
            <LoadingCount />
          </dd>
        </div>
      </dl>
    </div>
  ));
}

export function AdvertiserOverviewPlaceholders({
  count = 5,
  reserve = false,
}: {
  count?: number;
  reserve?: boolean;
}) {
  return Array.from({ length: count }, (_, index) => (
    <div
      className={`advertiser-overview-item${reserve ? " advertiser-overview-space-slot" : ""}`}
      aria-hidden="true"
      key={index}
    >
      <span>
        <strong>
          <Placeholder />
        </strong>
        <small>
          <Placeholder />
        </small>
      </span>
      <span>→</span>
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
      <ConsolePageHeader
        title="광고주 탐색"
        description="내 콘텐츠와 어울리는 광고주를 찾아보세요."
      />
      <div className="discovery-panel-layout">
        <div className="discovery-panel-results">
          <div className="discovery-toolbar" aria-hidden="true" inert>
            <div className="market-keyword-search">
              <label className="filter-keyword">
                <span className="sr-only">기업 검색</span>
                <input disabled placeholder="브랜드·제품·키워드 검색" />
              </label>
              <button className="button quiet" type="button" disabled>
                검색
              </button>
            </div>
            <div className="advertiser-sort-options">
              {ADVERTISER_SORTS.map((option) => (
                <button
                  type="button"
                  key={option.value}
                  disabled
                  aria-pressed={option.value === "ppl"}
                >
                  {option.label}
                </button>
              ))}
            </div>
          </div>
          <div className="discovery-list advertiser-list-loading">
            <AdvertiserPlaceholderRows />
          </div>
          <DiscoveryPagination
            page={1}
            pageSize={advertiserPageSize()}
            total={0}
            loading
            onPage={() => {}}
          />
        </div>
      </div>
      <ContextPanel title="광고주 둘러보기" open={false} onClose={() => {}}>
        <AdvertiserOverviewLoading />
      </ContextPanel>
    </section>
  );
}

export function AdvertiserOverviewLoading() {
  const summary = useDiscoverySummary();
  const filtered = !!useDiscoverySummaryParams().get("q");
  return (
    <div className="advertiser-overview">
      <h3>내 콘텐츠와 맞는 광고주</h3>
      <p className="small-muted">관심 있는 광고주를 선택해 홍보 제품과 영상 이력을 살펴보세요.</p>
      <strong>
        {summary && !filtered ? (
          `${number(summary.directory_advertisers)}곳의 광고주`
        ) : (
          <LoadingCount />
        )}
      </strong>
      <h3>현재 목록의 광고주</h3>
      <AdvertiserOverviewPlaceholders />
    </div>
  );
}
