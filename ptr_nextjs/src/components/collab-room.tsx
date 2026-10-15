"use client";

import {
  BriefForm,
  SubmitForm,
  LiveForm,
  VerifyForm,
  SettleForm,
  LIVE_CHECKS,
} from "./collab-room-forms";
import { ChatRoomLoading } from "./console-loading";
import { createResizeObserver } from "./resize-observer";

import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
  type Ref,
} from "react";
import { ApiError, number, timestamp } from "@/lib/creator-api";
import {
  matchingApi,
  type Offer,
  type ReviewComment,
  type Room,
  type RoomContext,
  type RoomFile,
  type RoomMessage,
  type Submission,
} from "@/lib/matching-api";
import {
  briefById,
  isNearBottom,
  mergeRoomMessages,
  mergeRoomContext,
  parseTimecode,
  prepareMessage,
  reviewTarget,
  type PendingMessage,
} from "@/lib/room-workflow";
import { ReportButton } from "./safety-report";
import { DisclosureSummary, Badge, EmptyState } from "./ui";
import { ChatDetailPanel } from "./chat-detail-panel";
import { mergeMessageWindow } from "@/lib/chat-history";
import { ChatRecords, type RecordActions } from "./chat-records";
import type { ReplyQuote } from "@/lib/matching-api";
import { ChatComposer } from "./chat-composer";
import { ChatBubble, MessageTime, UnreadDivider, messageDate } from "./chat-message";
import { ExternalResourceLink } from "./external-resource-link";
import { guardChatNavigation as guardNavigation } from "./use-unsaved-changes";
import { startVisibleRefresh } from "@/lib/refresh-loop";
import { startStreamWatchdog } from "@/lib/stream-watchdog";
import { ChatIcon } from "./chat-icon";
import { productTabPath } from "@/lib/product-routing";
import { safeExternalUrl } from "@/lib/external-links";

const ACTION_LABELS: Record<string, string> = {
  submit_work: "제출물 선택",
  share_brief: "제작 가이드 전달",
  acknowledge_brief: "가이드 확인",
  submit_plan: "기획안 제출",
  submit_draft: "초안 제출",
  report_live: "공개 링크 등록",
  verify_live: "공개 확인",
  report_settlement: "외부 지급 완료 보고",
  confirm_settlement: "수령 확인",
  review: "제작물 검수",
  overview: "제작물·진행 기록",
  manage: "대화 관리",
  brief: "제작 가이드",
  submission: "제작물·검수 의견",
};
const SIDE_LABELS: Record<string, string> = {
  operator: "포투런",
  business: "광고주",
  creator: "인플루언서",
};
const SUBMISSION_LABELS: Record<string, string> = { PLAN: "기획안", DRAFT: "초안" };
const COMMENT_KINDS = [
  { value: "REQUIRED", label: "필수 수정" },
  { value: "SUGGESTION", label: "권고" },
  { value: "QUESTION", label: "질문" },
];
const COMMENT_KIND_LABELS: Record<string, string> = {
  REQUIRED: "필수 수정",
  SUGGESTION: "권고",
  QUESTION: "질문",
};

function secondsLabel(seconds: number | null) {
  return seconds == null
    ? ""
    : Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
}
function messageFiles(message: RoomMessage): RoomFile[] {
  return Array.isArray(message.payload.files) ? (message.payload.files as RoomFile[]) : [];
}
export type RoomDraft = {
  text: string;
  files: RoomFile[];
  pending: PendingMessage | null;
  reply?: ReplyQuote | null;
};
export type CollabRoomActions = { openAction: (key: string) => boolean; closeDetails: () => void };
type ContextPanel = { title: string; content: ReactNode | ((room: Room) => ReactNode) };

