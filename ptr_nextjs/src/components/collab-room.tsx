"use client";

import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode, type Ref } from "react";
import { ApiError, timestamp } from "@/lib/creator-api";
import { matchingApi, type Offer, type QuickPhrase, type ReviewComment, type Room, type RoomFile, type RoomMessage, type Submission } from "@/lib/matching-api";
import { isNearBottom, parseTimecode, prepareMessage, reviewTarget, submissionAction, type PendingMessage } from "@/lib/room-workflow";
import { BlockButton, ReportButton } from "./safety-report";
import { Badge, EmptyState, LoadingBlock } from "./ui";
import { ChatDetailPanel } from "./chat-detail-panel";

const STEPS = [
  { key: "NONE", label: "조건 협의" }, { key: "BRIEF", label: "가이드" },
  { key: "PRODUCTION", label: "제작" }, { key: "REVIEW", label: "검수" },
  { key: "SCHEDULED", label: "공개 예정" }, { key: "LIVE", label: "공개" }, { key: "SETTLED", label: "완료" },
];
const ACTION_LABELS: Record<string, string> = {
  share_brief: "제작 가이드 전달", acknowledge_brief: "가이드 확인", submit_plan: "기획안 제출",
  submit_draft: "초안 제출", report_live: "공개 링크 등록", verify_live: "공개 확인",
  report_settlement: "외부 지급 완료 보고", confirm_settlement: "수령 확인", review: "제작물 검수",
  overview: "제작물·진행 기록", manage: "대화 관리", brief: "제작 가이드", submission: "제작물·검수 의견",
};
const SIDE_LABELS: Record<string, string> = { operator: "포투런", business: "광고주", creator: "인플루언서" };
const SUBMISSION_LABELS: Record<string, string> = { PLAN: "기획안", DRAFT: "초안" };
const COMMENT_KINDS = [{ value: "REQUIRED", label: "필수 수정" }, { value: "SUGGESTION", label: "권고" }, { value: "QUESTION", label: "질문" }];
const COMMENT_KIND_LABELS: Record<string, string> = { REQUIRED: "필수 수정", SUGGESTION: "권고", QUESTION: "질문" };
const LIVE_CHECKS = [
  { key: "paid_promotion", label: "유료 프로모션 표시" }, { key: "description_tag", label: "더보기란 광고 표기" },
  { key: "pinned_comment", label: "고정댓글·링크" }, { key: "link_works", label: "링크 정상 동작" },
];
function secondsLabel(seconds: number | null) {
  return seconds == null ? "" : Math.floor(seconds / 60) + ":" + String(Math.floor(seconds % 60)).padStart(2, "0");
}
function fileSize(size: number) {
  return size >= 1048576 ? (size / 1048576).toFixed(1) + "MB" : Math.max(1, Math.ceil(size / 1024)) + "KB";
}
function messageFiles(message: RoomMessage): RoomFile[] {
  return Array.isArray(message.payload.files) ? message.payload.files as RoomFile[] : [];
}
export type RoomDraft = { text: string; files: RoomFile[]; pending: PendingMessage | null };
export type CollabRoomActions = { openAction: (key: string) => boolean; closeDetails: () => void };
type ContextPanel = { title: string; content: ReactNode };

