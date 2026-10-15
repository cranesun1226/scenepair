"use client";

import { startVisibleRefresh } from "@/lib/refresh-loop";
import { ChatRoomLoading } from "./console-loading";
import { createResizeObserver } from "./resize-observer";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, channelTitle, type Channel } from "@/lib/creator-api";
import {
  matchingApi,
  type ContactThread,
  type DiscoveryTarget,
  type Inquiry,
  type InquiryContext,
  type InquiryRoom,
  type RoomFile,
  type RoomMessage,
} from "@/lib/matching-api";
import { feeWonLabel } from "@/lib/matching-options";
import { isNearBottom, prepareMessage, type PendingMessage } from "@/lib/room-workflow";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import { mergeMessageWindow } from "@/lib/chat-history";
import { ChatRecords, type RecordActions } from "./chat-records";
import type { ReplyQuote } from "@/lib/matching-api";
import { ChatComposer } from "./chat-composer";
import { ChatBubble, messageDate, UnreadDivider } from "./chat-message";
import { afterFormSaved, guardChatNavigation as guardNavigation } from "./use-unsaved-changes";
import { ChatDetailPanel } from "./chat-detail-panel";
import { EndingConfirmation } from "./ending-confirmation";
import { ChatIcon } from "./chat-icon";
import { DiscoveryAvatar } from "./discovery-shared";
import { ReportButton } from "./safety-report";
import { DisclosureSummary, Select } from "./ui";
import { ProposalForm } from "./proposal-form";
import type { RoomDraft } from "./collab-room";

type Props = {
  side: "business" | "creator";
  csrf: string;
  inquiryId?: string;
  target?: DiscoveryTarget;
  channels?: Channel[];
  onChanged: (thread?: string, replacedThread?: string) => Promise<void>;
  onOpenThread: (id: string) => void;
  onBack: () => void;
  draft?: RoomDraft;
  onDraft: (draft: RoomDraft) => void;
};

