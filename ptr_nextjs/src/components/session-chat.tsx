"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, type Channel } from "@/lib/creator-api";
import {
  matchingApi,
  type Offer,
  type Room,
  type RoomFile,
  type RoomMessage,
  type ThreadSummary,
  type NextAction,
} from "@/lib/matching-api";
import { safeExternalUrl } from "@/lib/external-links";
import { submissionAction } from "@/lib/chat-presentation";
import { summaryItem } from "@/lib/chat-summary";
import { prepareMessage, mergeRoomMessages, type PendingMessage } from "@/lib/room-workflow";
import { startVisibleRefresh } from "@/lib/refresh-loop";
import { mergeMessageWindow } from "@/lib/chat-history";
import { ChatComposer } from "./chat-composer";
import { ChatBubble, MessageTime, messageDate } from "./chat-message";
import { ChatIcon } from "./chat-icon";
import { ChatMenu } from "./chat-menu";
import { ChatRecords, type RecordActions } from "./chat-records";
import { ChatSessionLoading, OfferContextLoading } from "./console-loading";
import { CollabRoom, type CollabRoomActions, type RoomDraft } from "./collab-room";
import { OfferContextPanel } from "./offer-context-panel";
import { InquiryChat } from "./inquiry-chat";
import { ContextPanel } from "./chat-detail-panel";
import { IdentityAvatar } from "./identity-avatar";
import { guardChatNavigation } from "./use-unsaved-changes";
import { EmptyState } from "./ui";
import type { ChatWorkspace } from "./use-chat-workspace";