export function CollabRoom({ offer, side, csrf, onChanged, actionRef, intro, contextPanel, onCloseContext, draft, onDraft }: {
  offer: Offer; side: "business" | "creator"; csrf: string; onChanged?: () => Promise<void>; actionRef?: Ref<CollabRoomActions>;
  intro?: ReactNode; contextPanel?: ContextPanel; onCloseContext?: () => void; draft?: RoomDraft; onDraft?: (draft: RoomDraft) => void;
}) {
  const [room, setRoom] = useState<Room>();
  const [text, setText] = useState(draft?.text || "");
  const [files, setFiles] = useState<RoomFile[]>(draft?.files || []);
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [phrases, setPhrases] = useState<QuickPhrase[]>([]);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [sendError, setSendError] = useState(draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지를 다시 보내 확인해 주세요." : "");
  const [form, setForm] = useState("");
  const [target, setTarget] = useState<number | null>(null);
  const [live, setLive] = useState(true);
  const [hasNew, setHasNew] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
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
  const onCloseContextRef = useRef(onCloseContext);
  const activeRef = useRef(true);
  const loadingRef = useRef(false);
  const mutationVersion = useRef(0);
  const currentDraft = useRef<RoomDraft>({ text, files, pending });
  const prefix = side === "business" ? "business" : "matching";
  const endpoint = prefix + "/offers/" + offer.id + "/room/";
  useEffect(() => { roomRef.current = room; changedRef.current = onChanged; draftRef.current = onDraft; onCloseContextRef.current = onCloseContext; });
  useEffect(() => { activeRef.current = true; return () => { activeRef.current = false; }; }, []);
  useEffect(() => { currentDraft.current = { text, files, pending }; draftRef.current?.(currentDraft.current); }, [text, files, pending]);
  useLayoutEffect(() => {
    const input = textareaRef.current;
    if (input) { input.style.height = "0px"; input.style.height = Math.min(132, Math.max(44, input.scrollHeight)) + "px"; }
  }, [text]);

  const load = useCallback(async () => {
    if (!activeRef.current || loadingRef.current || actingRef.current || sendingRef.current) return;
    const version = mutationVersion.current;
    loadingRef.current = true;
    try {
      let cursor = roomRef.current?.messages.at(-1)?.id || 0;
      for (;;) {
        const data = await matchingApi<{ room: Room }>(endpoint + (cursor ? "?after=" + cursor : ""));
        if (!activeRef.current || version !== mutationVersion.current) return;
        if (!roomRef.current) { lastReadRef.current = data.room.last_read; markedRef.current = data.room.last_read; }
        const previous = roomRef.current;
        const messages = previous ? Array.from(new Map([...previous.messages, ...data.room.messages].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id) : data.room.messages;
        const next = { ...data.room, messages, has_more: previous?.has_more ?? data.room.has_more };
        roomRef.current = next;
        setRoom(next);
        const fetched = data.room.messages.at(-1)?.id || 0;
        if (!cursor || !fetched || fetched >= data.room.last_id) return;
        cursor = fetched;
      }
    } finally { loadingRef.current = false; }
  }, [endpoint]);

  useEffect(() => {
    void load().catch(e => { if (activeRef.current) setError(e.message); });
    void matchingApi<{ phrases: QuickPhrase[] }>(prefix + "/phrases/").then(result => { if (activeRef.current) setPhrases(result.phrases); }).catch(() => {});
  }, [load, prefix]);

  // SSE가 상태 갱신 신호를 보내고, 증분 API가 순서·누락·중복을 정리한다.
  useEffect(() => {
    if (!room) return;
    const source = new EventSource("/api/" + endpoint + "events/?after=" + (roomRef.current?.messages.at(-1)?.id || 0));
    const refresh = () => {
      if (document.visibilityState === "visible") void load().catch(() => setLive(false));
    };
    source.onopen = () => { setLive(true); refresh(); };
    source.onmessage = () => { refresh(); void changedRef.current?.().catch(() => {}); };
    source.onerror = () => setLive(false);
    // 읽음·비메시지 변경도 갱신하고 SSE 연결 유실을 복구한다.
    const timer = setInterval(refresh, 15000);
    document.addEventListener("visibilitychange", refresh);
    return () => { source.close(); clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [room !== undefined, endpoint, load]);

  const markVisibleRead = useCallback(() => {
    const host = scrollRef.current;
    if (!host || readBusy.current || document.visibilityState !== "visible" || document.querySelector('dialog[open][aria-modal="true"]') || host.closest("[inert]")) return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = markedRef.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach(node => {
      const rect = node.getBoundingClientRect();
      if (rect.bottom <= bounds.bottom + 1 && rect.bottom > bounds.top) last = Math.max(last, Number(node.dataset.messageId));
    });
    if (last <= markedRef.current) return;
    readBusy.current = true;
    void matchingApi(endpoint + "read/", csrf, { last_read_id: last }).then(() => {
      markedRef.current = Math.max(markedRef.current, last);
      void changedRef.current?.().catch(() => {});
    }).catch(() => {}).finally(() => { readBusy.current = false; });
  }, [endpoint, csrf]);

  useLayoutEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    if (olderAnchor.current) {
      node.scrollTop = olderAnchor.current.top + node.scrollHeight - olderAnchor.current.height;
      olderAnchor.current = null;
    } else if (nearBottomRef.current) {
      node.scrollTop = node.scrollHeight;
      setHasNew(false);
    } else setHasNew(true);
    markVisibleRead();
  }, [room?.messages.length, markVisibleRead]);
  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    const observer = new ResizeObserver(() => {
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
    return () => { cancelAnimationFrame(frame); clearInterval(timer); document.removeEventListener("visibilitychange", mark); window.removeEventListener("focus", mark); };
  }, [markVisibleRead, form, contextPanel]);

  function openDetail(key: string, id: number | null = null) {
    if (actingRef.current) return;
    onCloseContextRef.current?.(); setTarget(id); setForm(key); setError("");
  }
  useImperativeHandle(actionRef, () => ({
    closeDetails() { if (!actingRef.current) setForm(""); },
    openAction(key) {
      if (!room || actingRef.current) return false;
      if (key === "overview" || key === "manage") { openDetail(key); return true; }
      const action = key === "submit_work" ? submissionAction(room) : key;
      if (!room.actions.includes(action) || !ACTION_LABELS[action]) return false;
      openDetail(action, action === "review" ? reviewTarget(room)?.id ?? null : null);
      return true;
    },
  }), [room]);

  async function act(action: string, data: Record<string, unknown> = {}) {
    if (actingRef.current) return;
    mutationVersion.current += 1;
    actingRef.current = true; setBusy(true); setError("");
    try {
      const result = await matchingApi<{ room: Room }>(endpoint + "progress/", csrf, { action, ...data });
      const previous = roomRef.current;
      const messages = Array.from(new Map([...(previous?.messages || []), ...result.room.messages].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id);
      const next = { ...result.room, messages, has_more: previous?.has_more ?? result.room.has_more };
      roomRef.current = next; setRoom(next);
      // 반영 체크는 검수 화면에서 계속 작업할 수 있다.
      if (action !== "resolve_comment") setForm("");
      void changedRef.current?.().catch(() => {});
    } catch (e) { setError((e as Error).message); }
    finally { actingRef.current = false; setBusy(false); }
  }
  async function send(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (sendingRef.current || uploading || (!pending && !text.trim() && !files.length)) return;
    const message = prepareMessage(pending, text, files.map(item => item.id), () => crypto.randomUUID());
    mutationVersion.current += 1;
    sendingRef.current = true; setSending(true); setPending(message); setSendError("");
    draftRef.current?.({ text, files, pending: message });
    try {
      const result = await matchingApi<{ message: RoomMessage }>(endpoint + "messages/", csrf, message);
      const previous = roomRef.current;
      if (previous) {
        const messages = Array.from(new Map([...previous.messages, result.message].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id);
        const next = { ...previous, messages, last_id: Math.max(previous.last_id, result.message.id) };
        nearBottomRef.current = true; roomRef.current = next; setRoom(next);
      }
      setText(""); setFiles([]); setPending(null);
      draftRef.current?.({ text: "", files: [], pending: null });
      void load().catch(() => {});
      void changedRef.current?.().catch(() => {});
    } catch (e) {
      // 명시적인 입력 거절만 편집을 허용한다. 응답 유실은 같은 키로 결과를 확인한다.
      if (e instanceof ApiError && ["VALIDATION_ERROR", "INVALID_REQUEST", "CSRF_EXPIRED"].includes(e.code)) setPending(null);
      setSendError((e as Error).message);
    }
    finally { sendingRef.current = false; setSending(false); void load().catch(() => {}); }
  }
  async function uploadFile(list: FileList | null) {
    const upload = list?.[0];
    if (!upload || files.length >= 5 || uploading || pending) return;
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (upload.size > 10 * 1024 * 1024) { setError("10MB 이하의 파일을 첨부해 주세요."); return; }
    setUploading(true); setError("");
    try {
      const data = new FormData(); data.append("file", upload);
      const result = await matchingApi<{ file: RoomFile }>(endpoint + "files/", csrf, data);
      const nextDraft = { ...currentDraft.current, files: [...currentDraft.current.files, result.file] };
      currentDraft.current = nextDraft; draftRef.current?.(nextDraft);
      setFiles(previous => [...previous, result.file]);
    } catch (e) { setError((e as Error).message); }
    finally { setUploading(false); }
  }
  async function loadOlder() {
    const first = roomRef.current?.messages[0];
    const node = scrollRef.current;
    if (!first || !node || busy) return;
    setBusy(true); setError("");
    try {
      const data = await matchingApi<{ room: Room }>(endpoint + "?before=" + first.id);
      olderAnchor.current = { height: node.scrollHeight, top: node.scrollTop };
      const previous = roomRef.current!;
      const messages = Array.from(new Map([...data.room.messages, ...previous.messages].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id);
      const next = { ...previous, messages, has_more: data.room.has_more };
      roomRef.current = next; setRoom(next);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function savePhrase() {
    const value = text.trim();
    if (!value || phrases.some(item => item.text === value)) return;
    try {
      const result = await matchingApi<{ phrase: QuickPhrase }>(prefix + "/phrases/", csrf, { text: value });
      setPhrases(previous => previous.some(item => item.id === result.phrase.id) ? previous : [...previous, result.phrase]);
    } catch (e) { setError((e as Error).message); }
  }
  async function dropPhrase(id: number) {
    try { await matchingApi(prefix + "/phrases/" + id + "/delete/", csrf, {}); setPhrases(previous => previous.filter(item => item.id !== id)); }
    catch (e) { setError((e as Error).message); }
  }
  const fileHref = (id: string) => "/api/" + endpoint + "files/" + id + "/";
  if (!room) return <div className="chat-room-loading">{error ? <div role="alert" className="notice"><p>{error}</p><button className="button quiet" onClick={() => { setError(""); void load().catch(e => setError(e.message)); }}>다시 불러오기</button></div> : <LoadingBlock label="채팅방을 불러오고 있습니다…" />}</div>;
  const firstUnread = room.messages.find(item => !item.mine && item.id > lastReadRef.current)?.id;
  const blocked = room.can_send === false || !room.open;
  const stepIndex = Math.max(0, STEPS.findIndex(step => step.key === room.progress));
  const selectedBrief = target ? room.briefs?.find(item => item.id === target) : room.brief;
  const displayedRoom = form === "brief" || form === "acknowledge_brief" ? { ...room, brief: selectedBrief || null, submissions: [], publication: null, settlement: null }
    : form === "confirm_settlement" ? { ...room, brief: null, submissions: [], publication: null }
    : target && ["review", "submission"].includes(form) ? { ...room, brief: null, submissions: room.submissions.filter(item => item.id === target), publication: null, settlement: null } : room;
  return <section className="collab-room chat-room" aria-label="채팅방">
    <div className="chat-conversation">
      {!live ? <p className="chat-connection" role="status">연결을 복구하고 있습니다. 대화는 자동으로 다시 불러옵니다.</p> : null}
      {error && !form ? <div role="alert" className="notice chat-error">{error}</div> : null}
      <div className="room-messages ph-no-capture" ref={scrollRef} aria-label="대화 내역" onScroll={() => {
        if (scrollRef.current) nearBottomRef.current = isNearBottom(scrollRef.current);
        if (nearBottomRef.current) setHasNew(false);
        markVisibleRead();
      }}>
        {room.has_more ? <button type="button" className="room-older" disabled={busy} onClick={() => void loadOlder()}>이전 메시지 더 보기</button> : intro}
        {room.messages.map((message, index) => <div className="chat-entry" data-message-id={message.id} key={message.id}>
          {!index || message.created_at.slice(0, 10) !== room.messages[index - 1].created_at.slice(0, 10) ? <p className="chat-date">{new Date(message.created_at).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric" })}</p> : null}
          <RoomEntry message={message} room={room} onOpen={openDetail} unreadMarker={firstUnread === message.id} peerUnread={message.mine && message.id > room.peer_last_read} fileHref={fileHref} />
        </div>)}
        {!room.messages.length ? <EmptyState title="여기서 대화를 시작하세요" description="궁금한 점을 묻고, 협업 내용을 함께 조율해 보세요." /> : null}
      </div>
      {hasNew ? <button type="button" className="chat-new-message" onClick={() => { nearBottomRef.current = true; scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); setHasNew(false); }}>새 메시지 ↓</button> : null}
      <div className="chat-composer-dock">
        {room.open || pending ? <form className="room-composer" onSubmit={send}>
          {sendError ? <div className="chat-send-error" role="alert"><span>{pending ? "전송 확인 필요" : "전송 실패"} · {sendError}</span><button type="button" className="button quiet" disabled={sending} onClick={() => void send()}>다시 보내기</button>{!pending ? <button type="button" className="button quiet" onClick={() => { setSendError(""); textareaRef.current?.focus(); }}>수정하기</button> : <small>본문과 첨부를 유지해 중복 전송 없이 결과를 확인합니다.</small>}</div> : null}
          {blocked ? <p className="chat-send-hint" role="status">{room.send_block_reason || "현재 대화를 보낼 수 없습니다."}</p> : null}
          {files.length ? <ul className="composer-files">{files.map(item => <li key={item.id}><span>{item.filename} <small>({fileSize(item.size)})</small></span><button type="button" disabled={!!pending || sending} aria-label={item.filename + " 첨부 취소"} onClick={() => setFiles(previous => previous.filter(file => file.id !== item.id))}>×</button></li>)}</ul> : null}
          <div className="composer-tools">
            <button type="button" className="button quiet chat-attach" disabled={blocked || uploading || !!pending || files.length >= 5} aria-label={uploading ? "파일 업로드 중" : "파일 첨부"} onClick={() => fileInputRef.current?.click()}>{uploading ? "…" : "+"}</button>
            <input ref={fileInputRef} type="file" hidden accept=".pdf,.png,.jpg,.jpeg,.txt,.hwp,.docx,.pptx,.xlsx,.zip" onChange={event => void uploadFile(event.target.files)} />
          </div>
          <textarea ref={textareaRef} aria-label="메시지 입력" maxLength={3000} rows={1} disabled={blocked || !!pending} placeholder={blocked ? "상대방의 답장을 기다리고 있어요" : "메시지를 입력하세요"} value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && window.matchMedia("(pointer: fine)").matches) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
          <button className="button primary" type="submit" disabled={sending || uploading || (!!pending && !!sendError) || (blocked && !pending) || (!text.trim() && !files.length)} aria-label={sending ? "메시지 전송 중" : "메시지 보내기"}>{sending ? "…" : "↑"}</button>
        </form> : <p className="chat-closed" role="status">{room.send_block_reason || "종료된 협업입니다. 대화 내용은 기록으로 보관됩니다."}</p>}
        <div className="chat-composer-footer">
          <details className="phrase-menu"><summary>자주 쓰는 문구</summary><div className="phrase-list">
            {phrases.map(item => <div className="phrase-item" key={item.id}><button type="button" className="phrase-text" disabled={blocked || !!pending} onClick={event => { setText(previous => (previous ? previous + "\n" : "") + item.text); event.currentTarget.closest("details")?.removeAttribute("open"); textareaRef.current?.focus(); }}>{item.text}</button><button className="phrase-delete" type="button" aria-label="문구 삭제" onClick={() => void dropPhrase(item.id)}>×</button></div>)}
            {!phrases.length ? <p className="small-muted">저장한 문구가 없습니다.</p> : null}
            <button type="button" className="button quiet" disabled={!text.trim() || phrases.length >= 10 || phrases.some(item => item.text === text.trim())} onClick={() => void savePhrase()}>현재 입력을 문구로 저장</button>
          </div></details>
          <button type="button" className="chat-text-button" onClick={() => openDetail("overview")}>제작물·진행 기록</button>
        </div>
      </div>
    </div>
    {form ? <ChatDetailPanel title={ACTION_LABELS[form] || "협업 도구"} onClose={() => { if (!busy) { setForm(""); setError(""); } }}>
      {error ? <div role="alert" className="notice">{error}</div> : null}
      {form === "share_brief" ? <BriefForm busy={busy} onSubmit={data => void act("share_brief", data)} /> : null}
      {form === "submit_plan" || form === "submit_draft" ? <SubmitForm key={form} kind={form === "submit_plan" ? "PLAN" : "DRAFT"} busy={busy} onSubmit={data => void act("submit_work", { kind: form === "submit_plan" ? "PLAN" : "DRAFT", ...data })} /> : null}
      {form === "report_live" ? <LiveForm busy={busy} onSubmit={data => void act("report_live", data)} /> : null}
      {form === "verify_live" ? <><RoomState room={{ ...room, brief: null, submissions: [], settlement: null }} side={side} busy={busy} onAct={act} expanded /><VerifyForm busy={busy} onSubmit={data => void act("verify_live", data)} /></> : null}
      {form === "report_settlement" ? <SettleForm busy={busy} onSubmit={data => void act("report_settlement", data)} /> : null}
      {["overview", "review", "submission", "brief", "acknowledge_brief", "confirm_settlement"].includes(form) ? <>
        <RoomState room={displayedRoom} side={side} busy={busy} onAct={act} expanded />
        {["acknowledge_brief", "confirm_settlement"].includes(form) && room.actions.includes(form) ? <button className="button primary" disabled={busy} onClick={() => void act(form, form === "acknowledge_brief" ? { version: room.brief?.version } : {})}>{ACTION_LABELS[form]}</button> : null}
        {form === "brief" && selectedBrief?.id === room.brief?.id && room.actions.includes("acknowledge_brief") ? <button className="button primary" disabled={busy} onClick={() => void act("acknowledge_brief", { version: selectedBrief?.version })}>이 가이드 확인</button> : null}
        {form === "overview" ? <div className="chat-tool-actions">{room.actions.filter(action => ACTION_LABELS[action]).map(action => <button type="button" className="button quiet" key={action} disabled={busy} onClick={() => openDetail(action, action === "review" ? reviewTarget(room)?.id ?? null : null)}>{ACTION_LABELS[action]}</button>)}</div> : null}
        {form === "overview" && !room.brief && !room.submissions.length && !room.publication && !room.settlement ? <EmptyState title="협업 기록이 쌓이는 공간이에요" description="최종 조건을 확정하면 가이드 전달과 제작을 시작할 수 있습니다." /> : null}
      </> : null}
      {form === "manage" ? <><ol className="stepper" aria-label="진행 단계">{STEPS.map((step, index) => <li key={step.key} className={index < stepIndex ? "done" : index === stepIndex ? "current" : ""}>{step.label}</li>)}</ol><ReportButton offerId={offer.id} side={side} csrf={csrf} /><BlockButton offerId={offer.id} side={side} csrf={csrf} /></> : null}
    </ChatDetailPanel> : contextPanel ? <ChatDetailPanel title={contextPanel.title} onClose={() => onCloseContext?.()}>{contextPanel.content}</ChatDetailPanel> : null}
  </section>;
}

function RoomEntry({ message, room, onOpen, unreadMarker, peerUnread, fileHref }: { message: RoomMessage; room: Room; onOpen: (key: string, id?: number | null) => void; unreadMarker: boolean; peerUnread: boolean; fileHref: (id: string) => string }) {
  const files = messageFiles(message);
  const content = <>{unreadMarker ? <div className="room-unread-divider" role="separator"><span>여기부터 새 메시지</span></div> : null}
    {message.kind === "SYSTEM" ? <p className="room-system">{message.text}<small>{timestamp(message.created_at)}</small></p>
    : message.kind === "CARD" ? <div className={`room-card-entry${message.mine ? " mine" : ""}`}><CardMessage message={message} room={room} onOpen={onOpen} /><small>{SIDE_LABELS[message.side]} · {timestamp(message.created_at)}{peerUnread ? <em className="room-peer-unread">읽음 전</em> : null}</small></div>
    : <div className={`room-bubble${message.mine ? " mine" : ""}`}>{!message.mine ? <small className="room-side">{SIDE_LABELS[message.side]}</small> : null}{message.text ? <p>{message.text}</p> : null}{files.length ? <div className="room-files">{files.map(item => <a key={item.id} className="room-file" href={fileHref(item.id)}>{item.filename} <small>({fileSize(item.size)})</small></a>)}</div> : null}<small className="room-time">{timestamp(message.created_at)}{peerUnread ? <em className="room-peer-unread">읽음 전</em> : null}</small></div>}
  </>;
  return content;
}

function CardMessage({ message, room, onOpen }: { message: RoomMessage; room: Room; onOpen: (key: string, id?: number | null) => void }) {
  const card = typeof message.payload.card === "string" ? message.payload.card : "";
  const url = typeof message.payload.url === "string" ? message.payload.url : "";
  const submission = room.submissions.find(item => item.id === message.payload.submission_id);
  const brief = room.briefs?.find(item => item.id === message.payload.brief_id) || (room.brief?.id === message.payload.brief_id ? room.brief : null);
  const required = submission?.comments.filter(item => item.kind === "REQUIRED").length || 0;
  return <div className={"room-card card-" + (card || "note")}>
    <span className="chat-card-kind">{card === "brief" ? "제작 가이드" : card === "submission" ? "제작물 제출" : card === "review" ? "검수 결과" : "협업 기록"}</span>
    <p>{message.text}</p>
    {submission ? <><Badge tone={submission.status === "APPROVED" ? "success" : submission.status === "CHANGES_REQUESTED" ? "warn" : "info"}>{submission.status_label}</Badge>{card === "review" ? <small>필수 수정 {required} · 전체 의견 {submission.comments.length}</small> : null}<button type="button" className="button quiet" onClick={() => onOpen("submission", submission.id)}>{card === "review" ? "검수 의견 보기" : room.actions.includes("review") && submission.status === "SUBMITTED" ? "검수하기" : "제출물 보기"}</button></> : null}
    {brief ? <button type="button" className="button quiet" onClick={() => onOpen("brief", brief.id)}>가이드 v{brief.version} 보기</button> : null}
    {url ? <a className="button quiet" href={url} target="_blank" rel="noreferrer">링크 열기 ↗</a> : null}
    {!submission && !brief ? <button type="button" className="button quiet" onClick={() => onOpen("overview")}>진행 기록 보기</button> : null}
  </div>;
}

function RoomState({ room, side, busy, onAct, expanded = false }: { room: Room; side: "business" | "creator"; busy: boolean; onAct: (action: string, data?: Record<string, unknown>) => void; expanded?: boolean }) {
  const { brief, submissions, publication, settlement } = room;
  if (!brief && !submissions.length && !publication && !settlement) return null;
  const canResolve = side === "creator" && room.actions.includes("resolve_comment");
  const canReview = side === "business" && room.actions.includes("review");
  return <details className="room-state" open={expanded || undefined}>
    <summary>진행 현황 · {room.progress_label}</summary>
    {brief ? <section className="state-block">
      <h4>제작 가이드 v{brief.version} {brief.acknowledged_at ? <Badge tone="success">확인됨</Badge> : <Badge tone="warn">확인 대기</Badge>}</h4>
      <dl className="state-fields">
        <div><dt>소구 포인트</dt><dd>{brief.key_points}</dd></div>
        {brief.required ? <div><dt>필수 포함</dt><dd>{brief.required}</dd></div> : null}
        {brief.forbidden ? <div><dt>금지 표현</dt><dd>{brief.forbidden}</dd></div> : null}
        {brief.notes ? <div><dt>일정·기타</dt><dd>{brief.notes}</dd></div> : null}
      </dl>
    </section> : null}
    {submissions.length ? <section className="state-block"><h4>제출물</h4>
      {submissions.map(submission => <SubmissionRow key={submission.id} submission={submission} canResolve={canResolve} canReview={canReview} busy={busy} onAct={onAct} />)}
    </section> : null}
    {publication ? <section className="state-block">
      <h4>공개 상태 {publication.confirmed_at ? <Badge tone="success">확인됨</Badge> : <Badge tone="info">확인 대기</Badge>}</h4>
      <p><a href={publication.url} target="_blank" rel="noreferrer">{publication.url}</a>{publication.published_at ? ` · 게시 ${timestamp(publication.published_at)}` : ""}</p>
      {Object.keys(publication.checks).length ? <div className="check-list">{LIVE_CHECKS.map(check => <span key={check.key} className={publication.checks[check.key] ? "check-item on" : "check-item"}>{check.label}</span>)}</div> : null}
      {Object.keys(publication.metrics).length ? <p className="room-metrics">조회수 <strong>{(publication.metrics.views ?? 0).toLocaleString()}</strong>회 · 좋아요 <strong>{(publication.metrics.likes ?? 0).toLocaleString()}</strong> · 댓글 <strong>{(publication.metrics.comments ?? 0).toLocaleString()}</strong>{publication.metrics_at ? <small> · {timestamp(publication.metrics_at)} 집계</small> : null}</p> : publication.video_id ? <p className="small-muted">성과 집계를 준비하고 있습니다.</p> : null}
    </section> : null}
    {settlement ? <section className="state-block">
      <h4>정산 <Badge tone={settlement.status === "CONFIRMED" ? "success" : "info"}>{settlement.status_label}</Badge></h4>
      {settlement.amount ? <p>지급액 {settlement.amount.toLocaleString()}원</p> : null}
      {settlement.note ? <p>{settlement.note}</p> : null}
      {settlement.reported_at ? <p className="small-muted">지급 보고 {timestamp(settlement.reported_at)}{settlement.confirmed_at ? ` · 수령 확인 ${timestamp(settlement.confirmed_at)}` : ""}</p> : null}
    </section> : null}
  </details>;
}

function SubmissionRow({ submission, canResolve, canReview, busy, onAct }: { submission: Submission; canResolve: boolean; canReview: boolean; busy: boolean; onAct: (action: string, data?: Record<string, unknown>) => void }) {
  const [note, setNote] = useState("");
  const [rows, setRows] = useState<{ seconds: string; kind: string; text: string }[]>([]);
  const [reviewing, setReviewing] = useState(canReview && submission.status === "SUBMITTED");
  const pending = submission.status === "SUBMITTED";

  function review(decision: "approve" | "changes") {
    const comments = rows
      .map(row => ({ seconds: parseTimecode(row.seconds), kind: row.kind, text: row.text.trim() }))
      .filter(row => row.text);
    if (decision === "changes" && !note.trim() && !comments.length) return;
    if (rows.some(row => row.seconds.trim() && parseTimecode(row.seconds) == null)) return;
    onAct("review", { submission_id: submission.id, decision, note: note.trim(), comments });
  }

  return <div className="submission">
    <div className="submission-head">
      <strong>{SUBMISSION_LABELS[submission.kind] || submission.kind} v{submission.version}</strong>
      <Badge tone={submission.status === "APPROVED" ? "success" : submission.status === "CHANGES_REQUESTED" ? "warn" : "info"}>{submission.status_label}</Badge>
    </div>
    <p><a href={submission.url} target="_blank" rel="noreferrer">{submission.url}</a></p>
    {submission.note ? <p className="preserve-text">{submission.note}</p> : null}
    {submission.review_note ? <p className="preserve-text review-note">검수 의견: {submission.review_note}</p> : null}
    {submission.comments.length ? <p className="small-muted">반영 표시는 작업 기록이며, 광고주의 검수 승인과 별개입니다.</p> : null}
    {submission.comments.length ? <ul className="comment-list">
      {submission.comments.map(comment => <CommentRow key={comment.id} comment={comment} canResolve={canResolve} busy={busy} onAct={onAct} />)}
    </ul> : null}
    {pending && canReview ? <div className="submission-review">
      {reviewing ? <>
        <label className="full-width">검수 의견 (선택)<textarea maxLength={3000} rows={2} value={note} onChange={e => setNote(e.target.value)} placeholder="전체적인 의견을 남겨 주세요" /></label>
        {rows.map((row, index) => <div className="comment-row" key={index}>
          {row.seconds.trim() && parseTimecode(row.seconds) == null ? <p className="small-muted" role="alert">타임코드 형식을 확인해 주세요. 예: 1:23 또는 83</p> : null}
          <input aria-label="타임코드" placeholder="1:23" value={row.seconds} onChange={e => setRows(prev => prev.map((item, i) => i === index ? { ...item, seconds: e.target.value } : item))} />
          <select aria-label="유형" value={row.kind} onChange={e => setRows(prev => prev.map((item, i) => i === index ? { ...item, kind: e.target.value } : item))}>
            {COMMENT_KINDS.map(kind => <option key={kind.value} value={kind.value}>{kind.label}</option>)}
          </select>
          <input aria-label="코멘트" placeholder="코멘트 내용" value={row.text} onChange={e => setRows(prev => prev.map((item, i) => i === index ? { ...item, text: e.target.value } : item))} />
          <button type="button" className="button quiet" aria-label="코멘트 삭제" onClick={() => setRows(prev => prev.filter((_, i) => i !== index))}>삭제</button>
        </div>)}
        <button type="button" className="button quiet" onClick={() => setRows(prev => [...prev, { seconds: "", kind: "REQUIRED", text: "" }])}>+ 타임코드 코멘트</button>
        <div className="form-actions">
          <button type="button" className="button primary" disabled={busy} onClick={() => review("approve")}>승인</button>
          <button type="button" className="button danger" disabled={busy || (!note.trim() && !rows.some(row => row.text.trim()))} onClick={() => review("changes")}>수정 요청</button>
          <button type="button" className="button quiet" onClick={() => setReviewing(false)}>취소</button>
        </div>
      </> : <button type="button" className="button quiet" onClick={() => setReviewing(true)}>검수하기</button>}
    </div> : null}
  </div>;
}

function CommentRow({ comment, canResolve, busy, onAct }: { comment: ReviewComment; canResolve: boolean; busy: boolean; onAct: (action: string, data?: Record<string, unknown>) => void }) {
  return <li className={comment.resolved ? "comment resolved" : "comment"}>
    <span className="comment-meta">
      {comment.seconds != null ? <strong className="timecode">{secondsLabel(comment.seconds)}</strong> : null}
      <em>{COMMENT_KIND_LABELS[comment.kind] || comment.kind}</em>
    </span>
    <span className="comment-text">{comment.text}</span>
    {canResolve ? <label className="comment-resolve"><input type="checkbox" checked={comment.resolved} disabled={busy} onChange={e => onAct("resolve_comment", { comment_id: comment.id, resolved: e.target.checked })} /> 반영했어요</label> : comment.resolved ? <span className="comment-done">반영 표시됨</span> : null}
  </li>;
}

function BriefForm({ busy, onSubmit }: { busy: boolean; onSubmit: (data: Record<string, unknown>) => void }) {
  const [keyPoints, setKeyPoints] = useState("");
  const [required, setRequired] = useState("");
  const [forbidden, setForbidden] = useState("");
  const [notes, setNotes] = useState("");
  return <form className="room-form" onSubmit={e => { e.preventDefault(); onSubmit({ key_points: keyPoints, required, forbidden, notes }); }}>
    <h4>제작 가이드 전달</h4>
    <label className="full-width">소구 포인트·필수 메시지 (필수)<textarea required maxLength={4000} rows={3} value={keyPoints} onChange={e => setKeyPoints(e.target.value)} placeholder="영상에서 꼭 전달할 메시지와 강조할 포인트" /></label>
    <label className="full-width">필수 포함 요소 (선택)<textarea maxLength={2000} rows={2} value={required} onChange={e => setRequired(e.target.value)} placeholder="자막 표기, 제품 노출 방식, 링크·고정댓글 등" /></label>
    <label className="full-width">금지 표현 (선택)<textarea maxLength={2000} rows={2} value={forbidden} onChange={e => setForbidden(e.target.value)} placeholder="사용하면 안 되는 표현이나 비교 대상" /></label>
    <label className="full-width">일정·기타 안내 (선택)<textarea maxLength={2000} rows={2} value={notes} onChange={e => setNotes(e.target.value)} placeholder="희망 게시일, 검수 일정 등" /></label>
    <div className="form-actions"><button className="button primary" type="submit" disabled={busy || !keyPoints.trim()}>가이드 전달</button></div>
  </form>;
}

function SubmitForm({ kind, busy, onSubmit }: { kind: "PLAN" | "DRAFT"; busy: boolean; onSubmit: (data: Record<string, unknown>) => void }) {
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const plan = kind === "PLAN";
  return <form className="room-form" onSubmit={e => { e.preventDefault(); onSubmit({ url, note }); }}>
    <h4>{plan ? "기획안(콘티) 제출" : "초안 제출"}</h4>
    <label className="full-width">{plan ? "기획안 링크 (필수)" : "일부공개 영상 링크 (필수)"}<input type="url" required maxLength={500} value={url} onChange={e => setUrl(e.target.value)} placeholder={plan ? "문서·슬라이드 링크" : "https://youtu.be/…"} /></label>
    <label className="full-width">설명 (선택)<textarea maxLength={2000} rows={2} value={note} onChange={e => setNote(e.target.value)} placeholder={plan ? "콘셉트·소구 포인트·구성 요약" : "영상 구성이나 확인 포인트"} /></label>
    {plan ? null : <p className="small-muted">일부공개(unlisted) 링크로 제출해 주세요. 공개 전 수정할 수 있는 마지막 단계입니다.</p>}
    <div className="form-actions"><button className="button primary" type="submit" disabled={busy || !url.trim()}>{plan ? "기획안 제출" : "초안 제출"}</button></div>
  </form>;
}

function LiveForm({ busy, onSubmit }: { busy: boolean; onSubmit: (data: Record<string, unknown>) => void }) {
  const [url, setUrl] = useState("");
  const [publishedAt, setPublishedAt] = useState("");
  return <form className="room-form" onSubmit={e => { e.preventDefault(); onSubmit({ url, published_at: publishedAt }); }}>
    <h4>공개 링크 등록</h4>
    <label className="full-width">공개된 영상 URL (필수)<input type="url" required maxLength={500} value={url} onChange={e => setUrl(e.target.value)} placeholder="https://youtu.be/…" /></label>
    <label>게시 시각 (선택)<input type="datetime-local" value={publishedAt} onChange={e => setPublishedAt(e.target.value)} /></label>
    <div className="form-actions"><button className="button primary" type="submit" disabled={busy || !url.trim()}>등록</button></div>
  </form>;
}

function VerifyForm({ busy, onSubmit }: { busy: boolean; onSubmit: (data: Record<string, unknown>) => void }) {
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  return <form className="room-form" onSubmit={e => { e.preventDefault(); onSubmit({ checks }); }}>
    <h4>공개 상태 확인</h4>
    <p className="small-muted">영상을 열어 아래 항목을 확인해 주세요. 확인하면 협업이 공개 단계로 기록됩니다.</p>
    {LIVE_CHECKS.map(check => <label className="check-field" key={check.key}><input type="checkbox" checked={!!checks[check.key]} onChange={e => setChecks(prev => ({ ...prev, [check.key]: e.target.checked }))} /> {check.label}</label>)}
    <div className="form-actions"><button className="button primary" type="submit" disabled={busy || !Object.values(checks).some(Boolean)}>확인 완료</button></div>
  </form>;
}

function SettleForm({ busy, onSubmit }: { busy: boolean; onSubmit: (data: Record<string, unknown>) => void }) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const value = amount.trim() ? Number(amount.replace(/,/g, "")) : undefined;
  return <form className="room-form" onSubmit={e => { e.preventDefault(); if (value !== undefined && (!Number.isInteger(value) || value <= 0)) return; onSubmit({ amount: value, note }); }}>
    <h4>지급 완료 보고</h4>
    <label>지급액 (원, 선택)<input inputMode="numeric" maxLength={14} value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d]/g, ""))} placeholder="1500000" /></label>
    <label className="full-width">메모 (선택)<textarea maxLength={1000} rows={2} value={note} onChange={e => setNote(e.target.value)} placeholder="지급 방법·일자 등 확인에 필요한 메모" /></label>
    <p className="small-muted">실제 지급은 외부에서 진행되며, 여기서는 완료 사실만 기록합니다.</p>
    <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>지급 완료 보고</button></div>
  </form>;
}
