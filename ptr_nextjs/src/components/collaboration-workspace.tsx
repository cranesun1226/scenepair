"use client";

import { ConsolePageHeader } from "./console-page-header";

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
import { timeAgo, type ChatSectionKey } from "@/lib/thread-format";
import type { CollabRoomActions } from "./collab-room";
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
import { guardChatNavigation as guardNavigation } from "./use-unsaved-changes";
import { submissionAction, threadIdentity } from "@/lib/chat-presentation";
import { OfferFeeSummary } from "./offer-fee-summary";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import { ChatRoomLoading, ChatSidebarRowsLoading, OfferContextLoading } from "./console-loading";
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
              (action.due_label || "기한") +
              " · " +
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
          {action.key === "submit_work" && !action.submission_kind ? "제출물 선택" : action.label}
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
        aria-label={`${threadIdentity(item)} 대화 열기`}
        onClick={() => onOpen(item)}
      >
        <IdentityAvatar
          variant="compact"
          src={item.image}
          name={item.title}
          company={item.company}
        />
        <span className="workspace-room-copy">
          <strong className="workspace-room-title">{item.title}</strong>
          <span className="workspace-room-partner">
            <span>{item.subtitle}</span>
            <time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time>
          </span>
          <small className="workspace-room-preview">{item.lastText}</small>
          <span className="workspace-room-detail">
            <span className="workspace-room-stage">
              {item.section === "history" ? item.result || "종료" : item.stage}
            </span>
            {item.dDayLabel ? (
              <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>
                {item.action.due_label || "기한"} · {item.dDayLabel}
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
        aria-label={`${pinned ? "고정 해제" : "고정하기"}: ${threadIdentity(item)}`}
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
          {offer.collaboration.product_name || offer.ppl_type_label || "협업 제안"} · {stage}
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
  const [query, setQuery] = workspace.overviewControls.query;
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
  const sections = useMemo(
    () => ({
      pinned: view.groups.pinned?.items || [],
      active: view.groups.active?.items || [],
      before: view.groups.before?.items || [],
      history: view.groups.history?.items || [],
    }),
    [view.groups],
  );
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
  }, [setQuery]);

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
      {workspace.draftDialog}
      <div className="chat-search">
        <ChatIcon name="search" />
        <input
          disabled={!interactive}
          ref={searchRef}
          type="search"
          role="searchbox"
          aria-label="상대·협업 찾기"
          aria-keyshortcuts="Control+k Meta+k"
          placeholder="상대·협업 찾기"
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