export function CollabRoom({
  offer,
  side,
  csrf,
  onChanged,
  actionRef,
  header,
  notice,
  contextPanel,
  contextOpen = false,
  onCloseContext,
  onOpenContext,
  draft,
  onDraft,
  onReady,
}: {
  offer: Offer;
  side: "business" | "creator";
  csrf: string;
  onChanged?: (thread?: string) => Promise<void>;
  actionRef?: Ref<CollabRoomActions>;
  header?: ReactNode;
  notice?: ReactNode;
  contextPanel?: ContextPanel;
  contextOpen?: boolean;
  onCloseContext?: () => void;
  onOpenContext?: () => void;
  draft?: RoomDraft;
  onDraft?: (draft: RoomDraft) => void;
  onReady?: (id: string) => void;
}) {
  const [room, setRoom] = useState<Room>();
  const [text, setText] = useState(draft?.text || "");
  const [files, setFiles] = useState<RoomFile[]>(draft?.files || []);
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [reply, setReply] = useState<ReplyQuote | null>(draft?.reply || null);
  const records = useRef<RecordActions | null>(null);
  const [recordsOpen, setRecordsOpen] = useState(false);
  const [historyGap, setHistoryGap] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [reconciling, setReconciling] = useState(false);
  const reconcilingRef = useRef(false);
  const [uploading, setUploading] = useState(false);
  const [attachmentError, setAttachmentError] = useState("");
  const [error, setError] = useState("");
  const [sendError, setSendError] = useState(
    draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지를 다시 보내 확인해 주세요." : "",
  );
  const [form, setForm] = useState("");
  const changeRecordsOpen = useCallback((open: boolean) => {
    setRecordsOpen(open);
    if (open) setForm("");
  }, []);
  const detailOrigin = useRef<HTMLElement | null>(null);
  const [target, setTarget] = useState<number | null>(null);
  const [live, setLive] = useState(true);
  const streamLive = useRef(false);
  const [hasNew, setHasNew] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const sendingRef = useRef(false);
  const actingRef = useRef(false);
  const readBusy = useRef(false);
  const lastReadRef = useRef(0);
  const markedRef = useRef(0);
  const nearBottomRef = useRef(true);
  const olderAnchor = useRef<{ height: number; top: number } | null>(null);
  const roomRef = useRef<Room | undefined>(undefined);
  const changedRef = useRef(onChanged);
  const draftRef = useRef(onDraft);
  const onOpenContextRef = useRef(onOpenContext);
  const activeRef = useRef(true);
  const refreshRef = useRef<(() => Promise<void>) | undefined>(undefined);
  const olderRequest = useRef<AbortController | undefined>(undefined);
  const mutationVersion = useRef(0);
  const currentDraft = useRef<RoomDraft>({ text, files, pending, reply });
  const prefix = side === "business" ? "business" : "matching";
  const endpoint = prefix + "/offers/" + offer.id + "/room/";
  useEffect(() => {
    roomRef.current = room;
    changedRef.current = onChanged;
    draftRef.current = onDraft;
    onOpenContextRef.current = onOpenContext;
  });
  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
    };
  }, []);
  useEffect(() => {
    const hidden = () => {
      if (document.visibilityState !== "visible") olderRequest.current?.abort();
    };
    document.addEventListener("visibilitychange", hidden);
    return () => {
      olderRequest.current?.abort();
      document.removeEventListener("visibilitychange", hidden);
    };
  }, []);
  const metricsAccess = side === "business" ? room?.metrics_access || offer.access : undefined;
  useEffect(() => {
    if (!metricsAccess) return;
    const erase = () => {
      const previous = roomRef.current;
      if (!previous?.publication) return;
      const next = {
        ...previous,
        publication: { ...previous.publication, metrics: {}, metrics_at: null },
      };
      roomRef.current = next;
      setRoom(next);
    };
    if (["LOCKED", "EXPIRED"].includes(metricsAccess.state)) {
      erase();
      return;
    }
    if (metricsAccess.state !== "ACTIVE" || !metricsAccess.expires_at) return;
    const timer = setTimeout(
      erase,
      Math.min(2147483647, Math.max(0, Date.parse(metricsAccess.expires_at) - Date.now())),
    );
    return () => clearTimeout(timer);
  }, [metricsAccess?.state, metricsAccess?.expires_at, room?.publication?.metrics_at]);
  useEffect(() => {
    currentDraft.current = { text, files, pending, reply };
    draftRef.current?.(currentDraft.current);
  }, [text, files, pending, reply]);
  useEffect(() => {
    onReady?.(room && !reconciling ? offer.id : "");
    return () => onReady?.("");
  }, [room !== undefined, reconciling, offer.id, onReady]);

  const load = useCallback(
    async (signal: AbortSignal) => {
      if (!activeRef.current || reconcilingRef.current || actingRef.current || sendingRef.current)
        return;
      const version = mutationVersion.current;
      let cursor = roomRef.current?.messages.at(-1)?.id || 0;
      const contextAfter = cursor;
      let contextChanged = false;
      let summaryChanged = false;
      for (;;) {
        const requestedRoom = roomRef.current;
        const params = new URLSearchParams({ history: "paged" });
        if (cursor) params.set("after", String(cursor));
        if (requestedRoom && cursor === contextAfter) params.set("include_context", "0");
        const data = await matchingApi<{ room: Room }>(
          `${endpoint}?${params}`,
          undefined,
          undefined,
          signal,
        );
        if (!activeRef.current || signal.aborted || version !== mutationVersion.current) return;
        // Search/context navigation can update messages while this request is pending.
        const previous = roomRef.current;
        if (!previous) {
          lastReadRef.current = data.room.last_read;
          markedRef.current = data.room.last_read;
        }
        const fresh = data.room.messages.filter(
          (message) => !previous?.messages.some((old) => old.id === message.id),
        );
        if (
          previous &&
          !nearBottomRef.current &&
          fresh.some((message) => !message.mine && message.id > previous.last_id)
        )
          setHasNew(true);
        summaryChanged ||= !!fresh.length || (!!previous && previous.unread !== data.room.unread);
        contextChanged ||=
          !!previous &&
          (fresh.some((message) => message.kind !== "TEXT") ||
            previous.progress !== data.room.progress ||
            previous.open !== data.room.open ||
            JSON.stringify(previous.actions) !== JSON.stringify(data.room.actions));
        const messages = previous
          ? mergeRoomMessages(previous.messages, data.room.messages)
          : data.room.messages;
        const next = mergeRoomContext(
          {
            ...previous,
            ...data.room,
            messages,
            has_more: previous?.has_more ?? data.room.has_more,
          },
          {
            briefs: [...(previous?.briefs || []), ...(data.room.briefs || [])],
            submissions: [...(previous?.submissions || []), ...(data.room.submissions || [])],
            history: data.room.history ?? previous?.history,
          },
        );
        roomRef.current = next;
        setRoom(next);
        setError("");
        const fetched = data.room.messages.at(-1)?.id || 0;
        if (!cursor || !fetched || !(data.room.has_newer ?? fetched < data.room.last_id)) break;
        cursor = fetched;
      }
      if (contextChanged) {
        const data = await matchingApi<{ room: Room }>(
          `${endpoint}?history=paged&after=${contextAfter}`,
          undefined,
          undefined,
          signal,
        );
        if (signal.aborted || version !== mutationVersion.current || !activeRef.current) return;
        const previous = roomRef.current!;
        const messages = mergeRoomMessages(previous.messages, data.room.messages);
        const next = mergeRoomContext(
          { ...previous, ...data.room, messages, has_more: previous.has_more },
          {
            briefs: [...(previous.briefs || []), ...(data.room.briefs || [])],
            submissions: [...previous.submissions, ...data.room.submissions],
            history: data.room.history ?? previous.history,
          },
        );
        roomRef.current = next;
        setRoom(next);
        await changedRef.current?.();
      } else if (summaryChanged) await changedRef.current?.(`offer:${offer.id}`);
    },
    [endpoint, offer.id],
  );

  useEffect(() => {
    const loop = startVisibleRefresh(load, {
      interval: () => (streamLive.current ? 60000 : 15000),
      onSuccess: () => setLive(true),
      onError: (error) => {
        if (!activeRef.current) return;
        setLive(false);
        setError((error as Error).message);
        if (
          error instanceof ApiError &&
          ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "NOT_FOUND", "ACCESS_DENIED"].includes(
            error.code,
          )
        ) {
          roomRef.current = undefined;
          setRoom(undefined);
          void changedRef.current?.(`offer:${offer.id}`).catch(() => {});
        }
      },
    });
    refreshRef.current = loop.request;
    return () => {
      refreshRef.current = undefined;
      loop.stop();
    };
  }, [load, offer.id]);

  // SSE는 변경 신호만 전달하고 같은 조정기가 증분·읽음·재연결 조회를 정리한다.
  useEffect(() => {
    if (!room) return;
    let source: EventSource | undefined;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    const recover = () => {
      watchdog.clear();
      source?.close();
      source = undefined;
      streamLive.current = false;
      setLive(false);
      void refreshRef.current?.();
      clearTimeout(reconnect);
      reconnect = setTimeout(connect, Math.min(30000, 1000 * 2 ** Math.min(failures++, 5)));
    };
    const watchdog = startStreamWatchdog(recover);
    const connect = () => {
      clearTimeout(reconnect);
      watchdog.clear();
      source?.close();
      source = undefined;
      streamLive.current = false;
      if (document.visibilityState !== "visible") return;
      source = new EventSource(
        "/api/" + endpoint + "events/?after=" + (roomRef.current?.messages.at(-1)?.id || 0),
      );
      const connection = source;
      const heartbeat = () => {
        if (source === connection) {
          failures = 0;
          watchdog.touch();
          streamLive.current = true;
        }
      };
      source.onopen = () => {
        if (source !== connection) return;
        heartbeat();
        setLive(true);
        void refreshRef.current?.();
      };
      source.onmessage = (event) => {
        if (source !== connection) return;
        heartbeat();
        try {
          if (Number(JSON.parse(event.data).id) <= (roomRef.current?.messages.at(-1)?.id || 0))
            return;
        } catch {}
        void refreshRef.current?.();
      };
      source.addEventListener("heartbeat", heartbeat);
      source.addEventListener("refresh", () => {
        if (source === connection) {
          heartbeat();
          void refreshRef.current?.();
        }
      });
      source.onerror = () => {
        if (source === connection) recover();
      };
      source.addEventListener("close", () => {
        if (source === connection) recover();
      });
    };
    connect();
    document.addEventListener("visibilitychange", connect);
    return () => {
      watchdog.stop();
      clearTimeout(reconnect);
      source?.close();
      source = undefined;
      streamLive.current = false;
      document.removeEventListener("visibilitychange", connect);
    };
  }, [room !== undefined, endpoint]);

  const markVisibleRead = useCallback(() => {
    const host = scrollRef.current;
    if (
      !host ||
      readBusy.current ||
      document.visibilityState !== "visible" ||
      document.querySelector('dialog[open][aria-modal="true"]') ||
      host.closest("[inert]")
    )
      return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = markedRef.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach((node) => {
      const rect = node.getBoundingClientRect();
      if (rect.bottom <= bounds.bottom + 1 && rect.bottom > bounds.top)
        last = Math.max(last, Number(node.dataset.messageId));
    });
    if (last <= markedRef.current) return;
    readBusy.current = true;
    void matchingApi(endpoint + "read/", csrf, { last_read_id: last })
      .then(() => {
        markedRef.current = Math.max(markedRef.current, last);
        void changedRef.current?.(`offer:${offer.id}`).catch(() => {});
      })
      .catch(() => {})
      .finally(() => {
        readBusy.current = false;
      });
  }, [endpoint, csrf, offer.id]);

  useLayoutEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    if (olderAnchor.current) {
      node.scrollTop = olderAnchor.current.top + node.scrollHeight - olderAnchor.current.height;
      olderAnchor.current = null;
    } else if (nearBottomRef.current) {
      node.scrollTop = node.scrollHeight;
      setHasNew(false);
    }
    markVisibleRead();
  }, [room?.messages.length, markVisibleRead]);
  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    const observer = createResizeObserver(() => {
      if (nearBottomRef.current) node.scrollTop = node.scrollHeight;
      markVisibleRead();
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [room !== undefined, markVisibleRead]);
  useEffect(() => {
    const mark = () => markVisibleRead();
    const frame = requestAnimationFrame(mark);
    document.addEventListener("visibilitychange", mark);
    window.addEventListener("focus", mark);
    const timer = setInterval(mark, 3000);
    return () => {
      cancelAnimationFrame(frame);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", mark);
      window.removeEventListener("focus", mark);
    };
  }, [markVisibleRead, form, contextPanel]);

  useEffect(() => {
    const end = (event: Event) => {
      if ((event as CustomEvent<string>).detail !== offer.id || !roomRef.current) return;
      mutationVersion.current++;
      reconcilingRef.current = false;
      setReconciling(false);
      roomRef.current = { ...roomRef.current, open: false, can_send: false, actions: [] };
      setRoom(roomRef.current);
      setForm("");
    };
    const reconcile = (event: Event) => {
      const detail = (event as CustomEvent<{ id: string; locked: boolean; room?: Room }>).detail;
      if (detail.id !== offer.id) return;
      mutationVersion.current++;
      reconcilingRef.current = detail.locked;
      setReconciling(detail.locked);
      if (detail.locked) setForm("");
      if (detail.room) {
        roomRef.current = {
          ...detail.room,
          messages: mergeRoomMessages(roomRef.current?.messages || [], detail.room.messages),
        };
        setRoom(roomRef.current);
      }
    };
    window.addEventListener("porturun:room-ended", end);
    window.addEventListener("porturun:room-reconciling", reconcile);
    return () => {
      window.removeEventListener("porturun:room-ended", end);
      window.removeEventListener("porturun:room-reconciling", reconcile);
    };
  }, [offer.id]);

  function openDetail(key: string, id: number | null = null) {
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    guardNavigation(() => openDetailUnchecked(key, id, origin));
  }
  function openDetailUnchecked(key: string, id: number | null, origin: HTMLElement | null) {
    if (actingRef.current || reconcilingRef.current) return;
    records.current?.close();
    detailOrigin.current = origin;
    onOpenContextRef.current?.();
    setTarget(id);
    setForm(key === "manage" || key === "overview" ? "" : key);
    setError("");
    const current = roomRef.current;
    if (
      id &&
      current &&
      ((key === "brief" && !briefById(current, id)) ||
        (["review", "submission"].includes(key) &&
          !current.submissions.some((row) => row.id === id)))
    ) {
      void loadContext(
        new URLSearchParams({
          brief_before: "0",
          submission_before: "0",
          [key === "brief" ? "brief_id" : "submission_id"]: String(id),
        }),
        false,
      );
    }
  }
  async function loadContext(params: URLSearchParams, advance: boolean) {
    const version = mutationVersion.current;
    setBusy(true);
    try {
      params.set("context_only", "1");
      const data = await matchingApi<{ context?: RoomContext; room?: Room }>(
        `${endpoint}?${params}`,
      );
      if (!activeRef.current || version !== mutationVersion.current || !roomRef.current) return;
      const context = data.context ?? data.room;
      if (!context) throw new Error("작업 기록을 불러오지 못했습니다. 다시 시도해 주세요.");
      const next = mergeRoomContext(roomRef.current, {
        ...context,
        history: advance ? context.history : roomRef.current.history,
      });
      roomRef.current = next;
      setRoom(next);
    } catch (e) {
      if (activeRef.current && version === mutationVersion.current) setError((e as Error).message);
    } finally {
      if (activeRef.current) setBusy(false);
    }
  }
  const historyButton =
    room?.history && (room.history.brief_before || room.history.submission_before) ? (
      <button
        type="button"
        className="button quiet"
        disabled={busy || reconciling}
        onClick={() =>
          void loadContext(
            new URLSearchParams({
              brief_before: String(room.history?.brief_before ?? 0),
              submission_before: String(room.history?.submission_before ?? 0),
            }),
            true,
          )
        }
      >
        {busy ? "기록을 불러오는 중…" : "이전 작업 기록 더 보기"}
      </button>
    ) : null;
  useImperativeHandle(
    actionRef,
    () => ({
      closeDetails() {
        if (!actingRef.current) {
          records.current?.close();
          setForm("");
        }
      },
      openAction(key) {
        if (!room || actingRef.current || reconcilingRef.current) return false;
        if (key === "overview" || key === "manage") {
          openDetail(key);
          return true;
        }
        if (key === "submit_work") {
          if (!room.actions.some((action) => action === "submit_plan" || action === "submit_draft"))
            return false;
          openDetail(key);
          return true;
        }
        const action = key;
        if (!room.actions.includes(action) || !ACTION_LABELS[action]) return false;
        openDetail(action, action === "review" ? (reviewTarget(room)?.id ?? null) : null);
        return true;
      },
    }),
    [room],
  );

  async function act(action: string, data: Record<string, unknown> = {}) {
    if (actingRef.current || reconcilingRef.current) return;
    mutationVersion.current += 1;
    actingRef.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await matchingApi<{ room: Room }>(endpoint + "progress/", csrf, {
        action,
        ...data,
        history: "paged",
      });
      const previous = roomRef.current;
      const messages = mergeRoomMessages(previous?.messages || [], result.room.messages);
      const next = mergeRoomContext(
        {
          ...result.room,
          messages,
          has_more: previous?.has_more ?? result.room.has_more,
        },
        {
          briefs: [...(previous?.briefs || []), ...(result.room.briefs || [])],
          submissions: [...(previous?.submissions || []), ...result.room.submissions],
          history: result.room.history ?? previous?.history,
        },
      );
      roomRef.current = next;
      setRoom(next);
      // 반영 체크는 검수 화면에서 계속 작업할 수 있다.
      if (action !== "resolve_comment") {
        setForm("");
        onCloseContext?.();
      }
      void changedRef.current?.().catch(() => {});
    } catch (e) {
      setError((e as Error).message);
    } finally {
      actingRef.current = false;
      setBusy(false);
    }
  }
  async function send(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (
      sendingRef.current ||
      reconcilingRef.current ||
      uploading ||
      (!pending &&
        (roomRef.current?.can_send === false ||
          !(roomRef.current?.conversation_open ?? roomRef.current?.open) ||
          (!text.trim() && !files.length)))
    )
      return;
    const message = prepareMessage(
      pending,
      text,
      files.map((item) => item.id),
      () => crypto.randomUUID(),
      reply?.id,
    );
    mutationVersion.current += 1;
    sendingRef.current = true;
    setSending(true);
    setPending(message);
    setSendError("");
    draftRef.current?.({ text, files, pending: message, reply });
    try {
      const result = await matchingApi<{ message: RoomMessage }>(
        endpoint + "messages/",
        csrf,
        message,
      );
      const previous = roomRef.current;
      if (previous) {
        const messages = mergeRoomMessages(previous.messages, [result.message]);
        const next = {
          ...previous,
          messages,
          last_id: Math.max(previous.last_id, result.message.id),
        };
        nearBottomRef.current = true;
        roomRef.current = next;
        setRoom(next);
      }
      setText("");
      setReply(null);
      setFiles([]);
      setPending(null);
      setAttachmentError("");
      draftRef.current?.({ text: "", files: [], pending: null });
      void changedRef.current?.(`offer:${offer.id}`).catch(() => {});
    } catch (e) {
      // 명시적인 입력 거절만 편집을 허용한다. 응답 유실은 같은 키로 결과를 확인한다.
      if (
        e instanceof ApiError &&
        ["VALIDATION_ERROR", "INVALID_REQUEST", "CSRF_EXPIRED"].includes(e.code)
      )
        setPending(null);
      setSendError((e as Error).message);
    } finally {
      sendingRef.current = false;
      setSending(false);
      void refreshRef.current?.();
    }
  }
  async function uploadFile(upload: File) {
    if (!upload || reconcilingRef.current || files.length >= 5 || uploading || pending) return;
    if (upload.size > 10 * 1024 * 1024) {
      setAttachmentError("10MB 이하의 파일을 첨부해 주세요.");
      return;
    }
    setUploading(true);
    setAttachmentError("");
    try {
      const data = new FormData();
      data.append("file", upload);
      const result = await matchingApi<{ file: RoomFile }>(endpoint + "files/", csrf, data);
      if (!activeRef.current) return;
      const nextDraft = {
        ...currentDraft.current,
        files: [...currentDraft.current.files, result.file],
      };
      currentDraft.current = nextDraft;
      draftRef.current?.(nextDraft);
      setFiles((previous) => [...previous, result.file]);
    } catch (e) {
      if (activeRef.current) setAttachmentError((e as Error).message);
    } finally {
      if (activeRef.current) setUploading(false);
    }
  }
  async function loadOlder() {
    const first = roomRef.current?.messages[0];
    const node = scrollRef.current;
    if (!first || !node || busy) return;
    const controller = new AbortController();
    olderRequest.current?.abort();
    olderRequest.current = controller;
    setBusy(true);
    setError("");
    try {
      const data = await matchingApi<{ room: Room }>(
        endpoint + "?include_context=0&before=" + first.id,
        undefined,
        undefined,
        controller.signal,
      );
      if (controller.signal.aborted || !activeRef.current || !roomRef.current) return;
      olderAnchor.current = { height: node.scrollHeight, top: node.scrollTop };
      const previous = roomRef.current!;
      const messages = mergeRoomMessages(data.room.messages, previous.messages);
      const next = { ...previous, messages, has_more: data.room.has_more };
      roomRef.current = next;
      setRoom(next);
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      if (olderRequest.current === controller) olderRequest.current = undefined;
      if (activeRef.current) setBusy(false);
    }
  }
  const fileHref = (id: string) => "/api/" + endpoint + "files/" + id + "/";
  // Keep the header mounted as room data arrives so an open menu retains focus.
  if (!room)
    return (
      <section className="collab-room chat-room" aria-label="채팅방">
        <div className="chat-conversation">
          {header}
          {notice}
          <div className="chat-room-loading">
            {error ? (
              <div role="alert" className="notice">
                <p>{error}</p>
                <button
                  className="button quiet"
                  onClick={() => {
                    setError("");
                    void refreshRef.current?.();
                  }}
                >
                  다시 불러오기
                </button>
              </div>
            ) : (
              <ChatRoomLoading />
            )}
          </div>
        </div>
        <ChatDetailPanel
          open={contextOpen}
          title="협업 관리"
          onClose={() => onCloseContext?.()}
          autosave
        >
          <section className="management-section">
            <h3>{error ? "대화를 불러오지 못했습니다" : "대화 정보 확인 중"}</h3>
            <p className="small-muted">
              {error
                ? "다시 불러오기를 눌러 현재 대화를 확인해 주세요."
                : "현재 대화와 협업 조건을 확인하고 있습니다."}
            </p>
          </section>
        </ChatDetailPanel>
      </section>
    );
  const firstUnread = room.messages.find((item) => !item.mine && item.id > lastReadRef.current)?.id;
  const conversationOpen = room.conversation_open ?? room.open;
  const blocked = room.can_send === false || !conversationOpen;
  const selectedBrief = target ? briefById(room, target) : room.brief;
  const displayedRoom =
    form === "brief" || form === "acknowledge_brief"
      ? {
          ...room,
          brief: selectedBrief || null,
          submissions: [],
          publication: null,
          settlement: null,
        }
      : form === "confirm_settlement"
        ? { ...room, brief: null, submissions: [], publication: null }
        : target && ["review", "submission"].includes(form)
          ? {
              ...room,
              brief: null,
              submissions: room.submissions.filter((item) => item.id === target),
              publication: null,
              settlement: null,
            }
          : room;
  return (
    <section className="collab-room chat-room" aria-label="채팅방">
      <div className="chat-conversation">
        {header}
        {notice}
        {room.record_tools ? (
          <ChatRecords
            thread={"offer:" + offer.id}
            prefix={prefix}
            csrf={csrf}
            fileHref={fileHref}
            actionRef={records}
            onOpenChange={changeRecordsOpen}
            archive={
              room.personal_archive
                ? {
                    archived: !!room.archived,
                    canArchive: true,
                    onChanged: (archived) => {
                      mutationVersion.current++;
                      const current = roomRef.current;
                      if (current) {
                        const next = { ...current, archived };
                        roomRef.current = next;
                        setRoom(next);
                      }
                    },
                  }
                : undefined
            }
            onSubmission={(id) => openDetail("submission", id)}
            onJump={(messages, id, hasOlder) => {
              nearBottomRef.current = false;
              const current = roomRef.current;
              if (!current) return;
              const window = mergeMessageWindow(current.messages, messages, historyGap);
              setHistoryGap(window.gapAfter);
              const next = {
                ...current,
                messages: window.messages,
                has_more: hasOlder || current.has_more,
              };
              roomRef.current = next;
              setRoom(next);
              requestAnimationFrame(() => {
                // A newly opened task owns focus; a completed quote jump must not steal it.
                if (document.querySelector(".chat-detail-panel--task[open]")) return;
                const node = scrollRef.current?.querySelector<HTMLElement>(
                  `[data-message-id="${id}"]`,
                );
                node?.scrollIntoView({ block: "center" });
                node?.focus({ preventScroll: true });
              });
            }}
          />
        ) : null}
        {room.followup_at ? (
          <div className="notice">
            <p role="status">협업 완료 · 후속 대화 가능. 확정한 협업 기록은 유지됩니다.</p>
            {room.new_proposal_target ? (
              <a
                className="button quiet"
                href={
                  side === "business"
                    ? productTabPath("advertiser", "creators") +
                      "?creator=" +
                      room.new_proposal_target.channel_id
                    : productTabPath("creator", "market") +
                      "?advertiser=" +
                      room.new_proposal_target.advertiser_id +
                      "&proposal_channel=" +
                      room.new_proposal_target.channel_id
                }
              >
                새 협업 제안
              </a>
            ) : null}
          </div>
        ) : null}
        {!live ? (
          <p className="chat-connection" role="status">
            연결을 복구하고 있습니다. 대화는 자동으로 다시 불러옵니다.
          </p>
        ) : null}
        {error && !form ? (
          <div role="alert" className="notice chat-error">
            {error}
          </div>
        ) : null}
        <div
          className="room-messages ph-no-capture"
          ref={scrollRef}
          aria-label="대화 내역"
          onScroll={() => {
            if (scrollRef.current) nearBottomRef.current = isNearBottom(scrollRef.current);
            if (nearBottomRef.current) setHasNew(false);
            markVisibleRead();
          }}
        >
          {room.has_more ? (
            <button
              type="button"
              className="room-older"
              disabled={busy || reconciling}
              onClick={() => void loadOlder()}
            >
              이전 메시지 더 보기
            </button>
          ) : null}
          {room.messages.map((message, index) => (
            <div className="chat-entry" tabIndex={-1} data-message-id={message.id} key={message.id}>
              {!index ||
              messageDate(message.created_at) !==
                messageDate(room.messages[index - 1].created_at) ? (
                <p className="chat-date">{messageDate(message.created_at)}</p>
              ) : null}
              {room.followup_at &&
              message.created_at > room.followup_at &&
              (!index || room.messages[index - 1].created_at <= room.followup_at) ? (
                <div className="room-unread-divider" role="separator">
                  <span>협업 완료 후 대화</span>
                </div>
              ) : null}
              {historyGap === message.id ? (
                <button className="room-older" onClick={() => records.current?.jump(historyGap)}>
                  이후 메시지 불러오기
                </button>
              ) : null}
              <RoomEntry
                message={message}
                room={room}
                onOpen={openDetail}
                unreadMarker={firstUnread === message.id}
                peerUnread={message.mine && message.id > room.peer_last_read}
                fileHref={fileHref}
                onReply={
                  room.record_tools && conversationOpen && !pending && !sending && !reconciling
                    ? (message) => {
                        setReply({
                          id: message.id,
                          side: message.side,
                          text: message.text.slice(0, 160) || "첨부 자료",
                        });
                        scrollRef.current?.parentElement
                          ?.querySelector<HTMLTextAreaElement>("textarea")
                          ?.focus();
                      }
                    : undefined
                }
                onJump={(id) => records.current?.jump(id)}
              />
            </div>
          ))}
          {!room.messages.length ? (
            <EmptyState
              title="여기서 대화를 시작하세요"
              description="궁금한 점을 묻고, 협업 내용을 함께 조율해 보세요."
            />
          ) : null}
        </div>
        {hasNew ? (
          <button
            type="button"
            className="chat-new-message"
            onClick={() => {
              nearBottomRef.current = true;
              scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
              setHasNew(false);
            }}
          >
            <ChatIcon name="down" />새 메시지
          </button>
        ) : null}
        <span className="sr-only" role="status">
          {hasNew ? "새 메시지가 도착했습니다. 새 메시지 버튼으로 이동할 수 있습니다." : ""}
        </span>
        {reply ? (
          <div className="chat-reply-preview">
            <small>{SIDE_LABELS[reply.side]}에게 답장</small>
            <p>{reply.text}</p>
            <button
              className="button quiet"
              disabled={!!pending || sending}
              onClick={() => setReply(null)}
            >
              인용 취소
            </button>
          </div>
        ) : null}
        <ChatComposer
          text={text}
          onTextChange={setText}
          onSend={() => void send()}
          open={conversationOpen}
          blocked={blocked || reconciling}
          reason={
            reconciling
              ? "처리 결과를 확인한 뒤 대화를 이어갈 수 있습니다."
              : room.send_block_reason
          }
          sending={sending || reconciling}
          pending={!!pending}
          uploading={uploading}
          attachmentError={attachmentError}
          error={sendError}
          onClearError={() => setSendError("")}
          files={files}
          onAttach={(file) => void uploadFile(file)}
          onRemove={(id) => setFiles((previous) => previous.filter((file) => file.id !== id))}
        />
      </div>
      {!recordsOpen && (form || contextPanel) ? (
        <ChatDetailPanel
          presentation={form ? "task" : "summary"}
          returnFocus={form ? detailOrigin.current : undefined}
          open={!!form || contextOpen}
          busy={busy || reconciling}
          title="협업 관리"
          formKey={`${offer.id}:${form}:${target ?? ""}`}
          onClose={() => {
            if (!busy) {
              setForm("");
              setError("");
              onCloseContext?.();
            }
          }}
        >
          {form ? (
            <div className="management-subheading">
              <button
                className="button quiet"
                type="button"
                disabled={busy || reconciling}
                onClick={() =>
                  guardNavigation(() => {
                    setForm("");
                    setError("");
                  })
                }
              >
                ← 협업 정보
              </button>
              <h3>{ACTION_LABELS[form] || "협업 상세"}</h3>
            </div>
          ) : null}
          {error ? (
            <div role="alert" className="notice">
              {error}
            </div>
          ) : null}
          {form === "submit_work" ? (
            <section className="management-section">
              {room.actions.includes("submit_draft") ? (
                <SubmitForm
                  kind="DRAFT"
                  busy={busy || reconciling}
                  onSubmit={(data) => void act("submit_work", { kind: "DRAFT", ...data })}
                />
              ) : null}
              {room.actions.includes("submit_plan") ? (
                <details className="room-optional-fields">
                  <DisclosureSummary>기획안을 먼저 공유할까요? (선택)</DisclosureSummary>
                  <p className="small-muted">상대와 기획안을 먼저 검토하기로 했다면 이용하세요.</p>
                  <button
                    type="button"
                    className="button quiet"
                    disabled={busy || reconciling}
                    onClick={() => openDetail("submit_plan")}
                  >
                    기획안 제출
                  </button>
                </details>
              ) : null}
            </section>
          ) : null}
          {form === "share_brief" ? (
            <BriefForm
              initial={room.brief}
              busy={busy || reconciling}
              onSubmit={(data) => void act("share_brief", data)}
            />
          ) : null}
          {form === "submit_plan" || form === "submit_draft" ? (
            <>
              <details className="room-optional-fields">
                <DisclosureSummary>제작 가이드·이전 제출물</DisclosureSummary>
                <RoomState
                  room={{
                    ...room,
                    submissions: room.submissions.filter(
                      (row) => row.kind === (form === "submit_plan" ? "PLAN" : "DRAFT"),
                    ),
                    publication: null,
                    settlement: null,
                    actions: [],
                  }}
                  side={side}
                  busy={busy || reconciling}
                  onAct={act}
                  expanded
                  showChecks={false}
                />
                {historyButton}
              </details>
              <SubmitForm
                key={form}
                kind={form === "submit_plan" ? "PLAN" : "DRAFT"}
                busy={busy || reconciling}
                onSubmit={(data) =>
                  void act("submit_work", {
                    kind: form === "submit_plan" ? "PLAN" : "DRAFT",
                    ...data,
                  })
                }
              />
              {form === "submit_draft" && room.actions.includes("submit_plan") ? (
                <details className="room-optional-fields">
                  <DisclosureSummary>기획안을 먼저 공유할까요? (선택)</DisclosureSummary>
                  <p className="small-muted">기획안 사전 검토를 협의한 경우에만 제출하세요.</p>
                  <button
                    type="button"
                    className="button quiet"
                    onClick={() => openDetail("submit_plan")}
                  >
                    기획안 제출
                  </button>
                </details>
              ) : null}
            </>
          ) : null}
          {form === "report_live" ? (
            <LiveForm
              initial={room.publication}
              busy={busy || reconciling}
              onSubmit={(data) => void act("report_live", data)}
            />
          ) : null}
          {form === "verify_live" ? (
            <>
              <RoomState
                showChecks={false}
                room={{ ...room, brief: null, submissions: [], settlement: null }}
                side={side}
                busy={busy || reconciling}
                onAct={act}
                expanded
              />
              <VerifyForm
                busy={busy || reconciling}
                onSubmit={(data) => void act("verify_live", data)}
              />
            </>
          ) : null}
          {form === "report_settlement" ? (
            <SettleForm
              busy={busy || reconciling}
              onSubmit={(data) => void act("report_settlement", data)}
            />
          ) : null}
          {[
            "overview",
            "review",
            "submission",
            "brief",
            "acknowledge_brief",
            "confirm_settlement",
          ].includes(form) ? (
            <>
              <RoomState
                room={displayedRoom}
                side={side}
                busy={busy || reconciling}
                onAct={act}
                onOpen={openDetail}
                currentBriefId={room.brief?.id}
                expanded
              />
              {!target ? historyButton : null}
              {["acknowledge_brief", "confirm_settlement"].includes(form) &&
              room.actions.includes(form) ? (
                <button
                  className="button primary"
                  disabled={busy || reconciling}
                  onClick={() =>
                    void act(
                      form,
                      form === "acknowledge_brief" ? { version: room.brief?.version } : {},
                    )
                  }
                >
                  {ACTION_LABELS[form]}
                </button>
              ) : null}
              {form === "brief" &&
              selectedBrief?.id === room.brief?.id &&
              room.actions.includes("acknowledge_brief") ? (
                <button
                  className="button primary"
                  disabled={busy || reconciling}
                  onClick={() => void act("acknowledge_brief", { version: selectedBrief?.version })}
                >
                  이 가이드 확인
                </button>
              ) : null}
              {form === "overview" &&
              !room.brief &&
              !room.submissions.length &&
              !room.publication &&
              !room.settlement ? (
                <EmptyState
                  title="협업 기록이 쌓이는 공간이에요"
                  description="최종 조건을 확정하면 가이드 전달과 제작을 시작할 수 있습니다."
                />
              ) : null}
            </>
          ) : null}
          {!form ? (
            <>
              {typeof contextPanel?.content === "function"
                ? contextPanel.content(room)
                : contextPanel?.content}
              <details className="management-section">
                <DisclosureSummary>진행 기록</DisclosureSummary>
                <RoomState
                  room={room}
                  side={side}
                  busy={busy || reconciling}
                  onAct={act}
                  onOpen={openDetail}
                  currentBriefId={room.brief?.id}
                  showReviewActions={false}
                  expanded
                />
                {historyButton}
                {!room.brief &&
                !room.submissions.length &&
                !room.publication &&
                !room.settlement ? (
                  <p className="small-muted">
                    제작이 시작되면 가이드와 제출·검수 기록이 여기에 표시됩니다.
                  </p>
                ) : null}
              </details>
              <details className="management-section">
                <DisclosureSummary>문의·신고</DisclosureSummary>
                <ReportButton offerId={offer.id} side={side} csrf={csrf} />
              </details>
            </>
          ) : null}
        </ChatDetailPanel>
      ) : null}
    </section>
  );
}

