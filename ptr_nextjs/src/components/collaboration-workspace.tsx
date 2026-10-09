"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { type Channel } from "@/lib/creator-api";
import {
  matchingApi,
  type DiscoveryTarget,
  type NextAction,
  type Offer,
  type Room,
} from "@/lib/matching-api";
import { feeRangeLabel } from "@/lib/matching-options";
import { timeAgo, type ChatSectionKey } from "@/lib/thread-format";
import type { CollabRoomActions, RoomDraft } from "./collab-room";
const OfferContextPanel = dynamic(
  () => import("./offer-context-panel").then((m) => m.OfferContextPanel),
  { loading: OfferContextLoading },
);
const CollabRoom = dynamic(() => import("./collab-room").then((m) => m.CollabRoom), {
  loading: ChatRoomLoading,
});
import type { RoomItem } from "@/lib/chat-summary";
import { useWorkspaceView, type ChatWorkspace, type WorkspaceGroup } from "./use-chat-workspace";
export { useChatWorkspace } from "./use-chat-workspace";
import { SectionHeader } from "./ui";
import { IdentityAvatar } from "./identity-avatar";
import { guardNavigation } from "./use-unsaved-changes";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import {
  ChatRoomLoading,
  ChatBoardLoading,
  ChatSidebarRowsLoading,
  OfferContextLoading,
} from "./console-loading";
import { ContextPanel } from "./chat-detail-panel";
import { ChatIcon } from "./chat-icon";
import { ChatMenu } from "./chat-menu";
import { usePanelPerformance } from "./use-panel-performance";
import { THREAD_EVENT, notifyThreadChange, useThreadId } from "./use-url-tab";

const InquiryChat = dynamic(() => import("./inquiry-chat").then((module) => module.InquiryChat), {
  loading: ChatRoomLoading,
});

type Side = "business" | "creator";
const ACTORS: Record<string, string> = {
  business: "광고주",
  creator: "인플루언서",
  operator: "포투런",
  none: "완료",
};
function NextActionCard({
  action,
  side,
  onOpen,
  disabled,
}: {
  action: NextAction;
  side: Side;
  onOpen: () => void;
  disabled?: boolean;
}) {
  const mine = action.actor === side;
  return (
    <div className={`workspace-next-action${mine ? " mine" : ""}`}>
      <div>
        <span className="workspace-next-caption">
          {action.actor === "none" ? "협업 기록" : mine ? "다음 할 일" : "진행 대기"}
        </span>
        {mine ? null : <strong>{action.label}</strong>}
        <small>
          {action.actor === "none"
            ? "종료된 협업의 기록을 확인할 수 있어요"
            : ACTORS[action.actor] + " 담당"}
          {action.due_at
            ? " · " +
              new Date(action.due_at).toLocaleDateString("ko-KR", { month: "long", day: "numeric" })
            : ""}
        </small>
      </div>
      {mine ? (
        <button
          type="button"
          className="button primary"
          disabled={disabled}
          onClick={(event) => {
            event.currentTarget.focus({ preventScroll: true });
            onOpen();
          }}
        >
          {action.key === "submit_work" ? "제출물 선택" : action.label}
        </button>
      ) : null}
    </div>
  );
}

/** 패널 행. 본문 버튼과 핀 버튼을 형제로 둬 중첩 버튼을 피한다. */
function RoomRow({
  item,
  selected,
  pinned,
  onOpen,
  onTogglePin,
}: {
  item: RoomItem;
  selected: boolean;
  pinned: boolean;
  onOpen: (item: RoomItem) => void;
  onTogglePin: (id: string) => void;
}) {
  return (
    <div className={`workspace-room-row${selected ? " selected" : ""}`}>
      <button
        type="button"
        className="workspace-room-item"
        data-thread-id={item.id}
        aria-current={selected || undefined}
        aria-label={`${item.subtitle} · ${item.title} 대화 열기`}
        onClick={() => onOpen(item)}
      >
        <IdentityAvatar
          variant="compact"
          src={item.image}
          name={item.title}
          company={item.company}
        />
        <span className="workspace-room-copy">
          <strong className="workspace-room-title">{item.subtitle}</strong>
          <span className="workspace-room-partner">
            <span>{item.title}</span>
            <time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time>
          </span>
          <small className="workspace-room-preview">{item.lastText}</small>
          <span className="workspace-room-detail">
            <span className="workspace-room-stage">
              {item.section === "history" ? item.result || "종료" : SECTION_TITLES[item.section]}
            </span>
            {item.dDayLabel ? (
              <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>
                {item.dDayLabel}
              </span>
            ) : null}
            {item.mine ? (
              <span className="workspace-room-action" title={item.action.label}>
                내 할 일
              </span>
            ) : null}
            {item.unread ? (
              <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>
                {item.unread > 9 ? "9+" : item.unread}
              </b>
            ) : null}
          </span>
        </span>
      </button>
      <button
        type="button"
        className="chat-pin"
        aria-pressed={pinned}
        aria-label={pinned ? `고정 해제: ${item.title}` : `고정하기: ${item.title}`}
        onClick={() => onTogglePin(item.id)}
      >
        <PinIcon />
      </button>
    </div>
  );
}

