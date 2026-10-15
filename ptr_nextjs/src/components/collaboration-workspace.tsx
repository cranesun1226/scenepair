"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { type Channel } from "@/lib/creator-api";
import {
  matchingApi,
  type DiscoveryTarget,
  type NextAction,
  type Offer,
  type Room,
} from "@/lib/matching-api";
import { timeAgo } from "@/lib/thread-format";
import type { CollabRoomActions } from "./collab-room";
const OfferContextPanel = dynamic(
  () => import("./offer-context-panel").then((m) => m.OfferContextPanel),
  { loading: OfferContextLoading },
);
const CollabRoom = dynamic(() => import("./collab-room").then((m) => m.CollabRoom), {
  loading: () => <ChatRoomLoading />,
});
import type { RoomItem } from "@/lib/chat-summary";
import { useWorkspaceView, type ChatWorkspace } from "./use-chat-workspace";
export { useChatWorkspace } from "./use-chat-workspace";
import { IdentityAvatar } from "./identity-avatar";
import { guardChatNavigation as guardNavigation } from "./use-unsaved-changes";
import { submissionAction, threadIdentity } from "@/lib/chat-presentation";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import {
  ChatRoomLoading,
  ChatSessionLoading,
  ChatSidebarRowsLoading,
  ChatTaskRowsLoading,
  OfferContextLoading,
} from "./console-loading";
import { ContextPanel } from "./chat-detail-panel";
import { ChatInboxPanel } from "./chat-inbox-panel";
import { LoadingCount } from "./loading-state";
import { ChatDirectTabs } from "./chat-direct-tabs";
import { ChatIcon } from "./chat-icon";
import { ChatListArchive, ChatArchiveFeedback } from "./chat-list-archive";
import { ChatMenu } from "./chat-menu";
import { usePanelPerformance } from "./use-panel-performance";
import { THREAD_EVENT, notifyThreadChange, useThreadId } from "./use-url-tab";

const InquiryChat = dynamic(() => import("./inquiry-chat").then((module) => module.InquiryChat), {
  loading: () => <ChatRoomLoading />,
});