type SessionRoom = {
  messages: RoomMessage[];
  contexts?: ThreadSummary[];
  identity?: ThreadSummary;
  last_read: number;
  peer_last_read: number;
  has_more: boolean;
  has_newer: boolean;
  can_send: boolean;
  send_block_reason?: string;
  last_id: number;
};
type Side = "creator" | "business";
function SessionWorkflow({
  contexts,
  selected,
  onSelect,
  side,
  csrf,
  open,
  onClose,
  onOpen,
  onChanged,
  onOpenThread,
  channels,
  record,
  onRecordReturn,
  actionRequest,
  onActionChange,
}: {
  contexts: ThreadSummary[];
  selected: string;
  onSelect: (id: string) => void;
  side: Side;
  csrf: string;
  open: boolean;
  onClose: () => void;
  onOpen: () => void;
  onChanged: () => Promise<void>;
  onOpenThread: (id: string) => void;
  channels: Channel[];
  record: {
    kind: "brief" | "overview" | "submission";
    id: number;
    request: number;
    fromRecords?: boolean;
  } | null;
  onRecordReturn: () => void;
  actionRequest: number;
  onActionChange: (action: NextAction | null) => void;
}) {
  const [offer, setOffer] = useState<Offer>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState("summary");
  const actions = useRef<CollabRoomActions>(null);
  const [ready, setReady] = useState("");
  const [revealRequest, setRevealRequest] = useState(0);
  const consumedAction = useRef(0);
  const prefix = side === "business" ? "business" : "matching";
  const context = contexts.find((row) => row.id === selected);
  const reload = useCallback(
    async (signal?: AbortSignal) => {
      if (!selected.startsWith("offer:")) return;
      const result = await matchingApi<{ offer: Offer }>(
        `${prefix}/offers/${selected.slice(6)}/`,
        undefined,
        undefined,
        signal,
      );
      if (!signal?.aborted) setOffer(result.offer);
    },
    [selected, prefix],
  );
  useEffect(() => {
    const controller = new AbortController();
    if (selected.startsWith("offer:")) {
      void matchingApi<{ offer: Offer }>(
        `${prefix}/offers/${selected.slice(6)}/`,
        undefined,
        undefined,
        controller.signal,
      )
        .then((result) => {
          if (!controller.signal.aborted) setOffer(result.offer);
        })
        .catch((error: Error) => {
          if (!controller.signal.aborted) setError(error.message);
        });
    }
    return () => controller.abort();
  }, [prefix, selected, context?.last_at]);
  useEffect(() => {
    if (record && ready === selected.slice(6))
      actions.current?.openRecord(record.kind, record.id, record.fromRecords);
  }, [record, ready, selected]);
  const action = offer?.next_action || context?.next_action;
  useEffect(() => onActionChange(action || null), [action, onActionChange]);
  useEffect(() => {
    if (
      !actionRequest ||
      consumedAction.current === actionRequest ||
      ready !== selected.slice(6) ||
      !action
    )
      return;
    consumedAction.current = actionRequest;
    const key = submissionAction(action);
    if (!actions.current?.openAction(key)) {
      setTab(key === "approve_schedule" ? "schedule" : "terms");
      setRevealRequest((value) => value + 1);
    }
  }, [actionRequest, ready, selected, action]);
  const selection = (
    <label className="session-context-select" data-form-navigation>
      협업 정보
      <select
        aria-label="협업 정보 선택"
        value={selected}
        onChange={(event) => guardChatNavigation(() => onSelect(event.target.value))}
      >
        {contexts.map((row) => (
          <option key={row.id} value={row.id}>
            {row.subtitle || row.title} · {row.stage}
          </option>
        ))}
      </select>
    </label>
  );
  if (!context || (selected.startsWith("offer:") && offer?.id !== selected.slice(6)))
    return (
      <ContextPanel
        title="협업 관리"
        open={open}
        onClose={onClose}
        autosave
        className="chat-detail-panel--workspace"
      >
        {error ? (
          <p role="alert">{error}</p>
        ) : contexts.length ? (
          <>
            {selection}
            <OfferContextLoading />
          </>
        ) : (
          <p className="small-muted">
            상대와의 대화는 계속 이어집니다. 새 협업의 조건과 자료는 여기에 표시됩니다.
          </p>
        )}
      </ContextPanel>
    );
  const mine = action?.actor === side;
  const changed = async () => {
    await reload();
    await onChanged();
  };
  return (
    <div className="session-context-host">
      {offer && selected.startsWith("offer:") ? (
        <CollabRoom
          key={selected}
          offer={offer}
          side={side}
          csrf={csrf}
          actionRef={actions}
          onReady={setReady}
          onExternalRecordClose={onRecordReturn}
          contextOpen={open}
          onCloseContext={onClose}
          onOpenContext={onOpen}
          onChanged={changed}
          contextPanel={{
            title: "협업 관리",
            content: (room: Room) => (
              <>
                {selection}
                {error ? (
                  <p role="alert" className="notice error">
                    {error}
                  </p>
                ) : null}
                <OfferContextPanel
                  item={{ ...summaryItem(context), offer }}
                  side={side}
                  csrf={csrf}
                  onChanged={changed}
                  setError={setError}
                  initialTab={tab}
                  request={revealRequest}
                  room={room}
                  onTabChange={setTab}
                  onOpenRecord={(kind, id) => actions.current?.openRecord(kind, id)}
                  nextAction={
                    action && action.actor !== "none" ? (
                      <div className="workspace-next-action">
                        <div>
                          <span className="workspace-next-caption">
                            {mine ? "다음 할 일" : "상대방 확인 대기"}
                          </span>
                          {mine ? null : <strong>{action.label}</strong>}
                        </div>
                        {mine ? (
                          <button
                            className="button primary"
                            onClick={() => {
                              const key = submissionAction(action);
                              if (!actions.current?.openAction(key)) {
                                setTab(key === "approve_schedule" ? "schedule" : "terms");
                                setRevealRequest((value) => value + 1);
                              }
                            }}
                          >
                            {action.label}
                          </button>
                        ) : null}
                      </div>
                    ) : undefined
                  }
                />
              </>
            ),
          }}
        />
      ) : (
        <InquiryChat
          key={selected}
          inquiryId={selected.slice(8)}
          side={side}
          csrf={csrf}
          channels={channels}
          onBack={onClose}
          onChanged={changed}
          onOpenThread={onOpenThread}
          contextHeader={selection}
          externalContextOpen={open}
          onContextClose={onClose}
          onDraft={() => {}}
        />
      )}
    </div>
  );
}