function PinIcon() {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M9 4h6l1 7 3 3v2H5v-2l3-3Z" />
      <path d="M12 16v5" />
    </svg>
  );
}

/** 접힘형 섹션의 화살표. */
function ChevronIcon() {
  return (
    <svg
      className="fold-chevron"
      width="12"
      height="12"
      viewBox="0 0 12 12"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m3 4.5 3 3 3-3" />
    </svg>
  );
}

/** 버튼식 접힘 섹션. 네이티브 details 마커의 엔진별 편차를 피한다. */
function RoomSection({
  title,
  items,
  count = items.length,
  hasMore = false,
  loading = false,
  currentId,
  limit,
  open,
  emptyText,
  separator = false,
  history = false,
  pinnedIds,
  onOpen,
  onTogglePin,
  onToggle,
  onMore,
}: {
  title: string;
  items: RoomItem[];
  count?: number;
  hasMore?: boolean;
  loading?: boolean;
  currentId: string;
  limit: number;
  open: boolean;
  emptyText?: string;
  separator?: boolean;
  history?: boolean;
  pinnedIds: string[];
  onOpen: (item: RoomItem) => void;
  onTogglePin: (id: string) => void;
  onToggle: () => void;
  onMore: () => void;
}) {
  if (!count && !emptyText) return null;
  const visible = items.slice(0, limit);
  return (
    <div
      className={`workspace-section${separator ? " workspace-section-separated" : ""}${history ? " workspace-history" : ""}`}
    >
      {count ? (
        <button
          type="button"
          className="workspace-section-title workspace-fold-toggle"
          aria-expanded={open}
          onClick={onToggle}
        >
          {title}
          <span className="workspace-section-count">{count}</span>
          <ChevronIcon />
        </button>
      ) : (
        <h3 className="workspace-section-title">{title}</h3>
      )}
      {count ? (
        open ? (
          <>
            {loading && !items.length ? <p role="status">대화를 불러오고 있습니다…</p> : null}
            {visible.map((item) => (
              <RoomRow
                key={item.id}
                item={item}
                selected={currentId === item.id}
                pinned={pinnedIds.includes(item.id)}
                onOpen={onOpen}
                onTogglePin={onTogglePin}
              />
            ))}
            {visible.length < items.length || hasMore ? (
              <button type="button" disabled={loading} className="button quiet" onClick={onMore}>
                더 보기 ({visible.length}/{count})
              </button>
            ) : null}
          </>
        ) : null
      ) : (
        <p className="workspace-list-empty">{emptyText}</p>
      )}
    </div>
  );
}

function OfferRoomHeader({
  offer,
  side,
  stage,
  contextOpen,
  onToggleContext,
}: {
  offer: Offer;
  side: Side;
  stage: string;
  contextOpen: boolean;
  onToggleContext: () => void;
}) {
  const name = side === "business" ? offer.channel_title : offer.company_name;
  const href =
    side === "business"
      ? youtubeChannelUrl(offer.channel_youtube_id)
      : safeExternalUrl(offer.company_website);
  return (
    <div className="workspace-room-header">
      <IdentityAvatar
        src={side === "business" ? offer.channel_thumbnail : offer.company_logo_url}
        name={name}
        company={side === "creator"}
      />
      <span className="workspace-room-identity">
        <strong>
          {href ? (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {name} ↗
            </a>
          ) : (
            name
          )}
        </strong>
        <small>
          {side === "creator" ? `${offer.channel_title} · ` : ""}
          {offer.ppl_type_label || "협업 제안"} · {stage}
        </small>
      </span>
      <button
        type="button"
        className="button quiet chat-info-button context-panel-trigger context-mobile-only"
        aria-label="협업 관리"
        aria-expanded={contextOpen}
        onClick={(event) => {
          event.currentTarget.focus({ preventScroll: true });
          onToggleContext();
        }}
      >
        <ChatIcon name="info" />
        <span>협업 관리</span>
      </button>
    </div>
  );
}

export { useThreadId } from "./use-url-tab";

const SECTION_TITLES: Record<ChatSectionKey, string> = {
  active: "진행 중",
  before: "진행 전",
  history: "완료·종료",
};
const PINNED_TITLE = "고정됨";
const SECTION_PAGE_SIZE = 20;
const BOARD_SECTIONS: ChatSectionKey[] = ["before", "active", "history"];

function useInteractive() {
  const [interactive, setInteractive] = useState(false);
  useEffect(() => {
    setInteractive(true);
  }, []);
  return interactive;
}

