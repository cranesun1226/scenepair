"use client";

import { VideoReviewLoading } from "./video-review-loading";

import {
  ChannelPeriodSummary,
  ChannelSyncStatus,
  CHANNEL_PERIODS,
  CHART_METRICS,
} from "./channel-report-ui";
import { ConsolePageHeader } from "@/components/console-page-header";

import { PPL_TYPES } from "@/lib/matching-options";
import { number } from "@/lib/creator-api";
import type { Report } from "@/lib/creator-api";
import { ChannelMetrics } from "./channel-summary-metrics";
import { PplPriceRows } from "./fee-exact";
import { advertiserPageSize } from "@/lib/advertiser-params";
import { HomeTitle, HomeVideoPlaceholders } from "./home-loading-parts";
import { HomeVideoFilters } from "./home-video-filters";
import { readHomeVideoFilters } from "@/lib/home-video-params";
import { HomeCategoryFilters } from "./home-category-filters";
import { HomeMarketAnalysis } from "./home-market-analysis";
import { useDiscoverySummary, useDiscoverySummaryParams } from "./discovery-summary-provider";
import { ContextPanel } from "./chat-detail-panel";
import { AdvertiserDiscoveryLoading } from "./advertiser-discovery-loading";
import { DisclosureCaret, InfoTip, SectionHeader, Select, Segmented, Tabs, Modal } from "./ui";
import { useThreadId } from "./use-url-tab";
import { DiscoveryFilterLoading } from "./discovery-filter-loading";
import { VideoListScope, VideoResultCount } from "./video-list-scope";
import { ReportDisclosure } from "./report-disclosure";
import { ChatInboxPanel } from "./chat-inbox-panel";
import { ChatDirectTabs } from "./chat-direct-tabs";
import { ChatIcon } from "./chat-icon";
import { ChatComposer } from "./chat-composer";
import { IdentityAvatar } from "./identity-avatar";
import {
  LoadingState as Skeleton,
  LoadingCount,
  Placeholder,
  PlaceholderLines as SkeletonLines,
} from "./loading-state";

export function CreatorPlaceholderRows({ credits = false }: { credits?: boolean }) {
  return Array.from({ length: 4 }, (_, index) => (
    <div className="discovery-row creator-skeleton" aria-hidden="true" key={index}>
      <div className="discovery-row-main">
        {credits ? (
          <label className="credit-row-select">
            <input className="check" type="checkbox" disabled />
          </label>
        ) : null}
        <div className="discovery-identity">
          <Placeholder className="discovery-avatar" />
          <div className="discovery-name">
            <Placeholder className="skeleton-title" />
            <Placeholder />
          </div>
        </div>
        <p className="discovery-description">
          <Placeholder />
        </p>
      </div>
      <div className="discovery-price">
        <Placeholder className="skeleton-short" />
        <Placeholder className="skeleton-title" />
        <Placeholder className="skeleton-short" />
      </div>
      <div className="discovery-metric">
        <Placeholder className="skeleton-short" />
        <Placeholder className="skeleton-short" />
      </div>
      <div className="discovery-actions">
        <Placeholder className="skeleton-button" />
        <Placeholder className="skeleton-button" />
      </div>
    </div>
  ));
}