function RoomEntry({
  message,
  room,
  onOpen,
  unreadMarker,
  peerUnread,
  fileHref,
  onReply,
  onJump,
}: {
  message: RoomMessage;
  room: Room;
  onOpen: (key: string, id?: number | null) => void;
  unreadMarker: boolean;
  peerUnread: boolean;
  fileHref: (id: string) => string;
  onReply?: (message: RoomMessage) => void;
  onJump?: (id: number) => void;
}) {
  const files = messageFiles(message);
  const content = (
    <>
      {unreadMarker ? <UnreadDivider /> : null}
      {message.kind === "SYSTEM" ? (
        <div className="room-system">
          <p>{message.text}</p>
          <MessageTime value={message.created_at} />
        </div>
      ) : message.kind === "CARD" ? (
        <div className={`room-card-entry${message.mine ? " mine" : ""}`}>
          <CardMessage message={message} room={room} onOpen={onOpen} />
          <div className="chat-card-meta">
            <span>{SIDE_LABELS[message.side]}</span>
            <MessageTime value={message.created_at} unread={peerUnread} />
          </div>
        </div>
      ) : (
        <ChatBubble
          message={message}
          files={files}
          fileHref={fileHref}
          unread={peerUnread}
          onReply={onReply}
          onJump={onJump}
        />
      )}
    </>
  );
  return content;
}

