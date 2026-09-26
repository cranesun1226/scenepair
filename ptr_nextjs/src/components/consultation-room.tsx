"use client";

import { createResizeObserver } from "./resize-observer";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/creator-api";
import { matchingApi, type Campaign, type Consultation, type RoomMessage } from "@/lib/matching-api";
import { isNearBottom, prepareMessage, type PendingMessage } from "@/lib/room-workflow";
import type { RoomDraft } from "./collab-room";
import { ChatComposer } from "./chat-composer";
import { ChatBubble, MessageTime, UnreadDivider, messageDate } from "./chat-message";
import { ChatIcon } from "./chat-icon";
import { LoadingBlock } from "./ui";

export function ConsultationRoom({ campaign, csrf, onChanged, onError, draft, onDraft, embedded = false }: {
  campaign: Campaign; csrf: string; onChanged: () => Promise<void>; onError: (value: string) => void;
  draft?: RoomDraft; onDraft?: (draft: RoomDraft) => void; embedded?: boolean;
}) {
  const [room, setRoom] = useState<Consultation>();
  const [text, setText] = useState(draft?.text || "");
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [sending, setSending] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [error, setError] = useState("");
  const [sendError, setSendError] = useState(draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지로 다시 확인해 주세요." : "");
  const [hasNew, setHasNew] = useState(false);
  const [connected, setConnected] = useState(true);
  const scroll = useRef<HTMLDivElement>(null);
  const roomRef = useRef<Consultation | undefined>(undefined);
  const active = useRef(true);
  const sendingRef = useRef(false);
  const loading = useRef(false);
  const nearBottom = useRef(true);
  const olderAnchor = useRef<{ top: number; height: number } | null>(null);
  const initialRead = useRef(0);
  const marked = useRef(0);
  const marking = useRef(false);
  const callbacks = useRef({ onChanged, onError, onDraft });
  const endpoint = `business/campaigns/${campaign.id}/consultation/`;
  useEffect(() => { callbacks.current = { onChanged, onError, onDraft }; });
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  useEffect(() => { callbacks.current.onDraft?.({ text, files: [], pending }); }, [text, pending]);

  const load = useCallback(async (before = 0) => {
    if (!active.current || loading.current || sendingRef.current) return;
    loading.current = true;
    try {
      let cursor = before ? 0 : roomRef.current?.messages.at(-1)?.id || 0;
      for (;;) {
        const data = await matchingApi<Consultation>(endpoint + (before ? `?before=${before}` : cursor ? `?after=${cursor}` : ""));
        if (!active.current) return;
        const previous = roomRef.current;
        if (!previous) { initialRead.current = data.last_read; marked.current = data.last_read; }
        if (before && scroll.current) olderAnchor.current = { top: scroll.current.scrollTop, height: scroll.current.scrollHeight };
        const messages = previous ? Array.from(new Map([...previous.messages, ...data.messages].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id) : data.messages;
        const next = { ...data, messages, last_id: Math.max(data.last_id, previous?.last_id || 0), has_more: before ? data.has_more : previous?.has_more ?? data.has_more };
        roomRef.current = next; setRoom(next); setConnected(true); setError("");
        if (data.last_id !== previous?.last_id) void callbacks.current.onChanged().catch(() => {});
        const fetched = data.messages.at(-1)?.id || 0;
        if (before || !cursor || !fetched || fetched >= data.last_id) return;
        cursor = fetched;
      }
    } finally { loading.current = false; }
  }, [endpoint]);

  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState !== "visible") return;
      void load().catch(e => { if (active.current) { setConnected(false); if (!roomRef.current) setError(e.message); } });
    };
    refresh();
    const timer = setInterval(refresh, 5000);
    document.addEventListener("visibilitychange", refresh);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [load]);

  const markRead = useCallback(() => {
    const host = scroll.current;
    if (!host || marking.current || document.visibilityState !== "visible" || host.closest("[inert]") || document.querySelector('dialog[open][aria-modal="true"]')) return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = marked.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach(node => {
      const rect = node.getBoundingClientRect();
      if (rect.bottom > bounds.top && rect.bottom <= bounds.bottom + 1) last = Math.max(last, Number(node.dataset.messageId));
    });
    if (last <= marked.current) return;
    marking.current = true;
    void matchingApi(endpoint + "read/", csrf, { last_read_id: last }).then(() => {
      marked.current = Math.max(last, marked.current);
      void callbacks.current.onChanged().catch(() => {});
    }).catch(() => {}).finally(() => { marking.current = false; });
  }, [endpoint, csrf]);
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node) return;
    if (olderAnchor.current) {
      node.scrollTop = olderAnchor.current.top + node.scrollHeight - olderAnchor.current.height;
      olderAnchor.current = null;
    } else if (nearBottom.current) { node.scrollTop = node.scrollHeight; setHasNew(false); }
    else setHasNew(true);
    markRead();
  }, [room?.messages.length, markRead]);
  useEffect(() => {
    const node = scroll.current;
    if (!node) return;
    const observer = createResizeObserver(() => { if (nearBottom.current) node.scrollTop = node.scrollHeight; markRead(); });
    observer.observe(node);
    const timer = setInterval(markRead, 3000);
    return () => { observer.disconnect(); clearInterval(timer); };
  }, [room !== undefined, markRead]);

  async function send() {
    if (sendingRef.current || (!pending && (!text.trim() || !roomRef.current?.open))) return;
    const message = prepareMessage(pending, text, [], () => crypto.randomUUID());
    sendingRef.current = true; setSending(true); setPending(message); setSendError("");
    callbacks.current.onDraft?.({ text, files: [], pending: message });
    try {
      const result = await matchingApi<{ message: RoomMessage }>(endpoint + "messages/", csrf, { text: message.text, client_key: message.client_key });
      callbacks.current.onDraft?.({ text: "", files: [], pending: null });
      if (!active.current) return;
      const previous = roomRef.current;
      if (previous) {
        const messages = Array.from(new Map([...previous.messages, result.message].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id);
        const next = { ...previous, messages, last_id: Math.max(previous.last_id, result.message.id) };
        nearBottom.current = true; roomRef.current = next; setRoom(next);
      }
      setText(""); setPending(null);
      void callbacks.current.onChanged().catch(() => {});
    } catch (e) {
      if (e instanceof ApiError && ["VALIDATION_ERROR", "INVALID_REQUEST", "CSRF_EXPIRED"].includes(e.code)) {
        callbacks.current.onDraft?.({ text, files: [], pending: null });
        if (active.current) setPending(null);
      }
      if (active.current) setSendError((e as Error).message);
    } finally { sendingRef.current = false; if (active.current) { setSending(false); void load().catch(() => {}); } }
  }
  async function older() {
    if (loadingOlder || !roomRef.current?.messages.length) return;
    setLoadingOlder(true);
    try { await load(roomRef.current.messages[0].id); } catch (e) { setError((e as Error).message); }
    finally { if (active.current) setLoadingOlder(false); }
  }
  const firstUnread = room?.messages.find(item => !item.mine && item.id > initialRead.current)?.id;
  return <section className={`consultation-room chat-room ph-no-capture${embedded ? " consultation-room--embedded" : ""}`} aria-label="상담 채팅방">
    {!embedded ? <div className="workspace-room-heading"><span>포투런 상담</span><h2>{campaign.title || campaign.brand}</h2></div> : null}
    {!connected && room ? <p className="chat-connection" role="status">연결을 복구하고 있습니다. 대화는 자동으로 다시 불러옵니다.</p> : null}
    {error ? <div className="notice chat-error" role="alert">{error}<button className="button quiet" onClick={() => void load().catch(e => setError(e.message))}>다시 불러오기</button></div> : null}
    {!room && !error ? <LoadingBlock label="상담을 불러오고 있습니다…" /> : null}
    <div className="workspace-conversation room-messages" ref={scroll} aria-label="상담 대화 내역" onScroll={() => { if (scroll.current) nearBottom.current = isNearBottom(scroll.current); if (nearBottom.current) setHasNew(false); markRead(); }}>
      {room?.has_more ? <button className="room-older" disabled={loadingOlder} onClick={() => void older()}>이전 메시지 더 보기</button> : <div className="chat-entry"><div className="consultation-intro"><ChatIcon name="info" /><div><strong>광고 의뢰 접수</strong><p>{campaign.brand} · {campaign.schedule}</p><span>{campaign.public_note || campaign.status_label}</span></div></div></div>}
      {room?.messages.map((message, index) => <div className="chat-entry" data-message-id={message.id} key={message.id}>
        {!index || messageDate(message.created_at) !== messageDate(room.messages[index - 1].created_at) ? <p className="chat-date">{messageDate(message.created_at)}</p> : null}
        {firstUnread === message.id ? <UnreadDivider /> : null}
        {message.kind === "SYSTEM" ? <div className="room-system"><p>{message.text}</p><MessageTime value={message.created_at} /></div> : <ChatBubble message={message} />}
      </div>)}
    </div>
    {hasNew ? <button className="chat-new-message" onClick={() => { nearBottom.current = true; scroll.current?.scrollTo({ top: scroll.current.scrollHeight }); setHasNew(false); }}><ChatIcon name="down" />새 메시지</button> : null}
    {room ? <ChatComposer text={text} onTextChange={setText} onSend={() => void send()} open={room.open} blocked={!room.open} reason="상담이 종료되었습니다. 기록을 확인할 수 있습니다." sending={sending} pending={!!pending} error={sendError} onClearError={() => setSendError("")} label="상담 메시지 입력" placeholder="포투런에 메시지를 보내세요" /> : null}
  </section>;
}