export function ChatPanelList({
  workspace,
  currentId,
  onOpenThread,
}: {
  workspace: ChatWorkspace;
  currentId: string;
  onOpenThread: (id: string) => void;
}) {
  const interactive = useInteractive();
  const [query, setQuery] = useState("");
  const [limits, setLimits] = useState<Record<string, number>>({
    pinned: SECTION_PAGE_SIZE,
    active: SECTION_PAGE_SIZE,
    before: SECTION_PAGE_SIZE,
    history: SECTION_PAGE_SIZE,
  });
  const { pinnedIds, pinError, togglePin } = workspace;
  const searchRef = useRef<HTMLInputElement>(null);
  /** Escape 판정용 검색어. 신뢰할 수 있는 Escape는 DOM 값을 먼저 비우므로 상태 대신 본다. */
  const queryRef = useRef("");
  const normalized = query.trim().toLowerCase();
  const view = useWorkspaceView(workspace, "sidebar", normalized);
  const sections = {
    pinned: view.groups.pinned?.items || [],
    active: view.groups.active?.items || [],
    before: view.groups.before?.items || [],
    history: view.groups.history?.items || [],
  };
  const total = Object.values(view.counts).reduce((sum, count) => sum + count, 0);
  const [fold, setFold] = useState<Record<string, boolean>>({
    pinned: true,
    active: true,
    before: true,
    history: false,
  });

  function toggleFold(section: string) {
    if (!fold[section] && !view.groups[section as WorkspaceGroup])
      void workspace.load("sidebar", section as WorkspaceGroup).catch(() => {});
    setFold((previous) => ({ ...previous, [section]: !previous[section] }));
  }

  useEffect(() => {
    function onEscapeCapture(event: KeyboardEvent) {
      // 검색어 삭제가 드로어 닫기보다 우선이다. 같은 문서의 드로어 트랩이
      // 버블 단계에 있어 캡처에서 먼저 가로채고 쿼리도 여기서 지운다.
      if (event.key === "Escape" && event.target === searchRef.current && queryRef.current) {
        event.stopPropagation();
        queryRef.current = "";
        setQuery("");
      }
    }
    document.addEventListener("keydown", onEscapeCapture, true);
    return () => document.removeEventListener("keydown", onEscapeCapture, true);
  }, []);

  function more(section: string) {
    if (limits[section] >= sections[section as keyof typeof sections].length)
      void workspace.load("sidebar", section as WorkspaceGroup, true).catch(() => {});
    setLimits((previous) => ({
      ...previous,
      [section]: (previous[section] || SECTION_PAGE_SIZE) + SECTION_PAGE_SIZE,
    }));
  }
  // 딥링크 등으로 제한 밖 방이 선택되면 해당 섹션을 펼쳐 선택을 보이게 한다.
  useEffect(() => {
    if (!currentId) return;
    for (const [section, rows] of Object.entries(sections)) {
      const index = rows.findIndex((item) => item.id === currentId);
      if (index < 0) continue;
      if (index >= (limits[section] || SECTION_PAGE_SIZE)) {
        setLimits((previous) => ({ ...previous, [section]: index + 1 }));
      }
      setFold((previous) => (previous[section] ? previous : { ...previous, [section]: true }));
    }
  }, [currentId, sections, limits]);
  const open = (item: RoomItem) => onOpenThread(item.id);
  const searching = normalized !== "";
  return (
    <section className="chat-panel ph-no-capture" aria-label="채팅 목록">
      <div className="chat-search">
        <ChatIcon name="search" />
        <input
          disabled={!interactive}
          ref={searchRef}
          type="search"
          role="searchbox"
          aria-label="채팅 검색"
          aria-keyshortcuts="Control+k Meta+k"
          placeholder="채팅 검색"
          autoComplete="off"
          value={query}
          onChange={(event) => {
            queryRef.current = event.target.value;
            setQuery(event.target.value);
          }}
        />
      </div>
      {pinError ? (
        <p className="workspace-list-error" role="alert">
          {pinError}
        </p>
      ) : null}
      {view.error ? (
        <p role="alert">
          {view.error}{" "}
          <button
            className="inline-action"
            onClick={() => void workspace.load("sidebar").catch(() => {})}
          >
            다시 불러오기
          </button>
        </p>
      ) : null}
      {!view.ready && !view.error ? <ChatSidebarRowsLoading /> : null}
      {view.ready && total ? (
        <>
          <RoomSection
            title={PINNED_TITLE}
            items={sections.pinned}
            count={view.counts.pinned || 0}
            hasMore={!!view.groups.pinned?.next_cursor}
            loading={view.loading}
            currentId={currentId}
            limit={limits.pinned}
            open={fold.pinned || searching}
            pinnedIds={pinnedIds}
            onOpen={open}
            onTogglePin={togglePin}
            onToggle={() => toggleFold("pinned")}
            onMore={() => more("pinned")}
          />
          <RoomSection
            title={SECTION_TITLES.active}
            items={sections.active}
            count={view.counts.active || 0}
            hasMore={!!view.groups.active?.next_cursor}
            loading={view.loading}
            currentId={currentId}
            limit={limits.active}
            open={fold.active || searching}
            pinnedIds={pinnedIds}
            onOpen={open}
            onTogglePin={togglePin}
            onToggle={() => toggleFold("active")}
            onMore={() => more("active")}
          />
          <RoomSection
            title={SECTION_TITLES.before}
            items={sections.before}
            count={view.counts.before || 0}
            hasMore={!!view.groups.before?.next_cursor}
            loading={view.loading}
            currentId={currentId}
            limit={limits.before}
            open={fold.before || searching}
            separator
            pinnedIds={pinnedIds}
            onOpen={open}
            onTogglePin={togglePin}
            onToggle={() => toggleFold("before")}
            onMore={() => more("before")}
          />
          <RoomSection
            title={SECTION_TITLES.history}
            items={sections.history}
            count={view.counts.history || 0}
            hasMore={!!view.groups.history?.next_cursor}
            loading={view.loading}
            currentId={currentId}
            limit={limits.history}
            open={fold.history || searching}
            emptyText={searching ? undefined : "종료된 협업이 없습니다."}
            separator
            history
            pinnedIds={pinnedIds}
            onOpen={open}
            onTogglePin={togglePin}
            onToggle={() => toggleFold("history")}
            onMore={() => more("history")}
          />
        </>
      ) : view.ready ? (
        <p className="workspace-list-empty">
          {searching ? "검색 결과가 없습니다." : "아직 협업이 없습니다."}
        </p>
      ) : null}
    </section>
  );
}