export function InquiryChat({
  side,
  csrf,
  inquiryId,
  target,
  channels = [],
  onChanged,
  onOpenThread,
  onBack,
  draft,
  onDraft,
}: Props) {
  const [context, setContext] = useState<InquiryContext | null>(null);
  const [inquiry, setInquiry] = useState<Inquiry | null>(null);
  const [selectedTarget, setSelectedTarget] = useState(target);
  const [room, setRoom] = useState<InquiryRoom | null>(null);
  const [text, setText] = useState(draft?.text || "");
  const [files, setFiles] = useState<RoomFile[]>(draft?.files || []);
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [reply, setReply] = useState<ReplyQuote | null>(draft?.reply || null);
  const records = useRef<RecordActions | null>(null);
  const [recordsOpen, setRecordsOpen] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [historyGap, setHistoryGap] = useState<number | null>(null);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [attachmentError, setAttachmentError] = useState("");
  const [error, setError] = useState("");
  const [sendError, setSendError] = useState(
    draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지로 다시 확인해 주세요." : "",
  );
  const [retry, setRetry] = useState(0);
  const [panel, setPanel] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const closing = useRef(false);
  const [closeLocked, setCloseLocked] = useState(false);
  const [termsOpen, setTermsOpen] = useState(true);
  const [askFirst, setAskFirst] = useState(false);
  const [hasNew, setHasNew] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const roomRef = useRef<InquiryRoom | null>(null);
  const active = useRef(true);
  const loading = useRef(false);
  const accessEpoch = useRef(0);
  const refreshRef = useRef<(() => Promise<void>) | undefined>(undefined);
  const olderRequest = useRef<AbortController | undefined>(undefined);
  const sendingRef = useRef(false);
  const nearBottom = useRef(true);
  const olderAnchor = useRef<{ height: number; top: number } | null>(null);
  const marked = useRef(0);
  const initialRead = useRef(0);
  const marking = useRef(false);
  const callbacks = useRef({ onChanged, onOpenThread, onDraft });
  const pendingRef = useRef(pending);
  const prefix = side === "business" ? "business" : "matching";
  const endpoint = `${prefix}/inquiries/${inquiryId}/room/`;
  const targetKey = JSON.stringify(selectedTarget || {});
  useEffect(() => {
    callbacks.current = { onChanged, onOpenThread, onDraft };
    pendingRef.current = pending;
  });
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
      olderRequest.current?.abort();
    };
  }, []);
  useEffect(() => {
    callbacks.current.onDraft({ text, files, pending, reply });
  }, [text, files, pending, reply]);
  useEffect(() => {
    const clear = () => {
      accessEpoch.current++;
      olderRequest.current?.abort();
      roomRef.current = null;
      setRoom(null);
      setContext(null);
      setInquiry(null);
      setText("");
      setReply(null);
      setFiles([]);
      setPending(null);
      setAttachmentError("");
      pendingRef.current = null;
      setError("접근 권한을 확인한 뒤 다시 불러와 주세요.");
      callbacks.current.onDraft({ text: "", files: [], pending: null });
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => window.removeEventListener("porturun:access-reset", clear);
  }, []);

  useEffect(() => {
    if (inquiryId || !selectedTarget) return;
    const controller = new AbortController();
    const epoch = accessEpoch.current;
    setContext(null);
    setError("");
    const params = new URLSearchParams();
    Object.entries(selectedTarget).forEach(([key, value]) => {
      if (value != null && value !== "") params.set(key, String(value));
    });
    void matchingApi<{ context: InquiryContext; thread: ContactThread | null }>(
      `${prefix}/inquiries/resolve/?${params}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (controller.signal.aborted || epoch !== accessEpoch.current) return;
        if (result.thread && !pendingRef.current) {
          const thread = result.thread;
          afterFormSaved(() => callbacks.current.onOpenThread(`${thread.kind}:${thread.id}`));
          return;
        }
        setContext(result.context);
      })
      .catch((e) => {
        if (!controller.signal.aborted && epoch === accessEpoch.current) setError(e.message);
      });
    return () => controller.abort();
  }, [inquiryId, targetKey, prefix, retry]);

  const load = useCallback(
    async (before = 0, signal?: AbortSignal) => {
      if (!inquiryId || !active.current || loading.current || sendingRef.current) return;
      loading.current = true;
      const epoch = accessEpoch.current;
      try {
        let cursor = before ? 0 : roomRef.current?.messages.at(-1)?.id || 0;
        for (;;) {
          const result = await matchingApi<{
            inquiry: Inquiry;
            room: InquiryRoom | null;
            thread: ContactThread;
          }>(
            endpoint + (before ? `?before=${before}` : cursor ? `?after=${cursor}` : ""),
            undefined,
            undefined,
            signal,
          );
          if (!active.current || signal?.aborted || epoch !== accessEpoch.current) return;
          if (result.thread.kind === "offer") {
            const thread = `offer:${result.thread.id}`;
            await callbacks.current.onChanged(thread, `inquiry:${inquiryId}`).catch(() => {});
            if (active.current && !signal?.aborted && epoch === accessEpoch.current)
              callbacks.current.onOpenThread(thread);
            return;
          }
          const nextRoom = result.room!;
          const previous = roomRef.current;
          if (
            !before &&
            previous &&
            !nearBottom.current &&
            nextRoom.messages.some((message) => !message.mine && message.id > previous.last_id)
          )
            setHasNew(true);
          if (!previous) {
            initialRead.current = nextRoom.last_read;
            marked.current = nextRoom.last_read;
          }
          if (before && scroll.current)
            olderAnchor.current = {
              height: scroll.current.scrollHeight,
              top: scroll.current.scrollTop,
            };
          const messages = previous
            ? Array.from(
                new Map(
                  [...previous.messages, ...nextRoom.messages].map((item) => [item.id, item]),
                ).values(),
              ).sort((a, b) => a.id - b.id)
            : nextRoom.messages;
          const next = {
            ...nextRoom,
            messages,
            has_more: before ? nextRoom.has_more : (previous?.has_more ?? nextRoom.has_more),
          };
          roomRef.current = next;
          setRoom(next);
          setContext(result.inquiry);
          setInquiry(result.inquiry);
          setError("");
          if (previous?.last_id !== next.last_id)
            void callbacks.current.onChanged(`inquiry:${inquiryId}`).catch(() => {});
          const fetched = nextRoom.messages.at(-1)?.id || 0;
          if (before || !cursor || !fetched || fetched >= nextRoom.last_id) return;
          cursor = fetched;
        }
      } finally {
        loading.current = false;
      }
    },
    [inquiryId, endpoint],
  );
  useEffect(() => {
    if (!inquiryId) return;
    const loop = startVisibleRefresh((signal) => load(0, signal), {
      interval: 5000,
      onError: (error) => {
        if (!active.current) return;
        setError((error as Error).message);
        if (
          error instanceof ApiError &&
          ["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "NOT_FOUND", "ACCESS_DENIED"].includes(
            error.code,
          )
        ) {
          roomRef.current = null;
          setRoom(null);
          setContext(null);
          void callbacks.current.onChanged(`inquiry:${inquiryId}`).catch(() => {});
        }
      },
    });
    refreshRef.current = loop.request;
    return () => {
      refreshRef.current = undefined;
      loop.stop();
      olderRequest.current?.abort();
    };
  }, [inquiryId, load, retry]);
  async function loadOlder(before: number) {
    if (olderRequest.current || loading.current) return;
    const controller = new AbortController();
    olderRequest.current = controller;
    setLoadingOlder(true);
    try {
      await load(before, controller.signal);
    } catch (error) {
      if (!controller.signal.aborted && active.current) setError((error as Error).message);
    } finally {
      if (olderRequest.current === controller) olderRequest.current = undefined;
      if (active.current) setLoadingOlder(false);
    }
  }

  const markRead = useCallback(() => {
    const host = scroll.current;
    if (
      !inquiryId ||
      !host ||
      marking.current ||
      document.visibilityState !== "visible" ||
      host.closest("[inert]") ||
      document.querySelector('dialog[open][aria-modal="true"]')
    )
      return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = marked.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach((node) => {
      const rect = node.getBoundingClientRect();
      if (rect.bottom > bounds.top && rect.bottom <= bounds.bottom + 1)
        last = Math.max(last, Number(node.dataset.messageId));
    });
    if (last <= marked.current) return;
    marking.current = true;
    void matchingApi(endpoint + "read/", csrf, { last_read_id: last })
      .then(() => {
        marked.current = Math.max(marked.current, last);
        void callbacks.current.onChanged(`inquiry:${inquiryId}`).catch(() => {});
      })
      .catch(() => {})
      .finally(() => {
        marking.current = false;
      });
  }, [inquiryId, endpoint, csrf]);
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node) return;
    if (olderAnchor.current) {
      node.scrollTop = olderAnchor.current.top + node.scrollHeight - olderAnchor.current.height;
      olderAnchor.current = null;
    } else if (nearBottom.current) {
      node.scrollTop = node.scrollHeight;
      setHasNew(false);
    }
    markRead();
  }, [room?.messages.length, markRead]);
  useEffect(() => {
    const node = scroll.current;
    if (!node) return;
    const observer = createResizeObserver(() => {
      if (nearBottom.current) node.scrollTop = node.scrollHeight;
      markRead();
    });
    observer.observe(node);
    const timer = setInterval(markRead, 3000);
    return () => {
      observer.disconnect();
      clearInterval(timer);
    };
  }, [!!context, markRead]);

  async function send() {
    if (sendingRef.current || uploading || (!pending && !text.trim() && !files.length)) return;
    const message = prepareMessage(
      pending,
      text,
      files.map((item) => item.id),
      () => crypto.randomUUID(),
      reply?.id,
    );
    sendingRef.current = true;
    setSending(true);
    setPending(message);
    setSendError("");
    callbacks.current.onDraft({ text, files, pending: message, reply });
    const epoch = accessEpoch.current;
    try {
      const result = await matchingApi<{ thread: ContactThread; message: RoomMessage }>(
        inquiryId ? endpoint + "messages/" : `${prefix}/inquiries/start/`,
        csrf,
        inquiryId ? message : { ...selectedTarget, ...message },
      );
      if (!active.current || epoch !== accessEpoch.current) return;
      callbacks.current.onDraft({ text: "", files: [], pending: null });
      setText("");
      setReply(null);
      setFiles([]);
      setPending(null);
      setAttachmentError("");
      nearBottom.current = true;
      if (roomRef.current) {
        const previous = roomRef.current;
        const next = {
          ...previous,
          messages: Array.from(
            new Map([...previous.messages, result.message].map((item) => [item.id, item])).values(),
          ).sort((a, b) => a.id - b.id),
          last_id: Math.max(previous.last_id, result.message.id),
        };
        roomRef.current = next;
        setRoom(next);
      }
      await callbacks.current
        .onChanged(
          `${result.thread.kind}:${result.thread.id}`,
          inquiryId && result.thread.kind === "offer" ? `inquiry:${inquiryId}` : undefined,
        )
        .catch(() => {});
      if (epoch !== accessEpoch.current || !active.current) return;
      if (!inquiryId || result.thread.kind === "offer")
        afterFormSaved(() =>
          callbacks.current.onOpenThread(`${result.thread.kind}:${result.thread.id}`),
        );
    } catch (e) {
      if (!active.current || epoch !== accessEpoch.current) return;
      if (
        e instanceof ApiError &&
        ["VALIDATION_ERROR", "INVALID_REQUEST", "CSRF_EXPIRED"].includes(e.code)
      )
        setPending(null);
      setSendError((e as Error).message);
    } finally {
      sendingRef.current = false;
      if (active.current) {
        setSending(false);
        if (epoch === accessEpoch.current) void refreshRef.current?.();
      }
    }
  }
  async function upload(file: File) {
    if (uploading || pending || files.length >= 5) return;
    if (file.size > 10 * 1024 * 1024) {
      setAttachmentError("10MB 이하의 파일을 첨부해 주세요.");
      return;
    }
    setUploading(true);
    setAttachmentError("");
    const epoch = accessEpoch.current;
    try {
      const data = new FormData();
      data.append("file", file);
      const result = await matchingApi<{ file: RoomFile }>(endpoint + "files/", csrf, data);
      if (active.current && epoch === accessEpoch.current)
        setFiles((previous) => [...previous, result.file]);
    } catch (e) {
      if (active.current && epoch === accessEpoch.current) setAttachmentError((e as Error).message);
    } finally {
      if (active.current) setUploading(false);
    }
  }
  async function closeInquiry() {
    if (closing.current || sendingRef.current || closeLocked) return;
    closing.current = true;
    sendingRef.current = true;
    accessEpoch.current++;
    setSending(true);
    setError("");
    const epoch = accessEpoch.current;
    try {
      await matchingApi(endpoint + "close/", csrf, {});
      if (!active.current || epoch !== accessEpoch.current) return;
      setConfirmClose(false);
      setInquiry((previous) => (previous ? { ...previous, open: false } : previous));
      if (roomRef.current) {
        roomRef.current = { ...roomRef.current, open: false, can_send: false };
        setRoom(roomRef.current);
      }
      setPanel(false);
      try {
        await onChanged(`inquiry:${inquiryId}`);
        await refreshRef.current?.();
      } catch {
        setCloseLocked(true);
        setError("문의는 종료했습니다. 최신 기록을 불러오지 못했습니다. 새로고침해 주세요.");
      }
    } catch (e) {
      if (active.current && epoch === accessEpoch.current) {
        const failure = (e as Error).message;
        setCloseLocked(true);
        if (await reconcileClose()) setError(failure);
      }
    } finally {
      closing.current = false;
      sendingRef.current = false;
      if (active.current) setSending(false);
    }
  }
  async function reconcileClose(): Promise<boolean> {
    accessEpoch.current++;
    const epoch = accessEpoch.current;
    try {
      const result = await matchingApi<{
        inquiry: Inquiry;
        room: InquiryRoom;
        thread: ContactThread;
      }>(endpoint);
      if (!active.current || epoch !== accessEpoch.current) return false;
      if (result.thread.kind !== "inquiry") {
        callbacks.current.onOpenThread(`offer:${result.thread.id}`);
        return false;
      }
      setInquiry(result.inquiry);
      setContext(result.inquiry);
      const next = {
        ...result.room,
        messages: Array.from(
          new Map(
            [...(roomRef.current?.messages || []), ...result.room.messages].map((item) => [
              item.id,
              item,
            ]),
          ).values(),
        ).sort((a, b) => a.id - b.id),
      };
      roomRef.current = next;
      setRoom(next);
      if (!result.inquiry.open) setConfirmClose(false);
      await onChanged(`inquiry:${inquiryId}`);
      if (!active.current || epoch !== accessEpoch.current) return false;
      setCloseLocked(false);
      return true;
    } catch {
      if (active.current && epoch === accessEpoch.current) {
        setCloseLocked(true);
        setError("처리 결과를 확인하지 못했습니다. 최신 상태를 다시 확인해 주세요.");
      }
      return false;
    }
  }
  if (!context)
    return (
      <>
        <ChatDetailPanel open={false} title="협업 관리" onClose={() => setPanel(false)} autosave>
          <section className="management-section">
            <h3>{error ? "협업 정보를 불러오지 못했습니다" : "협업 정보 확인 중"}</h3>
            <p className="small-muted">
              {error
                ? "다시 불러오기를 눌러 현재 조건을 확인해 주세요."
                : "상대와 협업 조건을 확인하고 있습니다."}
            </p>
          </section>
        </ChatDetailPanel>
        <div className="chat-room-loading">
          {error ? (
            <div role="alert" className="notice">
              {error}
              <button className="button quiet" onClick={() => setRetry((v) => v + 1)}>
                다시 불러오기
              </button>
              <button className="button quiet" onClick={onBack}>
                돌아가기
              </button>
            </div>
          ) : (
            <ChatRoomLoading />
          )}
        </div>
      </>
    );
  const name = side === "business" ? context.channel_title : context.company_name;
  const external =
    side === "business"
      ? youtubeChannelUrl(context.channel_youtube_id)
      : safeExternalUrl(context.company_website);
  const firstUnread = room?.messages.find(
    (item) => !item.mine && item.id > initialRead.current,
  )?.id;
  const preparingPanel = (
    <ChatDetailPanel open={panel} title="협업 관리" onClose={() => setPanel(false)} autosave>
      <section className="management-section">
        <h3>{askFirst ? "새 문의" : "제안 준비"}</h3>
        <dl className="detail-list">
          <div>
            <dt>상대</dt>
            <dd>{name}</dd>
          </div>
          <div>
            <dt>{side === "creator" ? "발신 채널" : "대상 채널"}</dt>
            <dd>{context.channel_title}</dd>
          </div>
          <div>
            <dt>진행 단계</dt>
            <dd>{askFirst ? "문의 작성" : "제안 작성"}</dd>
          </div>
        </dl>
        <p className="small-muted">
          작성한 조건은 제안 접수 후 상대와 협의합니다. 아직 합의한 조건과 일정은 없습니다.
        </p>
      </section>
    </ChatDetailPanel>
  );
  if (!inquiryId && !askFirst)
    return (
      <>
        {preparingPanel}
        <section className="inquiry-chat ph-no-capture">
          <div className="chat-main-header">
            <button className="button quiet" onClick={onBack} aria-label="탐색으로 돌아가기">
              <ChatIcon name="back" />
            </button>
            <h2>{name}에 제안</h2>
            <button
              className="button quiet chat-info-button context-panel-trigger context-mobile-only"
              aria-label="협업 관리"
              aria-expanded={panel}
              onClick={() => setPanel(true)}
            >
              <ChatIcon name="info" />
              <span>협업 관리</span>
            </button>
          </div>
          <div className="management-section">
            <ProposalForm
              key={`${side}:${context.channel_id}:${context.advertiser_id}`}
              side={side}
              csrf={csrf}
              channelId={context.channel_id}
              channelName={context.channel_title}
              advertiserId={context.advertiser_id}
              accountLinked={context.company_account_linked}
              deliveryAvailable={context.company_delivery_available}
              initialType={context.ppl_type}
              onChanged={onChanged}
              onOpenThread={onOpenThread}
            />
            <button
              className="button quiet"
              onClick={() => guardNavigation(() => setAskFirst(true))}
            >
              조건 미정 문의하기
            </button>
          </div>
        </section>
      </>
    );
  return (
    <>
      <div className="chat-main-header inquiry-header">
        <button
          className="button quiet chat-overview-return"
          onClick={onBack}
          aria-label="이전 화면으로"
        >
          <ChatIcon name="back" />
        </button>
        <a
          className="workspace-room-header"
          href={external || undefined}
          target="_blank"
          rel="noopener noreferrer"
        >
          <DiscoveryAvatar
            src={side === "business" ? context.channel_thumbnail : context.company_logo_url}
            name={name}
            company={side === "creator"}
          />
          <span className="workspace-room-identity">
            <strong>
              {name} {external ? "↗" : ""}
            </strong>
            <small>
              {[
                context.ppl_type_label || "협업 문의",
                side === "creator" ? context.channel_title : "",
                inquiryId ? (inquiry?.open ? "문의 중" : "문의 종료") : "새 문의",
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
          </span>
        </a>
        {
          <button
            className="button quiet chat-info-button context-panel-trigger context-mobile-only"
            aria-label="협업 관리"
            aria-expanded={panel}
            onClick={() =>
              guardNavigation(() => {
                records.current?.close();
                setPanel((previous) => !previous);
              })
            }
          >
            <ChatIcon name="info" />
            <span>협업 관리</span>
          </button>
        }
      </div>
      <section className="collab-room chat-room inquiry-room" aria-label="채팅방">
        <div className="chat-conversation">
          {inquiryId && room?.record_tools ? (
            <ChatRecords
              thread={"inquiry:" + inquiryId}
              prefix={prefix}
              csrf={csrf}
              fileHref={(id) => `/api/${endpoint}files/${id}/`}
              actionRef={records}
              onOpenChange={setRecordsOpen}
              archive={
                room.personal_archive
                  ? {
                      archived: !!room.archived,
                      canArchive: true,
                      onChanged: (archived) => {
                        accessEpoch.current++;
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
              onJump={(messages, id, hasOlder) => {
                const current = roomRef.current;
                if (!current) return;
                nearBottom.current = false;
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
                  const node = scroll.current?.querySelector<HTMLElement>(
                    `[data-message-id="${id}"]`,
                  );
                  node?.scrollIntoView({ block: "center" });
                  node?.focus({ preventScroll: true });
                });
              }}
            />
          ) : null}
          {error ? (
            <p className="notice chat-error" role="alert">
              {error}
              <button
                className="inline-action"
                onClick={() => (closeLocked ? void reconcileClose() : setRetry((v) => v + 1))}
              >
                다시 불러오기
              </button>
            </p>
          ) : null}
          <div
            className="room-messages ph-no-capture"
            ref={scroll}
            aria-label="대화 내역"
            onScroll={() => {
              if (scroll.current) nearBottom.current = isNearBottom(scroll.current);
              if (nearBottom.current) setHasNew(false);
              markRead();
            }}
          >
            {room?.has_more ? (
              <button
                className="room-older"
                type="button"
                disabled={loadingOlder}
                onClick={() => void loadOlder(room.messages[0].id)}
              >
                {loadingOlder ? "이전 메시지를 불러오는 중…" : "이전 메시지 더 보기"}
              </button>
            ) : !room?.messages.length ? (
              <section className="inquiry-context">
                <span className="discovery-type">{context.ppl_type_label || "협업 문의"}</span>
                <h3>{"가볍게 대화를 시작하세요"}</h3>
                {context.reference_price != null ? (
                  <p>공개 확정가 {feeWonLabel(context.reference_price)} · 협의 참고용</p>
                ) : null}
                <p>궁금한 점과 원하는 협업을 이야기해 보세요. 조건은 대화하며 정리할 수 있어요.</p>
                {!inquiryId &&
                side === "creator" &&
                channels.filter((item) => item.status === "CONNECTED").length > 1 ? (
                  <Select
                    id="inquiry-channel"
                    label="문의 채널"
                    value={selectedTarget?.channel_id || ""}
                    disabled={sending || !!pending}
                    onChange={(channel_id) =>
                      setSelectedTarget((previous) => previous && { ...previous, channel_id })
                    }
                    options={channels
                      .filter((item) => item.status === "CONNECTED")
                      .map((item) => ({ value: item.id, label: channelTitle(item) }))}
                  />
                ) : null}
              </section>
            ) : null}
            {room?.messages.map((message, index) => (
              <div
                className="chat-entry"
                tabIndex={-1}
                key={message.id}
                data-message-id={message.id}
              >
                {!index ||
                messageDate(message.created_at) !==
                  messageDate(room.messages[index - 1].created_at) ? (
                  <p className="chat-date">{messageDate(message.created_at)}</p>
                ) : null}
                {historyGap === message.id ? (
                  <button className="room-older" onClick={() => records.current?.jump(historyGap)}>
                    이후 메시지 불러오기
                  </button>
                ) : null}
                {firstUnread === message.id ? <UnreadDivider /> : null}
                <ChatBubble
                  message={message}
                  unread={message.mine && message.id > room.peer_last_read}
                  files={
                    Array.isArray(message.payload.files)
                      ? (message.payload.files as RoomFile[])
                      : []
                  }
                  fileHref={(id) => `/api/${endpoint}files/${id}/`}
                  onReply={
                    room.record_tools && room.open && !pending && !sending
                      ? (message) => {
                          setReply({
                            id: message.id,
                            side: message.side,
                            text: message.text.slice(0, 160) || "첨부 자료",
                          });
                          scroll.current?.parentElement
                            ?.querySelector<HTMLTextAreaElement>("textarea")
                            ?.focus();
                        }
                      : undefined
                  }
                  onJump={(id) => records.current?.jump(id)}
                />
              </div>
            ))}
          </div>
          {hasNew ? (
            <button
              className="chat-new-message"
              onClick={() => {
                nearBottom.current = true;
                scroll.current?.scrollTo({ top: scroll.current.scrollHeight });
                setHasNew(false);
              }}
            >
              <ChatIcon name="down" />새 메시지
            </button>
          ) : null}
          <span className="sr-only" role="status">
            {hasNew ? "새 메시지가 도착했습니다. 새 메시지 버튼으로 이동할 수 있습니다." : ""}
          </span>
          {inquiry?.open ? (
            <div className="inquiry-terms-action context-mobile-only">
              <button
                className="inline-action"
                onClick={() =>
                  guardNavigation(() => {
                    records.current?.close();
                    setPanel(true);
                    setTermsOpen(true);
                  })
                }
              >
                협업 조건 정리
              </button>
            </div>
          ) : null}
          {reply ? (
            <div className="chat-reply-preview">
              <small>{reply.side === "business" ? "광고주" : "인플루언서"}에게 답장</small>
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
            open={room?.open ?? true}
            blocked={room?.can_send === false}
            reason={room?.send_block_reason}
            sending={sending || closeLocked}
            pending={!!pending}
            uploading={uploading}
            attachmentError={attachmentError}
            error={sendError}
            onClearError={() => setSendError("")}
            files={files}
            onAttach={inquiryId ? (file) => void upload(file) : undefined}
            onRemove={(id) => setFiles((previous) => previous.filter((file) => file.id !== id))}
            placeholder={
              inquiryId ? "메시지를 입력하세요" : "궁금한 점이나 협업 이야기를 남겨보세요"
            }
          />
        </div>
        {!inquiryId ? (
          preparingPanel
        ) : !recordsOpen ? (
          <ChatDetailPanel open={panel} title="협업 관리" onClose={() => setPanel(false)}>
            <section className="management-section">
              <h3>문의 요약</h3>
              <dl className="detail-list">
                <div>
                  <dt>상대</dt>
                  <dd>{name}</dd>
                </div>
                <div>
                  <dt>진행 단계</dt>
                  <dd>{inquiry?.open ? "문의·조건 협의" : "종료"}</dd>
                </div>
              </dl>
            </section>
            {inquiry?.open ? (
              <details
                className="management-section"
                open={termsOpen}
                onToggle={(event) => setTermsOpen(event.currentTarget.open)}
              >
                <DisclosureSummary>협업 조건 정리</DisclosureSummary>
                <InquiryTerms
                  inquiry={inquiry}
                  side={side}
                  csrf={csrf}
                  onChanged={onChanged}
                  onOpenThread={onOpenThread}
                />
              </details>
            ) : null}
            {inquiryId ? (
              <section className="management-section">
                <h3>문의·신고</h3>
                <ReportButton inquiryId={inquiryId} side={side} csrf={csrf} />
                {inquiry?.open ? (
                  <button
                    className="button quiet"
                    disabled={sending || closeLocked}
                    onClick={() => {
                      setError("");
                      setConfirmClose(true);
                    }}
                  >
                    문의 종료
                  </button>
                ) : null}
              </section>
            ) : null}
          </ChatDetailPanel>
        ) : null}
      </section>
      {confirmClose ? (
        <EndingConfirmation
          action="문의 종료"
          target={[
            name,
            context.ppl_type_label || "협업 문의",
            side === "creator" ? context.channel_title : "",
          ]
            .filter(Boolean)
            .join(" · ")}
          busy={sending}
          error={error}
          onCancel={() => setConfirmClose(false)}
          onConfirm={() => void closeInquiry()}
          confirmDisabled={closeLocked}
          onRetry={closeLocked ? () => void reconcileClose() : undefined}
        />
      ) : null}
    </>
  );
}

function InquiryTerms({
  inquiry,
  side,
  csrf,
  onChanged,
  onOpenThread,
}: {
  inquiry: Inquiry;
  side: "business" | "creator";
  csrf: string;
  onChanged: (thread?: string, replacedThread?: string) => Promise<void>;
  onOpenThread: (id: string) => void;
}) {
  return (
    <ProposalForm
      key={`${side}:${inquiry.id}:${inquiry.channel_id}`}
      side={side}
      csrf={csrf}
      channelId={inquiry.channel_id}
      channelName={inquiry.channel_title}
      advertiserId={inquiry.advertiser_id}
      accountLinked={inquiry.company_account_linked}
      deliveryAvailable={inquiry.company_delivery_available}
      inquiryId={inquiry.id}
      initialType={inquiry.ppl_type}
      onChanged={onChanged}
      onOpenThread={onOpenThread}
    />
  );
}