export function CreditSelectionToolsLoading() {
  return (
    <div className="credit-selection-tools console-skeleton" aria-hidden="true" inert>
      <span>
        잔액 <Placeholder className="skeleton-short skeleton-inline" />
      </span>
      <a aria-disabled="true">충전·내역</a>
      {[
        "현재 페이지 선택",
        <>
          선택 <LoadingCount />개 해제
        </>,
        "상위 10개",
        "상위 100개",
        "검색 결과 전체",
      ].map((label, index) => (
        <button className="button quiet" disabled key={index}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function CreatorDiscoveryLoading() {
  return (
    <Skeleton label="탐색을 불러오고 있습니다…">
      <section className="creator-market discovery">
        <SectionHeader title="인플루언서 탐색" />
        <div className="discovery-panel-layout">
          <div className="discovery-panel-results">
            <div className="discovery-toolbar">
              <div className="market-keyword-search">
                <label className="filter-keyword">
                  <input disabled placeholder="채널명 검색" />
                </label>
                <button className="button quiet" disabled>
                  검색
                </button>
              </div>
              <Select
                label="정렬"
                hideLabel
                value="cpv_asc"
                options={[{ value: "cpv_asc", label: "CPV 낮은 순" }]}
                onChange={() => {}}
                disabled
              />
              <button
                className="button quiet filter-toggle context-panel-trigger context-mobile-only"
                disabled
              >
                <span className="disclosure-label">필터</span>
                <DisclosureCaret />
              </button>
            </div>
            <CreditSelectionToolsLoading />
            <div className="discovery-heading-tools">
              <div className="discovery-types">
                {["전체", ...PPL_TYPES.map((type) => type.label)].map((label) => (
                  <button className="chip" disabled key={label}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="discovery-list-heading">
              <p className="discovery-count">
                채널 <LoadingCount />개
              </p>
              <span className="metric-definition">
                CPV <InfoTip label="CPV 정의">확정가 ÷ 최근 공개 영상 평균 조회수.</InfoTip>
              </span>
            </div>
            <div className="discovery-list">
              <CreatorPlaceholderRows credits />
            </div>
          </div>
          <DiscoveryFilterLoading creator />
        </div>
      </section>
    </Skeleton>
  );
}

export function ChatBoardLoading({ selected = 0 }: { selected?: number }) {
  const titles = ["진행 전", "진행 중", "완료·종료"];
  return (
    <Skeleton label="채팅 목록을 불러오고 있습니다…">
      <div className="chat-overview-mobile-stages">
        {titles.map((title) => (
          <button disabled key={title}>
            {title} <LoadingCount />
          </button>
        ))}
      </div>
      <div className="chat-overview-board">
        {titles.map((title, index) => (
          <section
            className={`chat-overview-column${index === selected ? " mobile-selected" : ""}`}
            key={title}
          >
            <h2>
              {title} <LoadingCount />
            </h2>
            <div className="chat-overview-column-body">
              {[0, 1].map((key) => (
                <div className="chat-overview-placeholder" key={key}>
                  <div className="chat-overview-placeholder-main">
                    <div className="chat-overview-card-top">
                      <Placeholder className="skeleton-chat-avatar" />
                      <Placeholder className="skeleton-title" />
                    </div>
                    <div className="chat-overview-card-partner">
                      <Placeholder />
                    </div>
                    <div className="chat-overview-card-meta">
                      <Placeholder className="skeleton-short" />
                    </div>
                    <Placeholder />
                  </div>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>
    </Skeleton>
  );
}

/** Keep the pending rows aligned with the compact collaboration queue. */
export function ChatTaskRowsLoading() {
  return [0, 1, 2].map((key) => (
    <div
      className="chat-overview-card chat-direct-task chat-task-placeholder"
      key={key}
      aria-hidden="true"
      inert
    >
      <div className="chat-overview-card-main">
        <Placeholder className="identity-avatar skeleton-avatar" />
        <span className="chat-direct-task-copy">
          <Placeholder className="skeleton-title" />
          <span className="chat-direct-subtitle">
            <Placeholder className="skeleton-short" />
          </span>
        </span>
        <span className="chat-direct-task-action">
          <Placeholder className="skeleton-short" />
          <small>
            <Placeholder className="skeleton-short" />
          </small>
        </span>
        <span className="chat-direct-open">
          <Placeholder />
        </span>
      </div>
    </div>
  ));
}

export function ChatMainLoading() {
  const thread = useThreadId();
  return thread ? <ChatRoomLoading /> : <ChatOverviewLoading />;
}

export function CreatorChatMainLoading() {
  const thread = useThreadId();
  return thread ? <ChatRoomLoading /> : <ChatOverviewLoading creator />;
}

export function ChatOverviewLoading({ creator = false }: { creator?: boolean } = {}) {
  return (
    <section
      className="chat-overview chat-task-home chat-direct-home"
      aria-label={creator ? "인플루언서 채팅" : "광고주 채팅"}
    >
      <ChatInboxPanel />
      <ChatDirectTabs />
      <div className="chat-overview-board" aria-busy="true">
        <span className="sr-only" role="status">
          협업 업무를 불러오고 있습니다…
        </span>
        <ChatTaskRowsLoading />
      </div>
    </section>
  );
}

export function ChatSidebarRowsLoading() {
  return (
    <Skeleton label="채팅 목록을 불러오고 있습니다…">
      <div className="chat-sidebar-skeleton">
        {[0, 1, 2, 3].map((index) => (
          <div className="workspace-room-row chat-direct-row" key={index} aria-hidden="true" inert>
            <div className="workspace-room-item">
              <Placeholder className="identity-avatar skeleton-avatar" />
              <div className="workspace-room-copy">
                <Placeholder className="skeleton-title" />
                <Placeholder className="skeleton-short" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </Skeleton>
  );
}

export function ChatSidebarLoading() {
  return (
    <section className="chat-panel chat-direct-list">
      <h2 className="chat-direct-list-title">
        최근 대화{" "}
        <span>
          <LoadingCount />
        </span>
      </h2>
      <div className="chat-search">
        <ChatIcon name="search" />
        <input type="search" disabled placeholder="상대·협업 찾기" />
      </div>
      <ChatSidebarRowsLoading />
    </section>
  );
}

export function CollaborationSettingsLoading({ embedded = false }: { embedded?: boolean } = {}) {
  return (
    <Skeleton label="협업 설정을 불러오고 있습니다…">
      <section className={embedded ? undefined : "creator-matching"}>
        <SectionHeader
          title="협업 설정"
          description="제공할 유형을 선택하고 확정가를 입력하세요."
        />
        <div className="collaboration-editor">
          <div className="matching-form">
            <PplPriceRows
              value={Object.fromEntries(PPL_TYPES.map((type) => [type.value, ""]))}
              onChange={() => {}}
              disabled
              reservePriceSpace
              loading
            />
            <div className="form-actions">
              <button className="button primary" disabled>
                변경사항 저장
              </button>
            </div>
          </div>
        </div>
      </section>
    </Skeleton>
  );
}

export function ChannelReportsLoading({
  audience = false,
  summary,
}: {
  audience?: boolean;
  summary?: Report;
}) {
  return (
    <Skeleton label="분석 데이터를 불러오고 있습니다…">
      {audience ? (
        <>
          <dl className="audience-summary">
            {["주요 연령", "주요 성별", "주요 국가"].map((label) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <Placeholder />
                </dd>
              </div>
            ))}
          </dl>
          <ChannelPeriodSummary loading audience />
          <div className="audience-report-grid">
            <section className="report-section">
              <SectionHeader title="시청자 연령·성별" description="YouTube 로그인 시청자 기준" />
              <div className="audience-composition">
                {["연령", "성별"].map((title) => (
                  <div key={title}>
                    <h3>{title}</h3>
                    {[0, 1, 2].map((key) => (
                      <div className="audience-composition-row" key={key}>
                        <Placeholder />
                        <Placeholder />
                        <Placeholder className="skeleton-short" />
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </section>
            <section className="report-section">
              <SectionHeader title="국가별 조회수" description="조회 발생 국가 기준" />
              <PlaceholderTable headings={["국가", "조회수"]} />
            </section>
          </div>
          <ReportDisclosure title="기기별 조회수">
            <section className="report-section">
              <SectionHeader title="기기별 조회수" description="시청에 사용한 기기" />
              <PlaceholderTable headings={["기기", "조회수"]} />
            </section>
          </ReportDisclosure>
        </>
      ) : (
        <>
          <ChannelPeriodSummary report={summary} loading={!summary} />
          {summary ? (
            <ChannelMetrics report={summary} />
          ) : (
            <div className="metric-grid">
              {["조회수", "총 시청시간", "평균 시청시간", "순증 구독자"].map((label) => (
                <div className="metric" key={label}>
                  <span>{label}</span>
                  <strong>
                    <Placeholder className="skeleton-number" />
                  </strong>
                  <span className="metric-comparison">
                    <Placeholder />
                  </span>
                </div>
              ))}
            </div>
          )}
          <div className="performance-main-grid">
            <section className="report-section daily-chart-section">
              <SectionHeader title="일별 추이" description="차트에서 날짜별 수치를 확인하세요." />
              <Segmented
                label="추이 지표"
                value="views"
                onChange={() => {}}
                options={CHART_METRICS}
                disabled
              />
              <p className="chart-readout">
                <Placeholder />
              </p>
              <Placeholder className="trend-chart skeleton-chart" />
            </section>
            <section className="report-section top-videos-section">
              <SectionHeader
                title="이 기간 상위 영상"
                description="조회수 상위 5개"
                actions={
                  <button className="button quiet" disabled>
                    공개 영상 목록
                  </button>
                }
              />
              <ul className="top-videos-list">
                {[0].map((key) => (
                  <li key={key}>
                    <Placeholder className="video-thumbnail" />
                    <div>
                      <Placeholder className="skeleton-title" />
                      <span className="top-video-meta">
                        <Placeholder />
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          </div>
          <ReportDisclosure title="시청과 반응">
            <section className="report-section response-section">
              <SectionHeader
                title="시청과 반응"
                description="유효 조회수: 첫 프레임을 넘겨 시청했거나 직접 재생한 횟수"
              />
              <dl className="secondary-metrics">
                {["유효 조회수", "평균 시청 비율", "좋아요", "댓글", "공유"].map((label) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>
                      <Placeholder />
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          </ReportDisclosure>
          <ReportDisclosure title="콘텐츠 유형·유입 경로">
            <div className="performance-breakdown-grid">
              {["콘텐츠 유형별 성과", "유입 경로별 조회수"].map((title) => (
                <section className="report-section" key={title}>
                  <SectionHeader
                    title={title}
                    description={
                      title === "콘텐츠 유형별 성과"
                        ? "영상 유형별 조회수와 유효 조회수"
                        : "시청자가 영상을 발견한 경로"
                    }
                  />
                  <PlaceholderTable
                    headings={
                      title === "콘텐츠 유형별 성과"
                        ? ["콘텐츠", "조회수", "유효 조회수"]
                        : ["유입 경로", "조회수"]
                    }
                  />
                </section>
              ))}
            </div>
          </ReportDisclosure>
        </>
      )}
    </Skeleton>
  );
}

function PlaceholderTable({ headings }: { headings: string[] }) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {headings.map((label) => (
              <th key={label}>{label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[0, 1].map((key) => (
            <tr key={key}>
              {headings.map((label) => (
                <td key={label}>
                  <Placeholder />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function VideoPlaceholderRows() {
  const identity = (
    <span className="video-identity">
      <Placeholder className="video-thumbnail" />
      <Placeholder className="skeleton-title" />
    </span>
  );
  return (
    <div className="console-skeleton video-skeleton-list" aria-hidden="true" inert>
      <div className="video-desktop-table table-scroll">
        <table>
          <thead>
            <tr>
              {["영상", "게시일·길이", "누적 조회수", "좋아요", "댓글"].map((label) => (
                <th key={label}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {[0, 1, 2].map((key) => (
              <tr key={key}>
                <td>{identity}</td>
                {[0, 1, 2, 3].map((cell) => (
                  <td key={cell}>
                    <Placeholder className="skeleton-short" />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="video-mobile-list">
        {[0, 1, 2].map((key) => (
          <li key={key}>
            {identity}
            <div className="video-mobile-meta">
              <Placeholder className="skeleton-short" />
              <Placeholder />
              <Placeholder />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ChatHeaderToolsLoading() {
  return (
    <div className="chat-record-tools" aria-hidden="true" inert>
      <button className="button quiet" disabled>
        <ChatIcon name="search" />
        <span>대화 검색</span>
      </button>
      <button className="button quiet" disabled>
        <ChatIcon name="file" />
        <span>자료</span>
      </button>
    </div>
  );
}

export function ChatRoomLoading({
  header = true,
  name,
  avatar,
}: {
  header?: boolean;
  name?: string;
  avatar?: string | null;
} = {}) {
  return (
    <div className="chat-room-skeleton chat-room">
      {header ? (
        <div className="chat-main-header" aria-hidden="true" inert>
          <button className="button quiet chat-overview-return" disabled>
            <ChatIcon name="back" />
            <span>목록</span>
          </button>
          <div className="workspace-room-header">
            {name ? (
              <IdentityAvatar name={name} src={avatar} />
            ) : (
              <Placeholder className="identity-avatar skeleton-avatar" />
            )}
            <span className="workspace-room-identity">
              <strong>{name || <Placeholder className="skeleton-title" />}</strong>
            </span>
            <button className="button quiet chat-info-button context-mobile-only" disabled>
              <ChatIcon name="info" />
              <span>협업 관리</span>
            </button>
          </div>
          <ChatHeaderToolsLoading />
        </div>
      ) : null}
      <Skeleton label="채팅방을 불러오고 있습니다…" className="chat-conversation-loading">
        <div className="room-messages">
          {[0, 1, 2].map((key) => (
            <div className="chat-entry" key={key}>
              {key === 0 ? (
                <p className="chat-date">
                  <Placeholder className="skeleton-short" />
                </p>
              ) : null}
              <div className={`room-bubble${key === 1 ? " mine" : ""}`}>
                {key !== 1 ? (
                  <small className="room-side">
                    <Placeholder className="skeleton-short" />
                  </small>
                ) : null}
                <p>
                  <Placeholder className="skeleton-message-line" />
                </p>
                <div className="chat-message-meta">
                  <span className="chat-reply-button">
                    <Placeholder className="skeleton-short" />
                  </span>
                  <small className="room-time">
                    <Placeholder className="skeleton-short" />
                  </small>
                </div>
              </div>
            </div>
          ))}
        </div>
        <ChatComposer
          text=""
          onTextChange={() => {}}
          onSend={() => {}}
          open
          pending
          sending={false}
          onClearError={() => {}}
          onAttach={() => {}}
        />
      </Skeleton>
    </div>
  );
}

export function SessionContextLoading() {
  return (
    <>
      <label className="session-context-select" aria-hidden="true">
        협업 정보
        <select disabled tabIndex={-1}>
          <option> </option>
        </select>
      </label>
      <OfferContextLoading />
    </>
  );
}

export function ChatSessionLoading({
  name,
  avatar,
}: { name?: string; avatar?: string | null } = {}) {
  return (
    <div className="workspace-main">
      <ChatRoomLoading name={name} avatar={avatar} />
      <ContextPanel
        title="협업 관리"
        open={false}
        onClose={() => {}}
        autosave
        className="chat-detail-panel--workspace"
      >
        <SessionContextLoading />
      </ContextPanel>
    </div>
  );
}

export function OfferContextLoading() {
  return (
    <Skeleton label="협업 관리 정보를 불러오고 있습니다…">
      <div className="management-context">
        <Tabs
          label="협업 정보"
          value="summary"
          items={[
            { key: "summary", label: "진행" },
            { key: "terms", label: "조건" },
            { key: "schedule", label: "일정" },
          ]}
          onChange={() => {}}
        />
        <div className="workspace-context-section">
          <div className="collaboration-phase">
            <span className="workspace-next-caption">현재 단계</span>
            <strong>
              <Placeholder className="skeleton-short" />
            </strong>
            <dl className="chat-fee-summary">
              <div>
                <dt>합의 보수</dt>
                <dd>
                  <Placeholder className="skeleton-short" />
                </dd>
              </div>
            </dl>
          </div>
        </div>
        <div className="workspace-next-action">
          <div>
            <strong>다음 할 일</strong>
            <small>
              <Placeholder />
            </small>
          </div>
          <button className="button primary" disabled>
            <Placeholder className="skeleton-short" />
          </button>
        </div>
        <section className="management-section">
          <h3>협업 자료</h3>
          {[0, 1].map((key) => (
            <button className="chat-context-resource" disabled key={key}>
              <strong>
                <Placeholder className="skeleton-title" />
              </strong>
              <small>
                <Placeholder className="skeleton-short" />
              </small>
            </button>
          ))}
          <button className="button quiet management-records-link" disabled>
            전체 기록 보기
          </button>
        </section>
      </div>
    </Skeleton>
  );
}

export function PublicVideosLoading() {
  return (
    <Skeleton label="공개 영상을 불러오고 있습니다…">
      <section className="report-section public-videos">
        <SectionHeader
          title="공개 영상 목록"
          actions={
            <button className="button quiet" disabled>
              ← 성과
            </button>
          }
        />
        <VideoListScope loading />
        <div className="video-list-controls">
          <label>
            목록 내 제목 검색
            <input disabled placeholder="수집한 영상에서 검색" />
          </label>
          <label>
            정렬
            <select disabled>
              <option>최신순</option>
            </select>
          </label>
        </div>
        <VideoResultCount loading />
        <VideoPlaceholderRows />
      </section>
    </Skeleton>
  );
}

export function SettingsLoading() {
  return (
    <Skeleton label="설정 정보를 불러오고 있습니다…">
      <div className="settings-groups">
        <SectionHeader title="설정" />
        <section className="settings-group">
          <h3>계정</h3>
          <div>
            <Placeholder className="skeleton-title" />
            <p className="small-muted">
              <Placeholder />
            </p>
          </div>
        </section>
        <section className="settings-group">
          <h3>알림</h3>
          <div className="switch-field">
            <Placeholder className="skeleton-switch" />
            <SkeletonLines />
          </div>
        </section>
        <div className="legal-account">
          <strong>약관·이용 분석</strong>
          <SkeletonLines count={4} />
        </div>
        <section className="settings-group">
          <h3>계정 관리</h3>
          <div>
            <div className="form-actions">
              <button className="button quiet" disabled>
                로그아웃
              </button>
              <button className="button danger" disabled>
                회원 탈퇴
              </button>
            </div>
            <p className="legal-notice">
              <Placeholder />
            </p>
          </div>
        </section>
      </div>
    </Skeleton>
  );
}

export function CreditWalletContentLoading() {
  return (
    <Skeleton label="잔액과 크레딧 내역을 불러오고 있습니다…">
      <div className="credit-balance">
        <p>
          사용 가능{" "}
          <strong>
            <Placeholder className="skeleton-number" />
          </strong>
        </p>
        <button className="button primary" disabled>
          충전
        </button>
      </div>
      <p className="small-muted">
        <Placeholder />
      </p>
      {["충전·환불", "크레딧 내역"].map((title) => (
        <section key={title}>
          <h3>{title}</h3>
          <ul className="credit-history">
            {[0, 1].map((key) => (
              <li key={key}>
                <SkeletonLines count={2} />
                <Placeholder className="skeleton-short" />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Skeleton>
  );
}

export function CreditWalletLoading() {
  return (
    <section className="credit-wallet">
      <SectionHeader
        title="크레딧"
        description="1크레딧 1,000원 · 부가세 포함 · 크레딧 유효기간 없음"
      />
      <CreditWalletContentLoading />
    </section>
  );
}

export function ChannelDetailLoading() {
  return (
    <Skeleton label="채널 정보를 불러오고 있습니다…">
      <div className="discovery-channel-detail">
        <p className="small-muted">
          <Placeholder />
        </p>
        <section>
          <h4>최근 공개 영상</h4>
          <ul className="discovery-videos">
            {[0, 1, 2].map((key) => (
              <li key={key}>
                <Placeholder className="skeleton-title" />
                <Placeholder className="skeleton-short" />
              </li>
            ))}
          </ul>
        </section>
      </div>
    </Skeleton>
  );
}

export function ChannelManagementLoading() {
  return (
    <Skeleton label="채널 관리 정보를 불러오고 있습니다…">
      <section className="channel-manage-panel">
        <div className="channel-manage-primary">
          <div className="channel-identity">
            <Placeholder className="identity-avatar skeleton-avatar" />
            <SkeletonLines count={2} />
          </div>
          <dl>
            {["채널 전체 누적 조회수", "공개 통계"].map((label) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>
                  <Placeholder />
                </dd>
              </div>
            ))}
          </dl>
          <Placeholder className="skeleton-button" />
        </div>
        <div className="channel-manage-add">
          <Placeholder className="skeleton-button" />
        </div>
      </section>
    </Skeleton>
  );
}

export function HomeLoading() {
  const summary = useDiscoverySummary();
  const params = useDiscoverySummaryParams();
  const videoFilters = readHomeVideoFilters(params);
  const topic = params.get("home_topic");
  const count =
    params.get("home_q") || videoFilters.days !== "all"
      ? undefined
      : topic
        ? summary?.categories.find((row) => `category:${row.id}` === topic)?.videos
        : summary?.market.videos;
  const noop = () => {};
  return (
    <section className="creator-home" aria-label="홈" aria-busy="true">
      <span className="sr-only" role="status">
        홈을 불러오고 있습니다…
      </span>
      <HomeTitle onMarket={noop} disabled />
      <form className="home-search" aria-hidden="true" inert>
        <label className="filter-keyword">
          <input disabled placeholder="광고주, 제품, 채널로 찾아보기" />
        </label>
        <button className="button quiet" type="button" disabled>
          검색
        </button>
      </form>
      <div inert>
        <HomeCategoryFilters
          loading
          error=""
          onRetry={noop}
          topic=""
          query=""
          onSelect={noop}
          onPrefetch={noop}
        />
      </div>
      <div className="home-mobile-analysis">
        <button className="button quiet" type="button" disabled>
          광고주 분석 보기
        </button>
      </div>
      <section className="home-section">
        <HomeVideoFilters
          ordering={videoFilters.ordering}
          days={videoFilters.days}
          onChange={noop}
          disabled
        />
        <div className="home-section-head">
          <h3>{videoFilters.ordering === "views" ? "조회수 높은 PPL 영상" : "최근 PPL 영상"}</h3>
          <span className="home-feed-status">
            {count !== undefined ? `${number(count)}편` : <LoadingCount />}
          </span>
        </div>
        <HomeVideoPlaceholders count={advertiserPageSize()} />
      </section>
      <ContextPanel title="광고주 분석" open={false} onClose={noop}>
        <HomeAnalysisLoading />
      </ContextPanel>
    </section>
  );
}

export function ConsolePanelLoading({
  side,
  tab,
  sub = "overview",
  period = 28,
  onCloseManage,
}: {
  side: "creator" | "business";
  tab: string;
  sub?: string;
  channelCount?: number;
  period?: number;
  onCloseManage?: () => void;
}) {
  if (tab === "workspace" || tab === "requests")
    return side === "creator" ? <CreatorChatMainLoading /> : <ChatMainLoading />;
  if (tab === "home") return <HomeLoading />;
  if (tab === "review") return <VideoReviewLoading />;
  if (tab === "market") return <AdvertiserDiscoveryLoading />;
  if (tab === "creators") return <CreatorDiscoveryLoading />;
  if (tab === "settings") return <SettingsLoading />;
  if (tab === "credits") return <CreditWalletLoading />;
  if (side === "creator")
    return (
      <Skeleton label="채널 정보를 불러오고 있습니다…">
        <div className="creator-channel-view">
          <ConsolePageHeader
            title="채널"
            description="내 채널의 성과와 시청자를 확인하고 협업 조건을 관리하세요."
          />
          <section className="channel-summary">
            <div>
              <div className="channel-identity">
                <Placeholder className="identity-avatar skeleton-avatar" />
                <h2>
                  <Placeholder className="skeleton-title" />
                </h2>
              </div>
              <p className="channel-meta">
                <Placeholder />
              </p>
            </div>
            <div className="channel-header-actions">
              <button className="button quiet" disabled>
                채널 관리
              </button>
            </div>
          </section>
          <div className="channel-navigation">
            <Select
              inlineLabel="채널"
              value=""
              options={[]}
              onChange={() => {}}
              disabled
              placeholder="채널 불러오는 중"
            />
            <fieldset className="channel-menu-loading" disabled>
              <Tabs
                label="채널 메뉴"
                value={sub === "videos" || sub === "manage" ? "overview" : sub || "overview"}
                onChange={() => {}}
                items={[
                  { key: "overview", label: "성과" },
                  { key: "audience", label: "시청자" },
                  { key: "profile", label: "협업 설정" },
                ]}
              />
            </fieldset>
          </div>
          {sub === "profile" ? (
            <CollaborationSettingsLoading />
          ) : sub === "manage" ? (
            <Modal
              title="채널 관리"
              variant="sheet"
              onClose={onCloseManage || (() => {})}
              busy={!onCloseManage}
            >
              <ChannelManagementLoading />
            </Modal>
          ) : sub === "videos" ? (
            <PublicVideosLoading />
          ) : (
            <>
              <div className="dashboard-toolbar">
                <div className="dashboard-controls">
                  <Segmented
                    label="분석 기간"
                    value={period}
                    onChange={() => {}}
                    disabled
                    options={CHANNEL_PERIODS}
                  />
                </div>
                <ChannelSyncStatus pending />
              </div>
              <ChannelReportsLoading audience={sub === "audience"} />
            </>
          )}
        </div>
      </Skeleton>
    );
  return (
    <Skeleton label="광고주 정보를 불러오고 있습니다…">
      <div className="business-channel-view">
        <section className="channel-summary business-summary">
          <div className="identity-summary">
            <Placeholder className="identity-avatar company skeleton-avatar" />
            <div>
              <h2>
                <Placeholder className="skeleton-title" />
              </h2>
              <p className="channel-meta">
                <Placeholder className="skeleton-short" />
              </p>
            </div>
          </div>
          <Placeholder className="skeleton-button" />
        </section>
        <div className="settings-groups">
          <section className="report-section settings">
            <SectionHeader
              title="기본 정보"
              actions={
                <button className="button quiet" disabled>
                  정보 수정
                </button>
              }
            />
            <p className="small-muted business-verification-note">
              승인은 거래 이행이나 지급 능력을 보증하지 않습니다.
            </p>
            <dl className="detail-list company-info-summary">
              {[
                "기업 소개",
                "주요 사업·제품",
                "광고주명",
                "공개 사이트",
                "담당자",
                "전화번호",
                "이메일",
              ].map((label) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    <Placeholder />
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        </div>
      </div>
    </Skeleton>
  );
}

export function HomeAnalysisLoading() {
  const summary = useDiscoverySummary();
  const noop = () => {};
  return (
    <HomeMarketAnalysis
      csrf=""
      idPrefix="shell-loading"
      loading
      error=""
      onRetry={noop}
      onSelect={noop}
      onTopic={noop}
      activeTopic=""
      categories={summary?.categories}
      topicsLoading={!summary}
      topicsError=""
      onRetryTopics={noop}
    />
  );
}
