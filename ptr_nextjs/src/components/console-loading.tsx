"use client";

import type { ReactNode } from "react";
import { PPL_TYPES } from "@/lib/matching-options";
import { PplPriceRows } from "./fee-exact";
import { AdvertiserDiscoveryLoading } from "./advertiser-discovery-loading";
import { DisclosureCaret, InfoTip, SectionHeader, Select } from "./ui";
import { ChatIcon } from "./chat-icon";

function Placeholder({ className = "" }: { className?: string }) {
  return <span className={`skeleton-block ${className}`.trim()} />;
}

/** 최종 컴포넌트의 구조를 재사용하고, 로딩 중 컨트롤은 탐색·입력에서 제외한다. */
function Skeleton({ label, children }: { label: string; children: ReactNode }) {
  return <><span className="sr-only" role="status">{label}</span><div className="console-skeleton" aria-hidden="true" inert>{children}</div></>;
}

export function CreatorPlaceholderRows() {
  return Array.from({ length: 4 }, (_, index) => <div className="discovery-row creator-skeleton" aria-hidden="true" key={index}>
    <div className="discovery-row-main"><div className="discovery-identity"><Placeholder className="discovery-avatar" /><div className="discovery-name"><Placeholder className="skeleton-title" /><Placeholder /></div></div><p className="discovery-description"><Placeholder /></p></div>
    <div className="discovery-price"><Placeholder className="skeleton-short" /><Placeholder className="skeleton-title" /><Placeholder className="skeleton-short" /></div>
    <div className="discovery-metric"><Placeholder className="skeleton-short" /><Placeholder className="skeleton-short" /></div>
    <div className="discovery-actions"><Placeholder className="skeleton-button" /><Placeholder className="skeleton-button" /></div>
  </div>);
}

export function CreatorDiscoveryLoading() {
  return <Skeleton label="탐색을 불러오고 있습니다…"><section className="creator-market discovery">
    <SectionHeader title="인플루언서 탐색" />
    <div className="discovery-toolbar"><div className="market-keyword-search"><label className="filter-keyword"><input disabled placeholder="채널명 검색" /></label><button className="button quiet" disabled>검색</button></div><Select label="정렬" hideLabel value="updated" options={[{ value: "updated", label: "최신 조건 순" }]} onChange={() => {}} disabled /><button className="button quiet filter-toggle" disabled><span className="disclosure-label">필터</span><DisclosureCaret /></button></div>
    <div className="discovery-heading-tools"><div className="discovery-types">{["전체", ...PPL_TYPES.map(type => type.label)].map(label => <button className="chip" disabled key={label}>{label}</button>)}</div></div>
    <div className="discovery-list-heading"><p className="discovery-count">PPL —개</p><span className="metric-definition">참고 CPV <InfoTip label="참고 CPV 정의">확정가 ÷ 최근 공개 영상 평균 조회수.</InfoTip></span></div>
    <div className="discovery-list"><CreatorPlaceholderRows /></div>
  </section></Skeleton>;
}

export function ChatOverviewLoading() {
  return <Skeleton label="채팅 목록을 불러오고 있습니다…"><section className="chat-overview">
    <SectionHeader title="협업 현황" />
    <div className="chat-overview-toolbar"><div className="chat-overview-tools"><label className="chat-overview-search"><ChatIcon name="search" /><input type="search" disabled placeholder="기업·채널명 검색" /></label><button className="chat-overview-filter" disabled>내 할 일</button><button className="chat-overview-filter" disabled>읽지 않음</button></div></div>
    <div className="chat-overview-mobile-stages">{["협업 진행 중", "대화 시작 전", "지난 대화"].map(title => <button disabled key={title}>{title} <span>—</span></button>)}</div>
    <div className="chat-overview-board">{["협업 진행 중", "대화 시작 전", "지난 대화"].map((title, index) => <section className={`chat-overview-column${index === 0 ? " mobile-selected" : ""}`} key={title}><h2>{title} <span>—</span></h2><div className="chat-overview-column-body">{[0, 1].map(key => <div className="chat-overview-placeholder" key={key}><div className="chat-overview-placeholder-main"><Placeholder className="skeleton-title" /><Placeholder /><Placeholder className="skeleton-short" /><Placeholder /></div></div>)}</div></section>)}</div>
  </section></Skeleton>;
}

export function CollaborationSettingsLoading() {
  return <Skeleton label="협업 설정을 불러오고 있습니다…"><section className="creator-matching"><SectionHeader title="협업 설정" description="제공할 유형을 선택하고 확정가를 입력하세요." /><div className="collaboration-editor"><div className="matching-form"><PplPriceRows value={Object.fromEntries(PPL_TYPES.map(type => [type.value, ""]))} onChange={() => {}} disabled /><div className="form-actions"><button className="button primary" disabled>변경사항 저장</button></div></div></div></section></Skeleton>;
}