function OverviewCard({
  item,
  pinned,
  onOpen,
  onTogglePin,
  onOpenTask,
}: {
  item: RoomItem;
  pinned: boolean;
  onOpen: (id: string) => void;
  onTogglePin: (id: string) => void;
  onOpenTask: (item: RoomItem) => void;
}) {
  return (
    <div className="chat-overview-card">
      <button
        type="button"
        className="chat-overview-card-main"
        onClick={() => onOpen(item.id)}
        aria-label={`${threadIdentity(item)} 대화 열기`}
      >
        <span className="chat-overview-card-top">
          <IdentityAvatar
            variant="compact"
            src={item.image}
            name={item.title}
            company={item.company}
          />
          <strong>{item.title}</strong>
        </span>
        <span className="chat-overview-card-partner">
          <span>
            {item.subtitle}
            {item.offer?.source === "CREATOR_PITCHED" ? " · 역제안" : ""}
          </span>
          <time className="chat-overview-card-time" dateTime={item.lastAt || undefined}>
            {timeAgo(item.lastAt)}
          </time>
        </span>
        <span className="chat-overview-card-meta">
          <span className="chat-overview-stage">
            {item.section === "history" ? item.result || "종료" : item.stage}
          </span>
          {item.dDayLabel ? (
            <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>
              {item.action.due_label || "기한"} · {item.dDayLabel}
            </span>
          ) : null}
          {item.unread ? (
            <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>
              읽지 않음 {item.unread > 99 ? "99+" : item.unread}
            </b>
          ) : null}
        </span>
        {item.action.label ? (
          <span className="chat-overview-action">
            {item.mine
              ? "내 할 일"
              : item.action.actor === "none"
                ? "협업 기록"
                : `${ACTORS[item.action.actor]} 담당`}{" "}
            · {item.action.label}
          </span>
        ) : null}
      </button>
      {item.mine && item.section !== "history" ? (
        <button
          type="button"
          className="button primary chat-overview-task-open"
          onClick={() => onOpenTask(item)}
        >
          {item.action.label || "대화 확인"}
        </button>
      ) : null}
      <button
        type="button"
        className="chat-pin"
        aria-pressed={pinned}
        aria-label={`${pinned ? "고정 해제" : "고정하기"}: ${threadIdentity(item)}`}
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
  onOpenTask,
  onDiscover,
  onMarket,
  side,
}: {
  workspace: ChatWorkspace;
  hidden: boolean;
  onOpenThread: (id: string) => void;
  onOpenTask: (item: RoomItem) => void;
  onNew?: () => void;
  onProfile: () => void;
  onDiscover?: () => void;
  onMarket?: () => void;
  side: Side;
}) {
  const [query, setQuery] = workspace.overviewControls.query;
  const [selectedAttention, setAttention] = workspace.overviewControls.attention;
  const legacy = workspace.views.overview.attentionSupported === false;
  const attention = legacy ? "all" : selectedAttention;
  const [section, setSection] = workspace.overviewControls.section;
  const [archived, setArchived] = workspace.overviewControls.archived;
  const view = useWorkspaceView(
    workspace,
    "overview",
    query.trim(),
    false,
    false,
    !hidden,
    attention === "all" ? undefined : attention,
    attention === "all" && section !== "all" ? section : undefined,
    archived,
  );
  const queue = attention === "all" && section !== "all" ? view.groups[section] : view.groups.queue;
  const rows = queue?.items || BOARD_SECTIONS.flatMap((key) => view.groups[key]?.items || []);
  const total = queue?.count ?? Object.values(view.counts).reduce((sum, n) => sum + n, 0);
  const labels = { mine: "내 할 일", unread: "새 소식", waiting: "응답 대기" };
  const discover = side === "business" ? onDiscover : onMarket;
  const searching = Boolean(query.trim());
  const filteredStage = attention === "all" && !archived && section !== "all";
  const hasWaiting = (view.attentionCounts.waiting || 0) > 0;
  function showAll() {
    setArchived(false);
    setAttention("all");
    setSection("all");
  }
  usePanelPerformance(
    side === "business" ? "advertiser" : "influencer",
    "workspace",
    view.ready && !view.loading && !view.error && !hidden,
  );
  return (
    <section className="chat-overview chat-task-home" aria-label="채팅" hidden={hidden}>
      {side === "creator" ? (
        <ConsolePageHeader
          title="채팅"
          description="광고주와 나눈 대화와 진행 중인 협업을 확인하세요."
        />
      ) : (
        <SectionHeader title="채팅" />
      )}
      <label className="chat-home-search chat-overview-search">
        <ChatIcon name="search" />
        <input
          type="search"
          aria-label="상대·협업 찾기"
          placeholder="상대·협업 찾기"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {legacy ? (
        <p className="small-muted">업무별 분류를 아직 사용할 수 없어 전체 협업을 표시합니다.</p>
      ) : (
        <div className="chat-home-tabs" role="tablist" aria-label="협업 업무">
          {(["mine", "unread", "waiting"] as const).map((key, index, keys) => (
            <button
              type="button"
              role="tab"
              key={key}
              id={`chat-home-${key}`}
              aria-controls="chat-home-results"
              aria-selected={attention === key}
              tabIndex={attention === key || (attention === "all" && index === 0) ? 0 : -1}
              onClick={() => {
                setArchived(false);
                setAttention(key);
              }}
              onKeyDown={(event) => {
                if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                const next =
                  event.key === "Home"
                    ? 0
                    : event.key === "End"
                      ? 2
                      : (index + (event.key === "ArrowRight" ? 1 : 2)) % 3;
                setArchived(false);
                setAttention(keys[next]);
                document.getElementById(`chat-home-${keys[next]}`)?.focus();
              }}
            >
              {labels[key]}{" "}
              {view.attentionCounts[key] != null ? <span>{view.attentionCounts[key]}</span> : null}
            </button>
          ))}
        </div>
      )}
      <div className="chat-home-all-actions">
        <button
          type="button"
          className="button quiet"
          onClick={showAll}
          aria-pressed={attention === "all" && !archived}
        >
          전체 협업 보기
        </button>
        {view.archiveSupported ? (
          <button
            type="button"
            className="button quiet"
            aria-pressed={archived}
            onClick={() => {
              setArchived(true);
              setAttention("all");
              setSection("history");
            }}
          >
            보관함
          </button>
        ) : null}
        {searching && (attention !== "all" || filteredStage || archived) ? (
          <button type="button" className="inline-action" onClick={showAll}>
            전체 협업에서 찾기
          </button>
        ) : null}
      </div>
      {attention === "all" && !archived ? (
        <div className="chat-home-stages" role="group" aria-label="협업 단계">
          {(["all", "before", "active", "history"] as const).map((key) => (
            <button
              type="button"
              className="button quiet"
              key={key}
              aria-pressed={section === key}
              onClick={() => {
                setArchived(false);
                setSection(key);
              }}
            >
              {key === "all" ? "전체" : SECTION_TITLES[key]}
            </button>
          ))}
        </div>
      ) : null}
      {view.error ? (
        <p role="alert">
          {view.error}{" "}
          <button
            type="button"
            className="inline-action"
            onClick={() => void workspace.load("overview").catch(() => {})}
          >
            다시 불러오기
          </button>
        </p>
      ) : null}
      {workspace.pinError ? <p role="alert">{workspace.pinError}</p> : null}
      {!view.ready && !view.error ? <p role="status">협업 업무를 불러오고 있습니다…</p> : null}
      <div
        id="chat-home-results"
        role={attention === "all" ? "region" : "tabpanel"}
        aria-labelledby={attention === "all" ? undefined : `chat-home-${attention}`}
        aria-label={attention === "all" ? (archived ? "보관함" : "전체 협업") : undefined}
        className="chat-overview-board"
        aria-busy={view.loading}
      >
        {attention === "all" ? (
          <h2>
            {archived ? "보관함" : "전체 협업"} {view.ready ? <span>{total}</span> : null}
          </h2>
        ) : null}
        {view.ready && !view.error && rows.length === 0 ? (
          <div className="chat-overview-no-results">
            <p>
              {searching
                ? "검색 결과가 없습니다."
                : attention === "mine"
                  ? "지금 처리할 일이 없어요"
                  : attention === "unread"
                    ? "새 소식이 없습니다."
                    : attention === "waiting"
                      ? "기다리는 응답이 없습니다."
                      : archived
                        ? "보관한 대화가 없습니다."
                        : filteredStage
                          ? `${SECTION_TITLES[section]} 단계의 협업이 없습니다.`
                          : "아직 협업이 없습니다."}
            </p>
            {!searching && attention === "mine" && hasWaiting ? (
              <button
                type="button"
                className="button primary"
                onClick={() => setAttention("waiting")}
              >
                응답 대기 보기
              </button>
            ) : null}
            {searching ? (
              <button type="button" className="button quiet" onClick={() => setQuery("")}>
                검색어 지우기
              </button>
            ) : filteredStage ? (
              <button type="button" className="button quiet" onClick={showAll}>
                단계 필터 해제
              </button>
            ) : !archived &&
              discover &&
              (attention === "all" || (attention === "mine" && !hasWaiting)) ? (
              <button type="button" className="button primary" onClick={discover}>
                새 협업 찾기
              </button>
            ) : null}
          </div>
        ) : null}
        {rows.map((item) => (
          <OverviewCard
            key={item.id}
            item={item}
            pinned={item.pinned}
            onOpen={onOpenThread}
            onOpenTask={onOpenTask}
            onTogglePin={workspace.togglePin}
          />
        ))}
        {queue?.next_cursor ? (
          <button
            type="button"
            className="button quiet"
            disabled={view.loading}
            onClick={() =>
              void workspace
                .load(
                  "overview",
                  attention === "all" && section !== "all" ? section : "queue",
                  true,
                )
                .catch(() => {})
            }
          >
            더 보기 ({rows.length}/{total})
          </button>
        ) : null}
        {!queue
          ? BOARD_SECTIONS.filter((key) => view.groups[key]?.next_cursor).map((key) => (
              <button
                type="button"
                key={key}
                className="button quiet"
                disabled={view.loading}
                onClick={() => void workspace.load("overview", key, true).catch(() => {})}
              >
                {SECTION_TITLES[key]} 더 보기
              </button>
            ))
          : null}
      </div>
    </section>
  );
}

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
  const refreshWorkspace = workspace.refresh;
  const offerId = /^offer:[a-f0-9-]{36}$/i.test(threadId) ? threadId.slice(6) : "";
  const [error, setError] = useState("");
  const [offerDetail, setOfferDetail] = useState<Offer>();
  const [detailLoading, setDetailLoading] = useState(false);
  const selectedId = useRef(offerId);
  useLayoutEffect(() => {
    selectedId.current = offerId;
  }, [offerId]);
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
    void Promise.all([loadDetail(controller.signal), refreshWorkspace(`offer:${offerId}`)])
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setDetailLoading(false);
      });
    return () => controller.abort();
  }, [offerId, loadDetail, refreshWorkspace]);
  useEffect(() => {
    const clear = () => {
      detailVersion.current++;
      setOfferDetail(undefined);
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
  const { readOverviewScroll, rememberOverviewScroll } = workspace;
  const pendingOverviewScroll = useRef<number | null>(null);
  useLayoutEffect(() => {
    pendingOverviewScroll.current = readOverviewScroll();
  }, [readOverviewScroll]);
  const previousThreadId = useRef(threadId);
  const workspaceRef = useRef<HTMLElement>(null);
  // 본문·첨부·재시도 키는 브라우저 영구 저장소에 남기지 않는다.
  const drafts = workspace.drafts;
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

  const overviewView = workspace.views.overview;
  useLayoutEffect(() => {
    const main = mainRef.current;
    const view = overviewView;
    if (previousThreadId.current && !threadId && pendingOverviewScroll.current === null)
      pendingOverviewScroll.current = readOverviewScroll();
    previousThreadId.current = threadId;
    if (threadId || !main || pendingOverviewScroll.current === null) return;
    const position = pendingOverviewScroll.current;
    let frame = 0;
    const cancel = () => {
      cancelAnimationFrame(frame);
      pendingOverviewScroll.current = null;
      rememberOverviewScroll(main.scrollTop);
    };
    // 검색 결과 로딩과 대화 제거 후 높이 보정이 끝난 위치에 복원한다.
    if (view.ready && !view.loading) {
      main.scrollTop = position;
      frame = requestAnimationFrame(() => {
        main.scrollTop = position;
        frame = requestAnimationFrame(() => {
          main.scrollTop = position;
          pendingOverviewScroll.current = null;
          rememberOverviewScroll(main.scrollTop);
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
  }, [threadId, overviewView, readOverviewScroll, rememberOverviewScroll]);

  useEffect(() => {
    setError("");
    setContextOpen(false);
    setContextTab("summary");
  }, [threadId]);
  const hasDraftTarget = !!draftTarget;
  // 존재하지 않거나 권한 없는 값이면 목록으로 돌리고 안내한다. replace 정규화라 알리지 않는다.
  useEffect(() => {
    if (!threadId || current || offerId || hasDraftTarget || inquiryId || threadId === cleared)
      return;
    setCleared(threadId);
    setError("대화를 찾을 수 없습니다. 목록에서 다시 선택해 주세요.");
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }, [threadId, current, cleared, hasDraftTarget, inquiryId, offerId]);
  function showOverview() {
    guardNavigation(showOverviewUnchecked);
  }
  function openOverviewThread(id: string) {
    if (mainRef.current) pendingOverviewScroll.current = mainRef.current.scrollTop;
    if (mainRef.current) rememberOverviewScroll(mainRef.current.scrollTop);
    onOpenThread(id);
  }
  const openContext = useCallback((tab = "summary") => {
    guardNavigation(() => {
      roomActions.current?.closeDetails();
      setContextTab(tab);
      setContextRequest((previous) => previous + 1);
      setContextOpen(true);
    });
  }, []);
  const pendingTask = useRef<{ id: string; key: string } | null>(null);
  function openOverviewTask(item: RoomItem) {
    guardNavigation(() => {
      pendingTask.current = item.id.startsWith("offer:")
        ? { id: item.id, key: submissionAction(item.action) }
        : null;
      openOverviewThread(item.id);
    });
  }
  useEffect(() => {
    const intent = pendingTask.current;
    if (!intent) return;
    if (threadId && threadId !== intent.id) {
      pendingTask.current = null;
      return;
    }
    if (intent.id !== threadId || readyThread !== current?.offer?.id) return;
    pendingTask.current = null;
    if (!roomActions.current?.openAction(intent.key))
      openContext(intent.key === "approve_schedule" ? "schedule" : "terms");
  }, [threadId, readyThread, current?.offer?.id, openContext]);
  function showOverviewUnchecked() {
    setContextOpen(false);
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    url.searchParams.delete("chatView");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }
  const nextAction = current ? (
    <NextActionCard
      action={current.action}
      side={side}
      disabled={!!current.offer && readyThread !== current.offer.id}
      onOpen={() => {
        if (readyThread !== current.offer?.id) return;
        if (roomActions.current?.openAction(submissionAction(current.action))) return;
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
        key={`${threadId}:${workspace.draftEpoch}`}
        side={side}
        csrf={csrf}
        target={draftTarget}
        inquiryId={inquiryId}
        channels={channels}
        onChanged={onChanged}
        onOpenThread={onOpenThread}
        draft={drafts[threadId]}
        onDraft={(draft) => {
          workspace.rememberDraft(threadId, draft);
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
            rememberOverviewScroll(event.currentTarget.scrollTop);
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
                            : "채팅 홈으로"
                        }
                      >
                        <ChatIcon name="back" />
                        <span>
                          {window.history.state?.discoveryOrigin ? "탐색으로" : "채팅 홈"}
                        </span>
                      </button>
                      {current.offer ? (
                        <OfferRoomHeader
                          offer={current.offer}
                          side={side}
                          stage={
                            current.section === "history" ? current.result || "종료" : current.stage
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
                  key={`${current.offer.id}:${workspace.draftEpoch}`}
                  offer={current.offer}
                  side={side}
                  csrf={csrf}
                  onChanged={changed}
                  draft={drafts[current.id]}
                  onDraft={(draft) => {
                    workspace.rememberDraft(current.id, draft);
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
                        <OfferFeeSummary offer={current.offer} />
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
          onOpenTask={openOverviewTask}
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
      {!inquiryContent && offerId && (!current?.offer || detailLoading) ? (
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