const SessionChat = dynamic(() => import("./session-chat").then((module) => module.SessionChat), {
  loading: () => <ChatSessionLoading />,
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
  if (action.actor === "none") return null;
  return (
    <div className={`workspace-next-action${mine ? " mine" : " waiting"}`}>
      <div>
        <span className="workspace-next-caption">
          {mine ? "다음 할 일" : `${ACTORS[action.actor]} 응답 대기`}
        </span>
        {mine ? null : <strong>{action.label}</strong>}
        {action.due_at ? (
          <small>
            {action.due_label || "기한"} ·{" "}
            <time dateTime={action.due_at}>
              {new Date(action.due_at).toLocaleDateString("ko-KR", {
                month: "long",
                day: "numeric",
              })}
            </time>
          </small>
        ) : null}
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

function roomSubtitle(item: RoomItem) {
  const parts = (item.subtitle || "").split(" · ");
  const half = parts.length / 2;
  const subtitle =
    Number.isInteger(half) && parts.slice(0, half).join(" · ") === parts.slice(half).join(" · ")
      ? parts.slice(0, half).join(" · ")
      : item.subtitle;
  return subtitle === item.title ? "" : subtitle;
}

function RoomRow({
  item,
  selected,
  onOpen,
  onArchive,
  showSubtitle,
}: {
  showSubtitle: boolean;
  item: RoomItem;
  selected: boolean;
  onOpen: (item: RoomItem) => void;
  onArchive: (id: string, archived: boolean) => Promise<void>;
}) {
  const subtitle = showSubtitle ? roomSubtitle(item) : "";
  return (
    <div className={`workspace-room-row chat-direct-row${selected ? " selected" : ""}`}>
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
          <span className="chat-direct-title">
            <strong className="workspace-room-title">{item.title}</strong>
            <time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time>
          </span>
          {subtitle ? <span className="chat-direct-subtitle">{subtitle}</span> : null}
          <span className="chat-direct-preview">
            <span>{item.lastText || "대화를 시작해 보세요."}</span>
            {item.unread ? (
              <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>
                {item.unread > 99 ? "99+" : item.unread}
              </b>
            ) : null}
          </span>
        </span>
      </button>
      <ChatListArchive item={item} onChange={onArchive} />
    </div>
  );
}

function OfferRoomHeader({
  offer,
  side,
  contextOpen,
  onToggleContext,
}: {
  offer: Offer;
  side: Side;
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
  const view = useWorkspaceView(workspace, "sidebar", query.trim());
  const page = view.groups.queue;
  const rows = page?.items || [];
  return (
    <section className="chat-panel ph-no-capture chat-direct-list" aria-label="채팅 목록">
      {workspace.draftDialog}
      <h2 className="chat-direct-list-title">
        최근 대화{" "}
        <span>
          {view.countsReady || view.ready ? (view.counts.queue ?? rows.length) : <LoadingCount />}
        </span>
      </h2>
      <div className="chat-search">
        <ChatIcon name="search" />
        <input
          disabled={!interactive}
          type="search"
          aria-label="상대·협업 찾기"
          placeholder="상대·협업 찾기"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape" && query) {
              event.stopPropagation();
              setQuery("");
            }
          }}
        />
      </div>
      <ChatArchiveFeedback workspace={workspace} />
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
      {rows.map((item) => (
        <RoomRow
          key={item.id}
          item={item}
          showSubtitle={Boolean(item.contextCount)}
          selected={currentId === item.id}
          onOpen={(item) => onOpenThread(item.id)}
          onArchive={workspace.setArchived}
        />
      ))}
      {view.ready && !rows.length ? (
        <p className="workspace-list-empty">
          {query ? "검색 결과가 없습니다." : "아직 대화가 없습니다."}
        </p>
      ) : null}
      {page?.next_cursor ? (
        <button
          className="button quiet"
          disabled={view.loading}
          onClick={() => void workspace.load("sidebar", "queue", true).catch(() => {})}
        >
          대화 더 보기
        </button>
      ) : null}
      <button
        className="button quiet chat-direct-archive-link"
        onClick={() =>
          guardNavigation(() => {
            workspace.overviewControls.archived[1](true);
            workspace.overviewControls.attention[1]("all");
            workspace.overviewControls.section[1]("all");
            onOpenThread("");
          })
        }
      >
        <ChatIcon name="restore" /> 보관함
      </button>
    </section>
  );
}

function OverviewCard({
  item,
  archived,
  onOpen,
  onArchive,
}: {
  item: RoomItem;
  archived: boolean;
  onOpen: (id: string) => void;
  onArchive: (id: string, value: boolean) => Promise<void>;
}) {
  return (
    <div className="chat-overview-card chat-direct-task">
      <button
        type="button"
        className="chat-overview-card-main"
        onClick={() => onOpen(item.id)}
        aria-label={`${threadIdentity(item)} 대화 열기`}
      >
        <IdentityAvatar
          variant="compact"
          src={item.image}
          name={item.title}
          company={item.company}
        />
        <span className="chat-direct-task-copy">
          <strong>{item.title}</strong>
          <span className="chat-direct-subtitle">
            {[
              item.id.startsWith("session:") ? item.lastText : roomSubtitle(item),
              !archived && item.archived ? "보관 중" : "",
            ]
              .filter(Boolean)
              .join(" · ") || "\u00a0"}
          </span>
        </span>
        <span className="chat-direct-task-action">
          <span>
            {archived
              ? item.section === "history"
                ? item.result || "협업 종료"
                : "진행 중"
              : item.taskCount
                ? `확인할 협업 ${item.taskCount}건`
                : "대화 이어가기"}
          </span>
          <small className={!archived && item.dDayUrgent ? "urgent" : ""}>
            {!archived && item.dDayLabel
              ? `${item.action.due_label || "기한"} · ${item.dDayLabel}`
              : "\u00a0"}
          </small>
        </span>
        <span className="chat-direct-open" aria-hidden="true">
          ›
        </span>
      </button>
      {archived ? <ChatListArchive item={item} archived onChange={onArchive} /> : null}
    </div>
  );
}

function ChatOverview({
  workspace,
  hidden,
  onOpenThread,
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
  const [panelOpen, setPanelOpen] = useState(false);
  const [archived, setArchived] = workspace.overviewControls.archived;
  const view = useWorkspaceView(
    workspace,
    "overview",
    "",
    false,
    false,
    !hidden,
    archived ? undefined : "mine",
    undefined,
    archived,
  );
  const page = view.groups.queue;
  const rows = page?.items || [];
  const total = view.counts.queue ?? rows.length;
  usePanelPerformance(
    side === "business" ? "advertiser" : "influencer",
    "workspace",
    view.ready && !view.loading && !view.error && !hidden,
  );
  return (
    <section
      className="chat-overview chat-task-home chat-direct-home"
      aria-label="채팅"
      hidden={hidden}
    >
      {!hidden ? (
        <ChatInboxPanel
          rows={rows}
          ready={view.ready}
          error={!!view.error}
          archived={archived}
          open={panelOpen}
          onClose={() => setPanelOpen(false)}
          onOpen={(id) => {
            setPanelOpen(false);
            onOpenThread(id);
          }}
        />
      ) : null}
      <button
        type="button"
        className="button quiet context-panel-trigger context-mobile-only chat-inbox-panel-trigger"
        aria-expanded={panelOpen}
        onClick={() => setPanelOpen(true)}
      >
        협업 확인
      </button>
      <ChatDirectTabs
        archived={archived}
        counts={
          view.tabCounts ||
          (view.countsReady || view.ready ? { [archived ? "archived" : "mine"]: total } : undefined)
        }
        onChange={setArchived}
      />
      {archived ? (
        <p className="small-muted">
          내 목록에서 삭제한 대화입니다. 진행 중인 협업과 기록은 유지됩니다.
        </p>
      ) : null}
      <ChatArchiveFeedback workspace={workspace} />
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
      <div
        id="chat-home-results"
        role="tabpanel"
        aria-labelledby={archived ? "chat-direct-archive" : "chat-direct-tasks"}
        className="chat-overview-board"
        aria-busy={view.loading}
      >
        {!view.ready && !view.error ? <ChatTaskRowsLoading /> : null}
        {rows.map((item) => (
          <OverviewCard
            key={item.id}
            item={item}
            archived={archived}
            onOpen={onOpenThread}
            onArchive={workspace.setArchived}
          />
        ))}
        {view.ready && !view.error && !rows.length ? (
          <p className="chat-direct-empty">
            {archived
              ? "보관한 대화가 없습니다."
              : "아직 대화가 없습니다. 협업을 시작하면 상대와의 대화가 여기에 표시됩니다."}
          </p>
        ) : null}
        {page?.next_cursor ? (
          <button
            type="button"
            className="button quiet"
            disabled={view.loading}
            onClick={() => void workspace.load("overview", "queue", true).catch(() => {})}
          >
            더 보기 ({rows.length}/{total})
          </button>
        ) : null}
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
  const [accessReset, setAccessReset] = useState(false);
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
      setAccessReset(true);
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
      url.searchParams.delete("chatContext");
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
  const sessionId = /^session:[a-f0-9-]{36}$/i.test(threadId) ? threadId.slice(8) : undefined;
  const [resolvedThread, setResolvedThread] = useState("");
  const [unpaired, setUnpaired] = useState("");
  useEffect(() => {
    if (!offerId && !inquiryId) return;
    const controller = new AbortController();
    void matchingApi<{ session_id: string | null; context_thread: string }>(
      `${side === "business" ? "business" : "matching"}/chat-sessions/resolve/?thread=${encodeURIComponent(threadId)}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((data) => {
        if (controller.signal.aborted) return;
        if (data.session_id) {
          const url = new URL(window.location.href);
          url.searchParams.set("chatContext", data.context_thread);
          window.history.replaceState(window.history.state, "", url);
          onOpenThread(`session:${data.session_id}`);
        } else {
          setUnpaired(threadId);
          setResolvedThread(threadId);
        }
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) {
          setError(error.message);
          setResolvedThread(threadId);
        }
      });
    return () => controller.abort();
  }, [offerId, inquiryId, side, threadId, onOpenThread]);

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
    if (
      !threadId ||
      current ||
      offerId ||
      hasDraftTarget ||
      inquiryId ||
      sessionId ||
      threadId === cleared
    )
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
  const openContext = useCallback((tab?: string) => {
    guardNavigation(() => {
      roomActions.current?.closeDetails();
      if (tab) setContextTab(tab);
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
    url.searchParams.delete("chatContext");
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
  if (accessReset)
    return (
      <section className="chat-main collaboration-workspace" aria-label="채팅">
        <div className="notice" role="alert">
          <p>접근 권한을 다시 확인해야 합니다. 새로고침 후 대화를 열어 주세요.</p>
          <button type="button" className="button quiet" onClick={() => window.location.reload()}>
            새로고침
          </button>
        </div>
      </section>
    );
  if (offerId || inquiryId)
    return (
      <section ref={workspaceRef} className="collaboration-workspace chat-main" aria-label="채팅">
        <div className="workspace-main">
          {resolvedThread !== threadId ? (
            <ChatRoomLoading />
          ) : (
            <div className="notice" role={error ? "alert" : "status"}>
              <p>
                {error ||
                  (unpaired === threadId
                    ? "아직 1대1 대화를 시작할 수 없는 협업입니다. 상대 회원 연결과 협업 공유가 완료되면 같은 대화방에서 이어집니다."
                    : "대화 정보를 다시 확인해 주세요.")}
              </p>
              <button className="button quiet" onClick={showOverview}>
                채팅 홈으로
              </button>
            </div>
          )}
        </div>
      </section>
    );
  if (sessionId)
    return (
      <section
        ref={workspaceRef}
        className="collaboration-workspace chat-main ph-no-capture"
        aria-label="채팅"
      >
        <SessionChat
          key={sessionId}
          sessionId={sessionId}
          side={side}
          csrf={csrf}
          onBack={showOverview}
          workspace={workspace}
          channels={channels}
          onChanged={onChanged}
        />
      </section>
    );
  return (
    <section
      ref={workspaceRef}
      className={`collaboration-workspace chat-main ph-no-capture${threadId ? "" : " overview-mode"}`}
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
          <ChatRoomLoading
            name={
              current?.offer
                ? side === "business"
                  ? current.offer.channel_title
                  : current.offer.company_name
                : undefined
            }
            avatar={
              current?.offer
                ? side === "business"
                  ? current.offer.channel_thumbnail
                  : current.offer.company_logo_url
                : undefined
            }
          />
        ) : current ? (
          <>
            {current.offer ? (
              <div className="workspace-offer-room">
                <CollabRoom
                  header={(actions) => (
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
                        <span>{window.history.state?.discoveryOrigin ? "탐색으로" : "목록"}</span>
                      </button>
                      {current.offer ? (
                        <OfferRoomHeader
                          offer={current.offer}
                          side={side}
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
                      {actions}
                      <ChatMenu key={current.id} onReady={reportRoomMenu} />
                    </div>
                  )}
                  onReady={setReadyThread}
                  actionRef={roomActions}
                  notice={<div className="chat-mobile-next-action">{nextAction}</div>}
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
                          nextAction={nextAction}
                          onTabChange={setContextTab}
                          onOpenRecord={(kind, id) => roomActions.current?.openRecord(kind, id)}
                        />
                      </>
                    ),
                  }}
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
        <ContextPanel
          className="chat-detail-panel--workspace"
          title="협업 관리"
          open={false}
          onClose={() => {}}
          autosave
        >
          <OfferContextLoading />
        </ContextPanel>
      ) : null}
    </section>
  );
}