export function SessionChat({
  sessionId,
  side,
  csrf,
  onBack,
  workspace,
  channels = [],
  onChanged,
}: {
  sessionId: string;
  side: Side;
  csrf: string;
  onBack: () => void;
  workspace: ChatWorkspace;
  channels?: Channel[];
  onChanged: (thread?: string, replacedThread?: string) => Promise<void>;
}) {
  const id = `session:${sessionId}`;
  const draft = workspace.drafts[id];
  const [room, setRoom] = useState<SessionRoom | null>(null);
  const state = useRef<SessionRoom | null>(null);
  const [text, setText] = useState(draft?.text || "");
  const [files, setFiles] = useState<RoomFile[]>(draft?.files || []);
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [reply, setReply] = useState(draft?.reply || null);
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);
  const [sendError, setSendError] = useState(
    draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지를 다시 보내 확인해 주세요." : "",
  );
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);
  const [uploading, setUploading] = useState(false);
  const uploadBusy = useRef(false);
  const [attachmentError, setAttachmentError] = useState("");
  const [selectedState, setSelectedState] = useState(() =>
    typeof window === "undefined"
      ? ""
      : new URL(window.location.href).searchParams.get("chatContext") || "",
  );
  const setSelected = (key: string) => {
    setActionRequest(0);
    setWorkflowAction(null);
    setSelectedState(key);
    const url = new URL(window.location.href);
    url.searchParams.set("chatContext", key);
    window.history.replaceState(window.history.state, "", url);
  };
  const selected = room?.contexts?.some((row) => row.id === selectedState)
    ? selectedState
    : (room?.contexts?.find((row) => row.mine) || room?.contexts?.[0])?.id || "";
  const [contextOpen, setContextOpen] = useState(false);
  const [workflowAction, setWorkflowAction] = useState<NextAction | null>(null);
  const [actionRequest, setActionRequest] = useState(0);
  const [recordsOpen, setRecordsOpen] = useState(false);
  const records = useRef<RecordActions>(null);
  const [record, setRecord] = useState<{
    kind: "brief" | "overview" | "submission";
    id: number;
    request: number;
    fromRecords?: boolean;
  } | null>(null);
  const [gap, setGap] = useState<number | null>(null);
  const [hasNew, setHasNew] = useState(false);
  const [olderBusy, setOlderBusy] = useState(false);
  const active = useRef(true);
  const nearBottom = useRef(true);
  const scroll = useRef<HTMLDivElement>(null);
  const anchor = useRef<{ top: number; height: number } | null>(null);
  const read = useRef(0);
  const readBusy = useRef(false);
  const prefix = side === "business" ? "business" : "matching";
  const endpoint = `${prefix}/chat-sessions/${sessionId}/room/`;
  const callbacks = useRef({ workspace, onChanged });
  useLayoutEffect(() => {
    callbacks.current = { workspace, onChanged };
  });
  const save = (value: SessionRoom) => {
    state.current = value;
    setRoom(value);
  };
  const changed = useCallback(async () => {
    await callbacks.current.onChanged(id);
  }, [id]);
  const fail = useCallback((error: unknown) => {
    if (
      error instanceof ApiError &&
      ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "ACCESS_DENIED", "NOT_FOUND"].includes(error.code)
    ) {
      state.current = null;
      setRoom(null);
      setDenied(true);
    }
    setError((error as Error).message);
  }, []);
  const load = useCallback(
    async (signal?: AbortSignal, full = false) => {
      let after = full ? 0 : state.current?.last_id || 0;
      let newer = true;
      while (newer && !signal?.aborted) {
        const result = await matchingApi<{ room: SessionRoom }>(
          `${endpoint}${after ? `?after=${after}` : ""}`,
          undefined,
          undefined,
          signal,
        );
        if (after && result.room.messages.some((message) => message.kind !== "TEXT")) {
          const fresh = await matchingApi<{ room: SessionRoom }>(
            endpoint,
            undefined,
            undefined,
            signal,
          );
          result.room.contexts = fresh.room.contexts;
          result.room.identity = fresh.room.identity;
        }
        if (!active.current || signal?.aborted) return;
        const previous = state.current;
        const next = {
          ...previous,
          ...result.room,
          contexts: result.room.contexts ?? previous?.contexts,
          identity: result.room.identity ?? previous?.identity,
          has_more: previous ? previous.has_more : result.room.has_more,
          messages: mergeRoomMessages(previous?.messages || [], result.room.messages),
        };
        save(next);
        if (!nearBottom.current && result.room.messages.length) setHasNew(true);
        read.current = Math.max(read.current, next.last_read);
        setError("");
        const nextAfter = result.room.last_id;
        newer = result.room.has_newer && nextAfter > after;
        after = nextAfter;
      }
    },
    [endpoint],
  );
  useEffect(() => {
    active.current = true;
    const loop = startVisibleRefresh((signal) => load(signal), { interval: 3000, onError: fail });
    const reset = () => {
      state.current = null;
      setRoom(null);
      setDenied(true);
    };
    window.addEventListener("porturun:access-reset", reset);
    return () => {
      active.current = false;
      loop.stop();
      window.removeEventListener("porturun:access-reset", reset);
    };
  }, [load, fail]);
  useEffect(() => {
    const snapshot: RoomDraft = { text, files, pending, reply };
    callbacks.current.workspace.rememberDraft(id, snapshot);
  }, [id, text, files, pending, reply]);
  const markRead = useCallback(() => {
    const host = scroll.current;
    if (!host || readBusy.current || document.visibilityState !== "visible") return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = read.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach((node) => {
      const rect = node.getBoundingClientRect();
      if (rect.bottom <= bounds.bottom + 1 && rect.bottom > bounds.top)
        last = Math.max(last, Number(node.dataset.messageId));
    });
    if (last <= read.current) return;
    readBusy.current = true;
    void matchingApi<{ last_read: number }>(endpoint + "read/", csrf, { last_read_id: last })
      .then((data) => {
        if (active.current) {
          read.current = Math.max(read.current, data.last_read);
          void changed().catch(() => {});
        }
      })
      .catch(() => {})
      .finally(() => {
        readBusy.current = false;
      });
  }, [endpoint, csrf, changed]);
  useLayoutEffect(() => {
    const host = scroll.current;
    if (!host) return;
    if (anchor.current) {
      host.scrollTop = anchor.current.top + host.scrollHeight - anchor.current.height;
      anchor.current = null;
    } else if (nearBottom.current) {
      host.scrollTop = host.scrollHeight;
      setHasNew(false);
    }
    markRead();
  }, [room, markRead]);
  async function send() {
    if (sendingRef.current || uploading || denied) return;
    const payload = prepareMessage(
      pending,
      text,
      files.map((file) => file.id),
      () => crypto.randomUUID(),
      reply?.id,
    );
    if (!payload.text && !payload.file_ids.length) return;
    sendingRef.current = true;
    setSending(true);
    setPending(payload);
    setSendError("");
    try {
      const result = await matchingApi<{ message: RoomMessage }>(
        endpoint + "messages/",
        csrf,
        payload,
      );
      if (!active.current) return;
      nearBottom.current = true;
      if (state.current)
        save({
          ...state.current,
          messages: mergeRoomMessages(state.current.messages, [result.message]),
        });
      setText("");
      setFiles([]);
      setReply(null);
      setPending(null);
      await load().catch(fail);
      void changed().catch(() => {});
    } catch (error) {
      if (!active.current) return;
      if (
        error instanceof ApiError &&
        error.status &&
        error.status >= 400 &&
        error.status < 500 &&
        error.status !== 408 &&
        error.status !== 429
      )
        setPending(null);
      setSendError((error as Error).message);
      if (
        error instanceof ApiError &&
        ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "NOT_FOUND"].includes(error.code)
      )
        fail(error);
    } finally {
      sendingRef.current = false;
      if (active.current) setSending(false);
    }
  }
  async function upload(file: File) {
    if (uploadBusy.current || pending || denied || files.length >= 5) return;
    uploadBusy.current = true;
    setUploading(true);
    setAttachmentError("");
    const form = new FormData();
    form.append("file", file);
    try {
      const result = await matchingApi<{ file: RoomFile }>(endpoint + "files/", csrf, form);
      if (active.current) setFiles((previous) => [...previous, result.file]);
    } catch (error) {
      if (active.current) setAttachmentError((error as Error).message);
    } finally {
      uploadBusy.current = false;
      if (active.current) setUploading(false);
    }
  }
  async function older(before?: number) {
    if (olderBusy || !state.current) return;
    setOlderBusy(true);
    try {
      const result = await matchingApi<{ room: SessionRoom }>(
        `${endpoint}?before=${before || state.current.messages[0]?.id || 0}`,
      );
      if (!active.current || !state.current) return;
      const host = scroll.current;
      if (host) anchor.current = { top: host.scrollTop, height: host.scrollHeight };
      save({
        ...state.current,
        messages: mergeRoomMessages(result.room.messages, state.current.messages),
        has_more: before ? state.current.has_more : result.room.has_more,
      });
      if (before) setGap(null);
    } catch (error) {
      if (active.current) fail(error);
    } finally {
      if (active.current) setOlderBusy(false);
    }
  }
  if (denied)
    return (
      <div role="alert" className="notice">
        접근 권한을 다시 확인해야 합니다. 새로고침 후 대화를 열어 주세요.
      </div>
    );
  if (!room?.identity) {
    if (error)
      return (
        <div className="workspace-main">
          <p role="alert">
            {error}
            <button className="button quiet" onClick={() => void load().catch(fail)}>
              다시 불러오기
            </button>
          </p>
        </div>
      );
    const known = workspace.items.find((row) => row.id === id);
    return <ChatSessionLoading name={known?.title} avatar={known?.image} />;
  }
  const identity = room.identity;
  return (
    <div className="workspace-main">
      <section className="collab-room chat-room session-room" aria-label="채팅방">
        <div className="chat-conversation">
          <div className="chat-main-header">
            <button
              className="button quiet chat-overview-return"
              aria-label="채팅 홈으로"
              onClick={() => guardChatNavigation(onBack)}
            >
              <ChatIcon name="back" />
              <span>목록</span>
            </button>
            <div className="workspace-room-header">
              <IdentityAvatar
                src={identity.image}
                name={identity.title}
                company={identity.company}
              />
              <span className="workspace-room-identity">
                <strong>{identity.title}</strong>
              </span>
              <button
                className="button quiet chat-info-button context-mobile-only context-panel-trigger"
                aria-label="협업 관리"
                aria-expanded={contextOpen}
                onClick={() => setContextOpen((value) => !value)}
              >
                <ChatIcon name="info" />
                <span>협업 관리</span>
              </button>
            </div>
            <ChatRecords
              thread={id}
              prefix={prefix}
              csrf={csrf}
              fileHref={(key) => `/api/${endpoint}files/${key}/`}
              actionRef={records}
              onOpenChange={setRecordsOpen}
              onSubmission={(key, thread) => {
                if (thread) {
                  setSelected(thread);
                  setRecord({
                    kind: "submission",
                    id: key,
                    request: Date.now(),
                    fromRecords: true,
                  });
                  setContextOpen(true);
                }
              }}
              onJump={(messages, target, hasOlder) => {
                nearBottom.current = false;
                const next = mergeMessageWindow(state.current?.messages || [], messages, gap);
                setGap(next.gapAfter);
                if (state.current)
                  save({ ...state.current, messages: next.messages, has_more: hasOlder });
                requestAnimationFrame(() =>
                  scroll.current
                    ?.querySelector(`[data-message-id="${target}"]`)
                    ?.scrollIntoView({ block: "center" }),
                );
              }}
            />
            <ChatMenu />
          </div>
          {error ? (
            <p role="alert" className="notice chat-error">
              {error}
            </p>
          ) : null}
          {workflowAction?.actor === side ? (
            <div className="chat-mobile-next-action">
              <div className="workspace-next-action mine">
                <span className="workspace-next-caption">다음 할 일</span>
                <button
                  className="button primary"
                  onClick={() => {
                    setContextOpen(true);
                    setActionRequest((value) => value + 1);
                  }}
                >
                  {workflowAction.label}
                </button>
              </div>
            </div>
          ) : null}
          <div
            className="room-messages"
            ref={scroll}
            aria-label="대화 내역"
            onScroll={() => {
              const node = scroll.current;
              if (node)
                nearBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
              markRead();
            }}
          >
            {room.has_more ? (
              <button className="room-older" disabled={olderBusy} onClick={() => void older()}>
                이전 메시지 더 보기
              </button>
            ) : null}
            {room.messages.map((message, index) => (
              <div
                className="chat-entry"
                key={message.id}
                data-message-id={message.id}
                tabIndex={-1}
              >
                {!index ||
                messageDate(message.created_at) !==
                  messageDate(room.messages[index - 1].created_at) ? (
                  <p className="chat-date">{messageDate(message.created_at)}</p>
                ) : null}
                {message.kind === "SYSTEM" ? (
                  <div className="room-system">
                    <p>{message.text}</p>
                    <MessageTime value={message.created_at} />
                  </div>
                ) : message.kind === "CARD" ? (
                  <div className={`room-card-entry${message.mine ? " mine" : ""}`}>
                    <div className="room-card">
                      <span className="chat-card-kind">
                        {message.payload.card === "brief"
                          ? "제작 가이드"
                          : message.payload.card === "submission"
                            ? "제작물 제출"
                            : message.payload.card === "review"
                              ? "검수 결과"
                              : "협업 기록"}
                      </span>
                      <p>{message.text}</p>
                      {message.context_thread ? (
                        <button
                          className="button quiet"
                          onClick={() =>
                            guardChatNavigation(() => {
                              setSelected(message.context_thread!);
                              setRecord({
                                kind:
                                  typeof message.payload.submission_id === "number"
                                    ? "submission"
                                    : typeof message.payload.brief_id === "number"
                                      ? "brief"
                                      : "overview",
                                id: Number(
                                  message.payload.submission_id || message.payload.brief_id || 0,
                                ),
                                request: Date.now(),
                              });
                              setContextOpen(true);
                            })
                          }
                        >
                          기록 보기
                        </button>
                      ) : null}
                      {typeof message.payload.url === "string" &&
                      safeExternalUrl(message.payload.url) ? (
                        <a
                          className="button quiet"
                          href={safeExternalUrl(message.payload.url)!}
                          target="_blank"
                          rel="noreferrer"
                        >
                          링크 열기 ↗
                        </a>
                      ) : null}
                    </div>
                    <MessageTime value={message.created_at} />
                  </div>
                ) : (
                  <ChatBubble
                    message={message}
                    unread={
                      message.mine && message.id > room.peer_last_read && message.peer_read !== true
                    }
                    files={(message.payload.files || []) as RoomFile[]}
                    fileHref={(key) => `/api/${endpoint}files/${key}/`}
                    onReply={(row) => setReply({ id: row.id, text: row.text, side: row.side })}
                    onJump={(target) => {
                      const found = scroll.current?.querySelector(`[data-message-id="${target}"]`);
                      if (found) found.scrollIntoView({ block: "center" });
                      else void records.current?.jump(target);
                    }}
                  />
                )}
                {gap === message.id ? (
                  <button
                    className="room-older"
                    disabled={olderBusy}
                    onClick={() => void older(room.messages.find((row) => row.id > gap)!.id)}
                  >
                    사이 대화 더 보기
                  </button>
                ) : null}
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
              className="chat-new-message"
              onClick={() => {
                nearBottom.current = true;
                scroll.current?.scrollTo({ top: scroll.current.scrollHeight });
                setHasNew(false);
                markRead();
              }}
            >
              새 메시지
            </button>
          ) : null}
          {reply ? (
            <div className="chat-reply-preview">
              <span>{reply.text}</span>
              <button
                className="chat-icon-button"
                aria-label="답장 취소"
                onClick={() => setReply(null)}
              >
                <ChatIcon name="close" />
              </button>
            </div>
          ) : null}
          <ChatComposer
            text={text}
            onTextChange={setText}
            onSend={() => void send()}
            open
            blocked={!room.can_send}
            reason={room.send_block_reason}
            pending={!!pending}
            sending={sending}
            error={sendError}
            onClearError={() => {
              setSendError("");
              setPending(null);
            }}
            files={files}
            onAttach={(file) => void upload(file)}
            onRemove={(key) => setFiles((previous) => previous.filter((file) => file.id !== key))}
            uploading={uploading}
            attachmentError={attachmentError}
          />
        </div>
        {!recordsOpen ? (
          <SessionWorkflow
            key={selected}
            contexts={room.contexts || []}
            selected={selected}
            actionRequest={actionRequest}
            onActionChange={setWorkflowAction}
            onSelect={(key) => {
              setSelected(key);
              setRecord(null);
            }}
            side={side}
            csrf={csrf}
            open={contextOpen}
            onOpen={() => setContextOpen(true)}
            onClose={() => setContextOpen(false)}
            onChanged={async () => {
              await load(undefined, true);
              await changed();
            }}
            onOpenThread={(thread) => {
              void load(undefined, true)
                .then(() => {
                  setSelected(thread);
                  void changed().catch(() => {});
                })
                .catch(fail);
            }}
            channels={channels}
            record={record}
            onRecordReturn={() => {
              setRecord(null);
              records.current?.resume();
            }}
          />
        ) : null}
      </section>
    </div>
  );
}