function CardMessage({
  message,
  room,
  onOpen,
}: {
  message: RoomMessage;
  room: Room;
  onOpen: (key: string, id?: number | null) => void;
}) {
  const card = typeof message.payload.card === "string" ? message.payload.card : "";
  const url = typeof message.payload.url === "string" ? safeExternalUrl(message.payload.url) : null;
  const submission = room.submissions.find((item) => item.id === message.payload.submission_id);
  const brief = briefById(room, message.payload.brief_id);
  const required = submission?.comments.filter((item) => item.kind === "REQUIRED").length || 0;
  return (
    <div
      className={"room-card card-" + (card || "note")}
      onClickCapture={(event) => {
        // Safari도 상세를 연 버튼으로 포커스를 돌려줄 수 있도록 클릭 출처를 남긴다.
        (event.target as HTMLElement)
          .closest<HTMLButtonElement>("button")
          ?.focus({ preventScroll: true });
      }}
    >
      <span className="chat-card-kind">
        {card === "brief"
          ? "제작 가이드"
          : card === "submission"
            ? "제작물 제출"
            : card === "review"
              ? "검수 결과"
              : "협업 기록"}
      </span>
      <p>{message.text}</p>
      {submission ? (
        <>
          <Badge
            tone={
              submission.status === "APPROVED"
                ? "success"
                : submission.status === "CHANGES_REQUESTED"
                  ? "warn"
                  : "info"
            }
          >
            {submission.status_label}
          </Badge>
          {card === "review" ? (
            <small>
              필수 수정 {required} · 전체 의견 {submission.comments.length}
            </small>
          ) : null}
          <button
            type="button"
            className="button quiet"
            onClick={() => onOpen("submission", submission.id)}
          >
            {card === "review"
              ? "검수 의견 보기"
              : room.actions.includes("review") && submission.status === "SUBMITTED"
                ? "검수하기"
                : "제출물 보기"}
          </button>
        </>
      ) : null}
      {!submission && typeof message.payload.submission_id === "number" ? (
        <button
          type="button"
          className="button quiet"
          onClick={() => onOpen("submission", message.payload.submission_id as number)}
        >
          {card === "review" ? "검수 의견 보기" : "제출물 보기"}
        </button>
      ) : null}
      {brief || typeof message.payload.brief_id === "number" ? (
        <button
          type="button"
          className="button quiet"
          onClick={() => onOpen("brief", brief?.id ?? (message.payload.brief_id as number))}
        >
          {brief ? `가이드 v${brief.version} 보기` : "이전 가이드 보기"}
        </button>
      ) : null}
      {url ? (
        <a className="button quiet" href={url} target="_blank" rel="noreferrer">
          링크 열기 ↗
        </a>
      ) : null}
      {!submission &&
      !brief &&
      !url &&
      typeof message.payload.submission_id !== "number" &&
      typeof message.payload.brief_id !== "number" ? (
        <button type="button" className="button quiet" onClick={() => onOpen("overview")}>
          진행 기록 보기
        </button>
      ) : null}
    </div>
  );
}