const OVERVIEW_PAGE_SIZE = 10;

function OverviewCard({
  item,
  pinned,
  onOpen,
  onTogglePin,
}: {
  item: RoomItem;
  pinned: boolean;
  onOpen: (id: string) => void;
  onTogglePin: (id: string) => void;
}) {
  return (
    <div className="chat-overview-card">
      <button
        type="button"
        className="chat-overview-card-main"
        onClick={() => onOpen(item.id)}
        aria-label={`${item.subtitle} · ${item.title} 대화 열기`}
      >
        <span className="chat-overview-card-top">
          <IdentityAvatar
            variant="compact"
            src={item.image}
            name={item.title}
            company={item.company}
          />
          <strong>{item.subtitle}</strong>
        </span>
        <span className="chat-overview-card-partner">
          <span>
            {item.title}
            {item.offer?.source === "CREATOR_PITCHED" ? " · 역제안" : ""}
          </span>
          <time className="chat-overview-card-time" dateTime={item.lastAt || undefined}>
            {timeAgo(item.lastAt)}
          </time>
        </span>
        <span className="chat-overview-card-meta">
          <span className="chat-overview-stage">
            {item.section === "history" ? item.result || "종료" : SECTION_TITLES[item.section]}
          </span>
          {item.dDayLabel ? (
            <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>
              {item.dDayLabel}
            </span>
          ) : null}
          {item.unread ? (
            <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>
              읽지 않음 {item.unread > 99 ? "99+" : item.unread}
            </b>
          ) : null}
        </span>
        {item.mine && item.action.label ? (
          <span className="chat-overview-action">내 할 일 · {item.action.label}</span>
        ) : (
          <span className="chat-overview-preview">
            {item.lastText === item.stage ? "대화 내용을 확인해 주세요" : item.lastText}
          </span>
        )}
      </button>
      <button
        type="button"
        className="chat-pin"
        aria-pressed={pinned}
        aria-label={pinned ? `고정 해제: ${item.subtitle}` : `고정하기: ${item.subtitle}`}
        onClick={() => onTogglePin(item.id)}
      >
        <PinIcon />
      </button>
    </div>
  );
}