export function ChannelReportsLoading({ audience = false }: { audience?: boolean }) {
  return <Skeleton label="분석 데이터를 불러오고 있습니다…">{audience ? <><dl className="audience-summary">{["주요 연령", "주요 성별", "주요 국가"].map(label => <div key={label}><dt>{label}</dt><dd><Placeholder /></dd></div>)}</dl><div className="audience-report-grid">{["시청자 연령·성별", "국가별 조회수"].map(title => <section className="report-section" key={title}><SectionHeader title={title} /><SkeletonLines /></section>)}</div></> : <><div className="metric-grid">{["조회수", "총 시청시간", "평균 시청시간", "순증 구독자"].map(label => <div className="metric" key={label}><span>{label}</span><Placeholder className="skeleton-number" /></div>)}</div><div className="performance-main-grid"><section className="report-section"><SectionHeader title="일별 추이" description="차트에서 날짜별 수치를 확인하세요." /><Placeholder className="skeleton-chart" /></section><section className="report-section top-videos-section"><SectionHeader title="이 기간 상위 영상" /><SkeletonLines /></section></div></>}</Skeleton>;
}

function SkeletonLines() {
  return <div className="skeleton-lines">{[0, 1, 2, 3].map(key => <Placeholder key={key} />)}</div>;
}

export function VideoPlaceholderRows() {
  const identity = <span className="video-identity"><Placeholder className="video-thumbnail" /><Placeholder className="skeleton-title" /></span>;
  return <div className="console-skeleton video-skeleton-list" aria-hidden="true" inert>
    <div className="video-desktop-table table-scroll"><table><thead><tr>{["영상", "게시일·길이", "누적 조회수", "좋아요", "댓글"].map(label => <th key={label}>{label}</th>)}</tr></thead><tbody>{[0, 1, 2].map(key => <tr key={key}><td>{identity}</td>{[0, 1, 2, 3].map(cell => <td key={cell}><Placeholder className="skeleton-short" /></td>)}</tr>)}</tbody></table></div>
    <ul className="video-mobile-list">{[0, 1, 2].map(key => <li key={key}>{identity}<div className="video-mobile-meta"><Placeholder className="skeleton-short" /><Placeholder /><Placeholder /></div></li>)}</ul>
  </div>;
}

export function ChatRoomLoading() {
  return <div className="chat-room-skeleton"><Skeleton label="채팅방을 불러오고 있습니다…"><div className="skeleton-messages">{[0, 1, 2].map(key => <Placeholder key={key} className={`skeleton-bubble${key === 1 ? " mine" : ""}`} />)}</div><Placeholder className="skeleton-composer" /></Skeleton></div>;
}

export function ConsolePanelLoading({ side, tab, sub = "overview" }: { side: "creator" | "business"; tab: string; sub?: string }) {
  if (tab === "workspace" || tab === "requests") return <ChatOverviewLoading />;
  if (tab === "market") return <AdvertiserDiscoveryLoading />;
  if (tab === "creators") return <CreatorDiscoveryLoading />;
  if (tab === "settings") return <Skeleton label="설정 정보를 불러오고 있습니다…"><div className="settings-groups"><SectionHeader title="설정" />{["계정", "알림", "계정 관리"].map(title => <section className="settings-group" key={title}><h3>{title}</h3><SkeletonLines /></section>)}</div></Skeleton>;
  if (side === "creator") return <Skeleton label="채널 정보를 불러오고 있습니다…"><div className="creator-channel-view">
    <section className="channel-summary"><div><div className="channel-identity"><Placeholder className="identity-avatar skeleton-avatar" /><h2><Placeholder className="skeleton-title" /></h2></div><p className="channel-meta"><Placeholder /></p></div><div className="channel-header-actions"><button className="button quiet" disabled>채널 관리</button></div></section>
    <div className="channel-navigation"><div className="tabs">{["성과", "시청자", "협업 설정"].map(label => <button disabled key={label}>{label}</button>)}</div></div>
    {sub === "profile" ? <CollaborationSettingsLoading /> : sub === "videos" ? <section className="report-section public-videos"><SectionHeader title="공개 영상 목록" /><VideoPlaceholderRows /></section> : <ChannelReportsLoading audience={sub === "audience"} />}
  </div></Skeleton>;
  return <Skeleton label="광고주 정보를 불러오고 있습니다…"><div className="business-channel-view"><section className="channel-summary business-summary"><div className="identity-summary"><Placeholder className="identity-avatar company skeleton-avatar" /><div><h2><Placeholder className="skeleton-title" /></h2><p className="channel-meta"><Placeholder className="skeleton-short" /></p></div></div><Placeholder className="skeleton-button" /></section><div className="settings-groups"><section className="report-section settings"><SectionHeader title="기본 정보" actions={<button className="button quiet" disabled>정보 수정</button>} /><dl className="detail-list">{["광고주명", "공개 사이트", "담당자", "전화번호", "이메일"].map(label => <div key={label}><dt>{label}</dt><dd><Placeholder /></dd></div>)}</dl></section></div></div></Skeleton>;
}