function RoomState({
  room,
  side,
  busy,
  onAct,
  onOpen,
  currentBriefId,
  expanded = false,
  showChecks = true,
  showReviewActions = true,
}: {
  room: Room;
  side: "business" | "creator";
  busy: boolean;
  onAct: (action: string, data?: Record<string, unknown>) => void;
  onOpen?: (action: string) => void;
  currentBriefId?: number;
  expanded?: boolean;
  showChecks?: boolean;
  showReviewActions?: boolean;
}) {
  const { brief, submissions, publication, settlement } = room;
  if (!brief && !submissions.length && !publication && !settlement) return null;
  const orderedSubmissions = [...submissions].sort((a, b) => b.version - a.version || b.id - a.id);
  const latestSubmissions = orderedSubmissions.filter(
    (submission, index) =>
      orderedSubmissions.findIndex((item) => item.kind === submission.kind) === index,
  );
  const olderSubmissions = orderedSubmissions.filter(
    (submission) => !latestSubmissions.includes(submission),
  );
  const canResolve =
    showReviewActions && side === "creator" && room.actions.includes("resolve_comment");
  const canReview = showReviewActions && side === "business" && room.actions.includes("review");
  return (
    <details className="room-state" open={expanded || undefined}>
      <DisclosureSummary>진행 현황 · {room.progress_label}</DisclosureSummary>
      {brief ? (
        <section className="state-block">
          <h4>
            제작 가이드 v{brief.version}{" "}
            {brief.acknowledged_at ? (
              <Badge tone="success">확인됨</Badge>
            ) : (
              <Badge tone="warn">확인 대기</Badge>
            )}
          </h4>
          <dl className="state-fields">
            <div>
              <dt>소구 포인트</dt>
              <dd>{brief.key_points}</dd>
            </div>
            {brief.required ? (
              <div>
                <dt>필수 포함</dt>
                <dd>{brief.required}</dd>
              </div>
            ) : null}
            {brief.forbidden ? (
              <div>
                <dt>금지 표현</dt>
                <dd>{brief.forbidden}</dd>
              </div>
            ) : null}
            {brief.notes ? (
              <div>
                <dt>일정·기타</dt>
                <dd>{brief.notes}</dd>
              </div>
            ) : null}
          </dl>
          {onOpen && brief.id === currentBriefId && room.actions.includes("share_brief") ? (
            <button
              type="button"
              className="button quiet"
              disabled={busy}
              onClick={() => onOpen("share_brief")}
            >
              가이드 수정
            </button>
          ) : null}
        </section>
      ) : null}
      {submissions.length ? (
        <section className="state-block">
          <h4>제출물</h4>
          {latestSubmissions.map((submission) => (
            <SubmissionRow
              key={submission.id}
              submission={submission}
              canResolve={canResolve}
              canReview={canReview}
              busy={busy}
              onAct={onAct}
            />
          ))}
          {olderSubmissions.length ? (
            <details className="previous-submissions">
              <DisclosureSummary>이전 제출물 {olderSubmissions.length}건</DisclosureSummary>
              {olderSubmissions.map((submission) => (
                <SubmissionRow
                  key={submission.id}
                  submission={submission}
                  canResolve={false}
                  canReview={false}
                  busy={busy}
                  onAct={onAct}
                />
              ))}
            </details>
          ) : null}
        </section>
      ) : null}
      {publication ? (
        <section className="state-block">
          <h4>
            공개 상태{" "}
            {publication.confirmed_at ? (
              <Badge tone="success">확인됨</Badge>
            ) : (
              <Badge tone="info">확인 대기</Badge>
            )}
          </h4>
          <ExternalResourceLink url={publication.url} label="공개 영상 열기" />
          {onOpen && !publication.confirmed_at && room.actions.includes("report_live") ? (
            <button
              type="button"
              className="button quiet"
              disabled={busy}
              onClick={() => onOpen("report_live")}
            >
              공개 링크 수정
            </button>
          ) : null}
          {publication.published_at ? (
            <p className="small-muted">게시 {timestamp(publication.published_at)} (KST)</p>
          ) : null}
          {showChecks && Object.keys(publication.checks).length ? (
            <div className="check-list">
              {LIVE_CHECKS.map((check) => (
                <span
                  key={check.key}
                  className={publication.checks[check.key] ? "check-item on" : "check-item"}
                >
                  {check.label}
                </span>
              ))}
            </div>
          ) : null}
          {Object.keys(publication.metrics).length ? (
            <p className="room-metrics">
              조회수 <strong>{number(publication.metrics.views)}</strong>회 · 좋아요{" "}
              <strong>{number(publication.metrics.likes)}</strong> · 댓글{" "}
              <strong>{number(publication.metrics.comments)}</strong>
              {publication.metrics_at ? (
                <small> · {timestamp(publication.metrics_at)} 집계</small>
              ) : null}
            </p>
          ) : publication.video_id ? (
            <p className="small-muted">성과 집계를 준비하고 있습니다.</p>
          ) : null}
        </section>
      ) : null}
      {settlement ? (
        <section className="state-block">
          <h4>
            정산{" "}
            <Badge tone={settlement.status === "CONFIRMED" ? "success" : "info"}>
              {settlement.status_label}
            </Badge>
          </h4>
          {settlement.amount ? <p>지급액 {settlement.amount.toLocaleString()}원</p> : null}
          {settlement.note ? <p>{settlement.note}</p> : null}
          {settlement.reported_at ? (
            <p className="small-muted">
              지급 보고 {timestamp(settlement.reported_at)}
              {settlement.confirmed_at ? ` · 수령 확인 ${timestamp(settlement.confirmed_at)}` : ""}
            </p>
          ) : null}
        </section>
      ) : null}
    </details>
  );
}