function ChatOverview({
  workspace,
  hidden,
  onOpenThread,
  onDiscover,
  onMarket,
  side,
}: {
  workspace: ChatWorkspace;
  hidden: boolean;
  onOpenThread: (id: string) => void;
  onNew?: () => void;
  onProfile: () => void;
  onDiscover?: () => void;
  onMarket?: () => void;
  side: Side;
}) {
  const { pinnedIds, pinError, togglePin } = workspace;
  const interactive = useInteractive();
  const [query, setQuery] = workspace.overviewControls.query;
  const [mineOnly, setMineOnly] = workspace.overviewControls.mine;
  const [unreadOnly, setUnreadOnly] = workspace.overviewControls.unread;
  const [mobileSection, setMobileSection] = workspace.overviewControls.section;
  const initialSectionChosen = useRef(false);
  const [limits, setLimits] = workspace.overviewControls.limits;
  const pinnedSet = useMemo(() => new Set(pinnedIds), [pinnedIds]);
  const view = useWorkspaceView(workspace, "overview", query.trim(), mineOnly, unreadOnly, !hidden);
  usePanelPerformance(
    side === "business" ? "advertiser" : "influencer",
    "workspace",
    view.ready && !view.loading && !view.error && !hidden,
  );
  const sections = {
    active: view.groups.active?.items || [],
    before: view.groups.before?.items || [],
    history: view.groups.history?.items || [],
  };
  useEffect(() => {
    if (!view.ready) {
      initialSectionChosen.current = false;
      return;
    }
    if (view.loading || (initialSectionChosen.current && !(query.trim() || mineOnly || unreadOnly)))
      return;
    initialSectionChosen.current = true;
    setMobileSection((current) =>
      view.counts[current] ? current : BOARD_SECTIONS.find((key) => view.counts[key]) || current,
    );
  }, [query, mineOnly, unreadOnly, view.loading, view.ready, view.counts]);
  const total = Object.values(view.counts).reduce((sum, count) => sum + count, 0);
  const filteredEmpty = !total && !!(query.trim() || mineOnly || unreadOnly);
  const discover = side === "business" ? onDiscover : onMarket;
  function more(key: ChatSectionKey) {
    if (limits[key] >= sections[key].length)
      void workspace.load("overview", key, true).catch(() => {});
    setLimits((previous) => ({ ...previous, [key]: previous[key] + OVERVIEW_PAGE_SIZE }));
  }
  return (
    <section className="chat-overview" aria-label="협업 현황" hidden={hidden}>
      <SectionHeader title="협업 현황" />
      <div className="chat-overview-toolbar">
        <div className="chat-overview-tools">
          <label className="chat-overview-search">
            <ChatIcon name="search" />
            <input
              disabled={!interactive}
              type="search"
              aria-label="협업 현황 검색"
              placeholder="기업·채널명 검색"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <button
            type="button"
            className="chat-overview-filter"
            aria-pressed={mineOnly}
            onClick={() => setMineOnly((value) => !value)}
          >
            내 할 일
          </button>
          <button
            type="button"
            className="chat-overview-filter"
            aria-pressed={unreadOnly}
            onClick={() => setUnreadOnly((value) => !value)}
          >
            읽지 않음
          </button>
        </div>
      </div>
      {view.ready && view.loading ? (
        <span className="sr-only" role="status">
          협업 현황을 새로 불러오고 있습니다…
        </span>
      ) : null}
      {pinError ? (
        <p role="alert" className="workspace-list-error">
          {pinError}
        </p>
      ) : null}
      {view.error ? (
        <p role="alert">
          {view.error}{" "}
          <button
            className="inline-action"
            onClick={() => void workspace.load("overview").catch(() => {})}
          >
            다시 불러오기
          </button>
        </p>
      ) : null}
      {!view.ready && !view.error ? (
        <ChatBoardLoading selected={BOARD_SECTIONS.indexOf(mobileSection)} />
      ) : !view.ready ? null : (
        <>
          <div className="chat-overview-mobile-stages" role="tablist" aria-label="대화 단계">
            {BOARD_SECTIONS.map((key) => (
              <button
                type="button"
                role="tab"
                key={key}
                id={`board-stage-${key}`}
                aria-controls={`board-section-${key}`}
                tabIndex={mobileSection === key ? 0 : -1}
                aria-selected={mobileSection === key}
                onClick={() => setMobileSection(key)}
                onKeyDown={(event) => {
                  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
                  event.preventDefault();
                  const index = BOARD_SECTIONS.indexOf(key);
                  const next =
                    event.key === "Home"
                      ? 0
                      : event.key === "End"
                        ? BOARD_SECTIONS.length - 1
                        : (index + (event.key === "ArrowRight" ? 1 : -1) + BOARD_SECTIONS.length) %
                          BOARD_SECTIONS.length;
                  setMobileSection(BOARD_SECTIONS[next]);
                  document.getElementById(`board-stage-${BOARD_SECTIONS[next]}`)?.focus();
                }}
              >
                {SECTION_TITLES[key]} <span>{view.counts[key] || 0}</span>
              </button>
            ))}
          </div>
          <div className="chat-overview-board" aria-busy={view.loading}>
            {BOARD_SECTIONS.map((key) => (
              <section
                key={key}
                id={`board-section-${key}`}
                className={`chat-overview-column${mobileSection === key ? " mobile-selected" : ""}`}
                aria-label={SECTION_TITLES[key]}
              >
                <h2>
                  {SECTION_TITLES[key]} <span>{view.counts[key] || 0}</span>
                </h2>
                <div className="chat-overview-column-body">
                  {sections[key].length ? (
                    sections[key]
                      .slice(0, limits[key])
                      .map((item) => (
                        <OverviewCard
                          key={item.id}
                          item={item}
                          pinned={pinnedSet.has(item.id)}
                          onOpen={onOpenThread}
                          onTogglePin={togglePin}
                        />
                      ))
                  ) : (
                    <p className="chat-overview-no-results">이 단계의 대화가 없습니다.</p>
                  )}
                </div>
                {sections[key].length > limits[key] || view.groups[key]?.next_cursor ? (
                  <button type="button" className="chat-overview-more" onClick={() => more(key)}>
                    더 보기 (
                    {Math.max(
                      0,
                      (view.counts[key] || 0) - Math.min(limits[key], sections[key].length),
                    )}
                    개 남음)
                  </button>
                ) : null}
              </section>
            ))}
          </div>
          {!total ? (
            <div className="chat-overview-empty">
              {filteredEmpty ? (
                <>
                  <p role="status">조건에 맞는 대화가 없어요.</p>
                  <button
                    className="button quiet"
                    onClick={() => {
                      setQuery("");
                      setMineOnly(false);
                      setUnreadOnly(false);
                    }}
                  >
                    검색·필터 초기화
                  </button>
                </>
              ) : (
                <>
                  <p>탐색에서 협업할 상대를 찾아 대화를 시작해 보세요.</p>
                  {discover ? (
                    <button className="button primary" onClick={discover}>
                      {side === "business" ? "인플루언서 탐색하기" : "광고주 탐색하기"}
                    </button>
                  ) : null}
                </>
              )}
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}

/** 메인 영역의 채팅방: URL ?thread가 없으면 현황 보드를 보여준다. */
export function ChatMain({
  side,
  workspace,
  channels = [],
  csrf,
  onChanged,
  onOpenThread,
  onNew,
  onProfile,
  onDiscover,
  onMarket,
  onRoomMenuChange,
}: {
  side: Side;
  workspace: ChatWorkspace;
  channels?: Channel[];
  csrf: string;
  onChanged: (thread?: string, replacedThread?: string) => Promise<void>;
  onOpenThread: (id: string) => void;
  onNew?: () => void;
  onProfile: () => void;
  onDiscover?: () => void;
  onMarket?: () => void;
  onRoomMenuChange?: (thread: string, ready: boolean) => void;
  onOpenRequest?: (id: string, action?: boolean) => void;
}) {
  const threadId = useThreadId();
  const reportRoomMenu = useCallback(
    (ready: boolean) => onRoomMenuChange?.(threadId, ready),
    [threadId, onRoomMenuChange],
  );
  const offerId = /^offer:[a-f0-9-]{36}$/i.test(threadId) ? threadId.slice(6) : "";
  const [offerDetail, setOfferDetail] = useState<Offer>();
  const [detailLoading, setDetailLoading] = useState(false);
  const selectedId = useRef(offerId);
  selectedId.current = offerId;
  const detailVersion = useRef(0);
  const loadDetail = useCallback(
    async (signal?: AbortSignal) => {
      const version = ++detailVersion.current;
      if (!offerId) return;
      const { offer } = await matchingApi<{ offer: Offer }>(
        `${side === "business" ? "business" : "matching"}/offers/${offerId}/`,
        undefined,
        undefined,
        signal,
      );
      if (!signal?.aborted && selectedId.current === offerId && detailVersion.current === version)
        setOfferDetail(offer);
    },
    [offerId, side],
  );
  useEffect(() => {
    setOfferDetail(undefined);
    setError("");
    if (!offerId) return;
    const controller = new AbortController();
    setDetailLoading(true);
    void Promise.all([loadDetail(controller.signal), workspace.refresh(`offer:${offerId}`)])
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setDetailLoading(false);
      });
    return () => controller.abort();
  }, [offerId, loadDetail, workspace.refresh]);
  useEffect(() => {
    const clear = () => {
      detailVersion.current++;
      setOfferDetail(undefined);
      drafts.current = {};
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => window.removeEventListener("porturun:access-reset", clear);
  }, []);
  useEffect(() => {
    if (offerDetail?.access?.state !== "ACTIVE" || !offerDetail.access.expires_at) return;
    const timer = setTimeout(
      () => {
        setOfferDetail((value) =>
          value
            ? {
                ...value,
                reports: {},
                access: { state: "EXPIRED", expires_at: value.access?.expires_at || null },
              }
            : value,
        );
        void loadDetail().catch(() => setOfferDetail(undefined));
      },
      Math.min(2147483647, Math.max(0, Date.parse(offerDetail.access.expires_at) - Date.now())),
    );
    return () => clearTimeout(timer);
  }, [offerDetail?.access?.state, offerDetail?.access?.expires_at, loadDetail]);
  const changed = async (thread?: string) => {
    await onChanged(thread);
    if (!thread) await loadDetail();
  };
  useEffect(() => {
    // 이전 전체 대화 링크는 같은 협업 보드로 열고 URL을 정리한다.
    const normalize = () => {
      const url = new URL(window.location.href);
      if (!url.searchParams.has("chatView")) return;
      url.searchParams.delete("chatView");
      window.history.replaceState(null, "", url);
    };
    normalize();
    window.addEventListener("popstate", normalize);
    window.addEventListener(THREAD_EVENT, normalize);
    return () => {
      window.removeEventListener("popstate", normalize);
      window.removeEventListener(THREAD_EVENT, normalize);
    };
  }, []);
  const [error, setError] = useState("");
  const [cleared, setCleared] = useState("");
  const [contextOpen, setContextOpen] = useState(false);
  function chooseContext(open: boolean) {
    setContextOpen(open);
  }
  const [contextTab, setContextTab] = useState("summary");
  const [contextRequest, setContextRequest] = useState(0);
  const roomActions = useRef<CollabRoomActions>(null);
  const [readyThread, setReadyThread] = useState("");
  const mainRef = useRef<HTMLDivElement>(null);
  const overviewScroll = workspace.overviewScroll;
  const pendingOverviewScroll = useRef<number | null>(overviewScroll.current);
  const previousThreadId = useRef(threadId);
  const workspaceRef = useRef<HTMLElement>(null);
  // 본문·첨부·재시도 키는 브라우저 영구 저장소에 남기지 않는다.
  const drafts = useRef<Record<string, RoomDraft>>({});
  useLayoutEffect(() => {
    const update = () => {
      const node = workspaceRef.current;
      if (!node) return;
      const viewport = window.visualViewport;
      const bottom = viewport ? viewport.height + viewport.offsetTop : window.innerHeight;
      node.style.setProperty(
        "--chat-available-height",
        Math.max(0, bottom - node.getBoundingClientRect().top) + "px",
      );
    };
    update();
    let frame = requestAnimationFrame(update);
    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    };
    // 반응형 안내 문구의 줄바꿈도 채팅이 사용할 수 있는 높이를 바꾼다.
    const observer = new ResizeObserver(schedule);
    const parent = workspaceRef.current?.parentElement;
    if (parent) {
      observer.observe(parent);
      for (const child of parent.children)
        if (child !== workspaceRef.current) observer.observe(child);
    }
    window.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("scroll", schedule);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("scroll", schedule);
    };
  }, [threadId]);
  const { items } = workspace;
  const selectedItem = items.find((item) => item.id === threadId);
  const current = selectedItem
    ? { ...selectedItem, offer: offerDetail?.id === offerId ? offerDetail : undefined }
    : null;
  let draftTarget: DiscoveryTarget | undefined;
  if (threadId.startsWith("draft:")) {
    try {
      const candidate = JSON.parse(decodeURIComponent(threadId.slice(6))) as DiscoveryTarget;
      if (
        candidate &&
        typeof candidate.channel_id === "string" &&
        /^[a-f0-9-]{36}$/i.test(candidate.channel_id)
      )
        draftTarget = {
          channel_id: candidate.channel_id,
          advertiser_id: candidate.advertiser_id,
          ppl_type: candidate.ppl_type,
        };
    } catch {
      /* 잘못된 초안 주소는 일반 없는 대화 처리로 이어진다. */
    }
  }
  const inquiryId = /^inquiry:[a-f0-9-]{36}$/i.test(threadId) ? threadId.slice(8) : undefined;

  useLayoutEffect(() => {
    const main = mainRef.current;
    const view = workspace.views.overview;
    if (previousThreadId.current && !threadId && pendingOverviewScroll.current === null)
      pendingOverviewScroll.current = overviewScroll.current;
    previousThreadId.current = threadId;
    if (threadId || !main || pendingOverviewScroll.current === null) return;
    const position = pendingOverviewScroll.current;
    let frame = 0;
    const cancel = () => {
      cancelAnimationFrame(frame);
      pendingOverviewScroll.current = null;
      overviewScroll.current = main.scrollTop;
    };
    // 검색 결과 로딩과 대화 제거 후 높이 보정이 끝난 위치에 복원한다.
    if (view.ready && !view.loading) {
      main.scrollTop = position;
      frame = requestAnimationFrame(() => {
        main.scrollTop = position;
        frame = requestAnimationFrame(() => {
          main.scrollTop = position;
          pendingOverviewScroll.current = null;
          overviewScroll.current = main.scrollTop;
        });
      });
    }
    for (const event of ["wheel", "touchstart", "pointerdown", "keydown"])
      main.addEventListener(event, cancel, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      for (const event of ["wheel", "touchstart", "pointerdown", "keydown"])
        main.removeEventListener(event, cancel);
    };
  }, [threadId, workspace.views.overview.ready, workspace.views.overview.loading]);

  useEffect(() => {
    setError("");
    setContextOpen(false);
    setContextTab("summary");
  }, [threadId]);
  // 존재하지 않거나 권한 없는 값이면 목록으로 돌리고 안내한다. replace 정규화라 알리지 않는다.
  useEffect(() => {
    if (!threadId || current || offerId || draftTarget || inquiryId || threadId === cleared) return;
    setCleared(threadId);
    setError("대화를 찾을 수 없습니다. 목록에서 다시 선택해 주세요.");
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }, [threadId, current, cleared, !!draftTarget, inquiryId, offerId]);
  function showOverview() {
    guardNavigation(showOverviewUnchecked);
  }
  function openOverviewThread(id: string) {
    if (mainRef.current)
      pendingOverviewScroll.current = overviewScroll.current = mainRef.current.scrollTop;
    onOpenThread(id);
  }
  function showOverviewUnchecked() {
    setContextOpen(false);
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    url.searchParams.delete("chatView");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }
  function openContext(tab = "summary") {
    guardNavigation(() => openContextUnchecked(tab));
  }
  function openContextUnchecked(tab: string) {
    roomActions.current?.closeDetails();
    setContextTab(tab);
    setContextRequest((previous) => previous + 1);
    chooseContext(true);
  }
  const nextAction = current ? (
    <NextActionCard
      action={current.action}
      side={side}
      disabled={!!current.offer && readyThread !== current.offer.id}
      onOpen={() => {
        if (readyThread !== current.offer?.id) return;
        if (roomActions.current?.openAction(current.action.key)) return;
        if (
          [
            "share_brief",
            "acknowledge_brief",
            "submit_work",
            "submit_plan",
            "submit_draft",
            "review",
            "report_live",
            "verify_live",
            "report_settlement",
            "confirm_settlement",
          ].includes(current.action.key)
        )
          return;
        openContext(current.action.key === "approve_schedule" ? "schedule" : "terms");
      }}
    />
  ) : null;
  function returnFromInquiry() {
    guardNavigation(() => {
      // 새 제안은 히스토리 표시나 이전 엔트리에 의존하지 않고 탐색으로
      // 이동한다. 미저장 확인 뒤에도 같은 동기적 이동을 사용한다.
      if (draftTarget && side === "business" && onDiscover) onDiscover();
      else if (draftTarget && side === "creator" && onMarket) onMarket();
      else if (window.history.state?.discoveryOrigin) window.history.back();
      else showOverviewUnchecked();
    });
  }
  const inquiryContent =
    draftTarget || inquiryId ? (
      <InquiryChat
        key={threadId}
        side={side}
        csrf={csrf}
        target={draftTarget}
        inquiryId={inquiryId}
        channels={channels}
        onChanged={onChanged}
        onOpenThread={onOpenThread}
        draft={drafts.current[threadId]}
        onDraft={(draft) => {
          drafts.current[threadId] = draft;
        }}
        onBack={returnFromInquiry}
      />
    ) : null;
  return (
    <section
      ref={workspaceRef}
      className={`collaboration-workspace chat-main ph-no-capture${current ? "" : " overview-mode"}`}
      aria-label="채팅"
    >
      <div
        ref={mainRef}
        className="workspace-main"
        onScroll={(event) => {
          if (!threadId && pendingOverviewScroll.current === null)
            overviewScroll.current = event.currentTarget.scrollTop;
        }}
      >
        {error ? (
          <div role="alert" className="notice">
            {error}{" "}
            <button
              className="inline-action"
              onClick={() =>
                void Promise.all([loadDetail(), workspace.refresh(threadId)]).catch((e) =>
                  setError(e.message),
                )
              }
            >
              다시 불러오기
            </button>
          </div>
        ) : null}
        {inquiryContent ? (
          inquiryContent
        ) : offerId && (!current?.offer || detailLoading) ? (
          <ChatRoomLoading />
        ) : current ? (
          <>
            {current.offer ? (
              <div className="workspace-offer-room">
                <CollabRoom
                  header={
                    <div className="chat-main-header">
                      <button
                        type="button"
                        className="button quiet chat-overview-return"
                        onClick={() =>
                          window.history.state?.discoveryOrigin
                            ? window.history.back()
                            : showOverview()
                        }
                        aria-label={
                          window.history.state?.discoveryOrigin
                            ? "탐색으로 돌아가기"
                            : "협업 현황으로"
                        }
                      >
                        <ChatIcon name="back" />
                        <span>
                          {window.history.state?.discoveryOrigin ? "탐색으로" : "협업 현황"}
                        </span>
                      </button>
                      {current.offer ? (
                        <OfferRoomHeader
                          offer={current.offer}
                          side={side}
                          stage={
                            current.section === "history"
                              ? current.result || "종료"
                              : SECTION_TITLES[current.section]
                          }
                          contextOpen={contextOpen}
                          onToggleContext={() =>
                            guardNavigation(() =>
                              contextOpen
                                ? (roomActions.current?.closeDetails(), chooseContext(false))
                                : openContext(),
                            )
                          }
                        />
                      ) : null}
                      <ChatMenu key={current.id} onReady={reportRoomMenu} />
                    </div>
                  }
                  onReady={setReadyThread}
                  actionRef={roomActions}
                  notice={nextAction}
                  key={current.offer.id}
                  offer={current.offer}
                  side={side}
                  csrf={csrf}
                  onChanged={changed}
                  draft={drafts.current[current.id]}
                  onDraft={(draft) => {
                    drafts.current[current.id] = draft;
                  }}
                  onCloseContext={() => chooseContext(false)}
                  onOpenContext={() => chooseContext(true)}
                  contextOpen={contextOpen}
                  contextPanel={{
                    title: "협업 관리",
                    content: (room: Room) => (
                      <>
                        {error ? (
                          <div role="alert" className="notice">
                            {error}
                          </div>
                        ) : null}
                        <OfferContextPanel
                          key={current.id}
                          item={current}
                          side={side}
                          csrf={csrf}
                          onChanged={changed}
                          setError={setError}
                          initialTab={contextTab}
                          request={contextRequest}
                          room={room}
                        />
                      </>
                    ),
                  }}
                  intro={
                    current.offer.status !== "CONFIRMED" ? (
                      <section className="chat-offer-summary">
                        <span className="chat-card-kind">
                          {current.offer.source_label} · {current.offer.status_label}
                        </span>
                        <SectionHeader title={current.title} />
                        <p className="chat-offer-facts">
                          {feeRangeLabel(
                            current.offer.proposed_fee_min,
                            current.offer.proposed_fee_max,
                          ) || "보수 협의"}
                          {current.offer.ppl_type_label ? ` · ${current.offer.ppl_type_label}` : ""}
                        </p>
                        <button
                          type="button"
                          className="button quiet context-mobile-only"
                          onClick={(event) => {
                            event.currentTarget.focus({ preventScroll: true });
                            openContext("terms");
                          }}
                        >
                          제안·조건 보기
                        </button>
                      </section>
                    ) : undefined
                  }
                />
              </div>
            ) : null}
          </>
        ) : null}
        <ChatOverview
          key="overview"
          workspace={workspace}
          hidden={!!threadId}
          onOpenThread={openOverviewThread}
          onNew={onNew}
          onProfile={onProfile}
          onDiscover={onDiscover}
          onMarket={onMarket}
          side={side}
        />
      </div>
      {!inquiryContent && (!current?.offer || detailLoading) ? (
        <ContextPanel title="협업 관리" open={false} onClose={() => {}} autosave>
          <section className="management-section">
            <h3>{offerId ? "협업 정보 확인 중" : "협업 조건과 일정"}</h3>
            <p className="small-muted">
              {offerId
                ? "현재 단계와 합의한 조건을 확인하고 있습니다."
                : "대화를 선택하면 현재 단계, 합의한 조건과 일정을 여기서 확인할 수 있습니다."}
            </p>
          </section>
        </ContextPanel>
      ) : null}
    </section>
  );
}