function SubmissionRow({
  submission,
  canResolve,
  canReview,
  busy,
  onAct,
}: {
  submission: Submission;
  canResolve: boolean;
  canReview: boolean;
  busy: boolean;
  onAct: (action: string, data?: Record<string, unknown>) => void;
}) {
  const [note, setNote] = useState("");
  const [rows, setRows] = useState<{ seconds: string; kind: string; text: string }[]>([]);
  const commentFields = useRef<HTMLDetailsElement>(null);
  const [reviewing, setReviewing] = useState(canReview && submission.status === "SUBMITTED");
  const pending = submission.status === "SUBMITTED";

  function review(decision: "approve" | "changes") {
    const comments = rows
      .map((row) => ({
        seconds: parseTimecode(row.seconds),
        kind: row.kind,
        text: row.text.trim(),
      }))
      .filter((row) => row.text);
    if (decision === "changes" && !note.trim() && !comments.length) return;
    const invalidTime = rows.findIndex(
      (row) => row.seconds.trim() && parseTimecode(row.seconds) == null,
    );
    if (invalidTime >= 0) {
      const fields = commentFields.current;
      if (fields) {
        fields.open = true;
        fields
          .querySelectorAll<HTMLInputElement>('input[aria-label="타임코드"]')
          [invalidTime]?.focus();
      }
      return;
    }
    onAct("review", { submission_id: submission.id, decision, note: note.trim(), comments });
  }

  return (
    <div className="submission">
      <div className="submission-head">
        <strong>
          {SUBMISSION_LABELS[submission.kind] || submission.kind} v{submission.version}
        </strong>
        <Badge
          tone={
            submission.status === "APPROVED"
              ? "success"
              : submission.status === "CHANGES_REQUESTED"
                ? "warn"
                : "info"
          }
        >
          {submission.status_label}
        </Badge>
      </div>
      <ExternalResourceLink
        url={submission.url}
        label={`${SUBMISSION_LABELS[submission.kind] || "제출물"} v${submission.version} 열기`}
      />
      {submission.note ? <p className="preserve-text">{submission.note}</p> : null}
      {submission.review_note ? (
        <p className="preserve-text review-note">검수 의견: {submission.review_note}</p>
      ) : null}
      {submission.comments.length ? (
        <details className="room-optional-fields">
          <DisclosureSummary>구간별 검수 의견 {submission.comments.length}개</DisclosureSummary>
          <p className="small-muted">반영 표시는 작업 기록이며, 광고주의 검수 승인과 별개입니다.</p>
          <ul className="comment-list">
            {submission.comments.map((comment) => (
              <CommentRow
                key={comment.id}
                comment={comment}
                canResolve={canResolve}
                busy={busy}
                onAct={onAct}
              />
            ))}
          </ul>
        </details>
      ) : null}
      {pending && canReview ? (
        <div className="submission-review">
          {reviewing ? (
            <>
              <label className="full-width">
                검수 의견 (선택)
                <textarea
                  maxLength={3000}
                  rows={2}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="전체적인 의견을 남겨 주세요"
                />
              </label>
              <details className="room-optional-fields" ref={commentFields}>
                <DisclosureSummary>구간별 의견 추가 (선택)</DisclosureSummary>
                {rows.map((row, index) => (
                  <div className="comment-row" key={index}>
                    {row.seconds.trim() && parseTimecode(row.seconds) == null ? (
                      <p className="small-muted" role="alert">
                        타임코드 형식을 확인해 주세요. 예: 1:23 또는 83
                      </p>
                    ) : null}
                    <input
                      aria-label="타임코드"
                      aria-invalid={!!row.seconds.trim() && parseTimecode(row.seconds) == null}
                      placeholder="1:23"
                      value={row.seconds}
                      onChange={(e) =>
                        setRows((prev) =>
                          prev.map((item, i) =>
                            i === index ? { ...item, seconds: e.target.value } : item,
                          ),
                        )
                      }
                    />
                    <select
                      aria-label="유형"
                      value={row.kind}
                      onChange={(e) =>
                        setRows((prev) =>
                          prev.map((item, i) =>
                            i === index ? { ...item, kind: e.target.value } : item,
                          ),
                        )
                      }
                    >
                      {COMMENT_KINDS.map((kind) => (
                        <option key={kind.value} value={kind.value}>
                          {kind.label}
                        </option>
                      ))}
                    </select>
                    <input
                      aria-label="코멘트"
                      placeholder="코멘트 내용"
                      value={row.text}
                      onChange={(e) =>
                        setRows((prev) =>
                          prev.map((item, i) =>
                            i === index ? { ...item, text: e.target.value } : item,
                          ),
                        )
                      }
                    />
                    <button
                      type="button"
                      className="button quiet"
                      aria-label="코멘트 삭제"
                      onClick={() => setRows((prev) => prev.filter((_, i) => i !== index))}
                    >
                      삭제
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className="button quiet"
                  onClick={() =>
                    setRows((prev) => [...prev, { seconds: "", kind: "REQUIRED", text: "" }])
                  }
                >
                  + 타임코드 코멘트
                </button>
              </details>
              <p className="small-muted">수정이 필요하다면 바꿀 내용을 검수 의견에 적어 주세요.</p>
              <div className="form-actions sticky-form-actions">
                <button
                  type="button"
                  className="button primary"
                  disabled={busy}
                  onClick={() => review("approve")}
                >
                  승인
                </button>
                <button
                  type="button"
                  className="button danger"
                  disabled={busy || (!note.trim() && !rows.some((row) => row.text.trim()))}
                  onClick={() => review("changes")}
                >
                  수정 요청
                </button>
                <button type="button" className="button quiet" onClick={() => setReviewing(false)}>
                  취소
                </button>
              </div>
            </>
          ) : (
            <button type="button" className="button quiet" onClick={() => setReviewing(true)}>
              검수하기
            </button>
          )}
        </div>
      ) : null}
    </div>
  );
}

function CommentRow({
  comment,
  canResolve,
  busy,
  onAct,
}: {
  comment: ReviewComment;
  canResolve: boolean;
  busy: boolean;
  onAct: (action: string, data?: Record<string, unknown>) => void;
}) {
  return (
    <li className={comment.resolved ? "comment resolved" : "comment"}>
      <span className="comment-meta">
        {comment.seconds != null ? (
          <strong className="timecode">{secondsLabel(comment.seconds)}</strong>
        ) : null}
        <em>{COMMENT_KIND_LABELS[comment.kind] || comment.kind}</em>
      </span>
      <span className="comment-text">{comment.text}</span>
      {canResolve ? (
        <label className="comment-resolve" data-form-autosave>
          <input
            type="checkbox"
            checked={comment.resolved}
            disabled={busy}
            onChange={(e) =>
              onAct("resolve_comment", { comment_id: comment.id, resolved: e.target.checked })
            }
          />{" "}
          반영했어요
        </label>
      ) : comment.resolved ? (
        <span className="comment-done">반영 표시됨</span>
      ) : null}
    </li>
  );
}
