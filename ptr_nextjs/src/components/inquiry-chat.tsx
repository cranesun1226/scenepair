"use client";

import { createResizeObserver } from "./resize-observer";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, channelTitle, type Channel } from "@/lib/creator-api";
import { matchingApi, type Campaign, type ContactThread, type DiscoveryTarget, type Inquiry, type InquiryContext, type InquiryRoom, type RoomFile, type RoomMessage } from "@/lib/matching-api";
import { feeWonLabel, PPL_TYPES } from "@/lib/matching-options";
import { isNearBottom, prepareMessage, type PendingMessage } from "@/lib/room-workflow";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import { validateApplicationInput, validateProposalInput } from "@/lib/safety";
import { ChatComposer } from "./chat-composer";
import { ChatBubble, messageDate, UnreadDivider } from "./chat-message";
import { afterFormSaved, guardNavigation, useUnsavedChanges } from "./use-unsaved-changes";
import { CampaignPicker, type CampaignOption } from "./campaign-picker";
import { ChatDetailPanel } from "./chat-detail-panel";
import { ChatIcon } from "./chat-icon";
import { DiscoveryAvatar } from "./discovery-shared";
import { ReportButton } from "./safety-report";
import { ExactFeeInput } from "./fee-exact";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { CampaignComposerModal, type CampaignDraftPayload } from "./campaign-composer";
import { LoadingBlock, Select } from "./ui";
import type { RoomDraft } from "./collab-room";

type Props = { side: "business" | "creator"; csrf: string; inquiryId?: string; target?: DiscoveryTarget; campaigns?: Campaign[]; channels?: Channel[]; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onBack: () => void; draft?: RoomDraft; onDraft: (draft: RoomDraft) => void };

export function InquiryChat({ side, csrf, inquiryId, target, campaigns = [], channels = [], onChanged, onOpenThread, onBack, draft, onDraft }: Props) {
  const [context, setContext] = useState<InquiryContext | null>(null);
  const [inquiry, setInquiry] = useState<Inquiry | null>(null);
  const [selectedTarget, setSelectedTarget] = useState(target);
  const [room, setRoom] = useState<InquiryRoom | null>(null);
  const [text, setText] = useState(draft?.text || "");
  const [files, setFiles] = useState<RoomFile[]>(draft?.files || []);
  const [pending, setPending] = useState<PendingMessage | null>(draft?.pending || null);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [sendError, setSendError] = useState(draft?.pending ? "전송 결과를 확인하지 못했습니다. 같은 메시지로 다시 확인해 주세요." : "");
  const [retry, setRetry] = useState(0);
  const [panel, setPanel] = useState(false);
  const [termsOpen, setTermsOpen] = useState(false);
  const [hasNew, setHasNew] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const roomRef = useRef<InquiryRoom | null>(null);
  const active = useRef(true);
  const loading = useRef(false);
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
  useEffect(() => { callbacks.current = { onChanged, onOpenThread, onDraft }; pendingRef.current = pending; });
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  useEffect(() => { callbacks.current.onDraft({ text, files, pending }); }, [text, files, pending]);

  useEffect(() => {
    if (inquiryId || !selectedTarget) return;
    const controller = new AbortController();
    setContext(null); setError("");
    const params = new URLSearchParams();
    Object.entries(selectedTarget).forEach(([key, value]) => { if (value != null && value !== "") params.set(key, String(value)); });
    void matchingApi<{ context: InquiryContext; thread: ContactThread | null }>(`${prefix}/inquiries/resolve/?${params}`, undefined, undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      if (result.thread && !pendingRef.current) { const thread = result.thread; afterFormSaved(() => callbacks.current.onOpenThread(`${thread.kind}:${thread.id}`)); return; }
      setContext(result.context);
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [inquiryId, targetKey, prefix, retry]);

  const load = useCallback(async (before = 0) => {
    if (!inquiryId || !active.current || loading.current || sendingRef.current) return;
    loading.current = true;
    try {
      let cursor = before ? 0 : roomRef.current?.messages.at(-1)?.id || 0;
      for (;;) {
        const result = await matchingApi<{ inquiry: Inquiry; room: InquiryRoom | null; thread: ContactThread }>(endpoint + (before ? `?before=${before}` : cursor ? `?after=${cursor}` : ""));
        if (!active.current) return;
        if (result.thread.kind === "offer") { await callbacks.current.onChanged(); callbacks.current.onOpenThread(`offer:${result.thread.id}`); return; }
        const nextRoom = result.room!;
        const previous = roomRef.current;
        if (!previous) { initialRead.current = nextRoom.last_read; marked.current = nextRoom.last_read; }
        if (before && scroll.current) olderAnchor.current = { height: scroll.current.scrollHeight, top: scroll.current.scrollTop };
        const messages = previous ? Array.from(new Map([...previous.messages, ...nextRoom.messages].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id) : nextRoom.messages;
        const next = { ...nextRoom, messages, has_more: before ? nextRoom.has_more : previous?.has_more ?? nextRoom.has_more };
        roomRef.current = next; setRoom(next); setContext(result.inquiry); setInquiry(result.inquiry); setError("");
        if (previous?.last_id !== next.last_id) void callbacks.current.onChanged().catch(() => {});
        const fetched = nextRoom.messages.at(-1)?.id || 0;
        if (before || !cursor || !fetched || fetched >= nextRoom.last_id) return;
        cursor = fetched;
      }
    } finally { loading.current = false; }
  }, [inquiryId, endpoint]);
  useEffect(() => {
    if (!inquiryId) return;
    const refresh = () => { if (document.visibilityState === "visible") void load().catch(e => { if (active.current) setError(e.message); }); };
    refresh();
    const timer = setInterval(refresh, 5000);
    document.addEventListener("visibilitychange", refresh);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [inquiryId, load, retry]);

  const markRead = useCallback(() => {
    const host = scroll.current;
    if (!inquiryId || !host || marking.current || document.visibilityState !== "visible" || host.closest("[inert]") || document.querySelector('dialog[open][aria-modal="true"]')) return;
    const bounds = host.getBoundingClientRect();
    if (!bounds.height) return;
    let last = marked.current;
    host.querySelectorAll<HTMLElement>("[data-message-id]").forEach(node => { const rect = node.getBoundingClientRect(); if (rect.bottom > bounds.top && rect.bottom <= bounds.bottom + 1) last = Math.max(last, Number(node.dataset.messageId)); });
    if (last <= marked.current) return;
    marking.current = true;
    void matchingApi(endpoint + "read/", csrf, { last_read_id: last }).then(() => { marked.current = Math.max(marked.current, last); void callbacks.current.onChanged().catch(() => {}); }).catch(() => {}).finally(() => { marking.current = false; });
  }, [inquiryId, endpoint, csrf]);
  useLayoutEffect(() => {
    const node = scroll.current;
    if (!node) return;
    if (olderAnchor.current) { node.scrollTop = olderAnchor.current.top + node.scrollHeight - olderAnchor.current.height; olderAnchor.current = null; }
    else if (nearBottom.current) { node.scrollTop = node.scrollHeight; setHasNew(false); }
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
  }, [!!context, markRead]);

  async function send() {
    if (sendingRef.current || uploading || (!pending && (!text.trim() && !files.length))) return;
    const message = prepareMessage(pending, text, files.map(item => item.id), () => crypto.randomUUID());
    sendingRef.current = true; setSending(true); setPending(message); setSendError("");
    callbacks.current.onDraft({ text, files, pending: message });
    try {
      const result = await matchingApi<{ thread: ContactThread; message: RoomMessage }>(inquiryId ? endpoint + "messages/" : `${prefix}/inquiries/start/`, csrf, inquiryId ? message : { ...selectedTarget, ...message });
      callbacks.current.onDraft({ text: "", files: [], pending: null });
      if (!active.current) return;
      setText(""); setFiles([]); setPending(null); nearBottom.current = true;
      if (roomRef.current) {
        const previous = roomRef.current;
        const next = { ...previous, messages: Array.from(new Map([...previous.messages, result.message].map(item => [item.id, item])).values()).sort((a, b) => a.id - b.id), last_id: Math.max(previous.last_id, result.message.id) };
        roomRef.current = next; setRoom(next);
      }
      await callbacks.current.onChanged().catch(() => {});
      if (!inquiryId || result.thread.kind === "offer") afterFormSaved(() => callbacks.current.onOpenThread(`${result.thread.kind}:${result.thread.id}`));
    } catch (e) {
      if (!active.current) return;
      if (e instanceof ApiError && ["VALIDATION_ERROR", "INVALID_REQUEST", "CSRF_EXPIRED"].includes(e.code)) setPending(null);
      setSendError((e as Error).message);
    } finally { sendingRef.current = false; if (active.current) { setSending(false); void load().catch(() => {}); } }
  }
  async function upload(file: File) {
    if (uploading || pending || files.length >= 5) return;
    if (file.size > 10 * 1024 * 1024) { setError("10MB 이하의 파일을 첨부해 주세요."); return; }
    setUploading(true); setError("");
    try { const data = new FormData(); data.append("file", file); const result = await matchingApi<{ file: RoomFile }>(endpoint + "files/", csrf, data); if (active.current) setFiles(previous => [...previous, result.file]); }
    catch (e) { if (active.current) setError((e as Error).message); }
    finally { if (active.current) setUploading(false); }
  }
  async function closeInquiry() {
    if (sending) return;
    setSending(true);
    try { await matchingApi(endpoint + "close/", csrf, {}); await onChanged(); setPanel(false); await load(); }
    catch (e) { setError((e as Error).message); }
    finally { setSending(false); }
  }
  if (!context) return <div className="chat-room-loading">{error ? <div role="alert" className="notice">{error}<button className="button quiet" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button><button className="button quiet" onClick={onBack}>돌아가기</button></div> : <LoadingBlock label="대화를 준비하고 있습니다…" />}</div>;
  const name = side === "business" ? context.channel_title : context.company_name;
  const external = side === "business" ? youtubeChannelUrl(context.channel_youtube_id) : safeExternalUrl(context.company_website);
  const firstUnread = room?.messages.find(item => !item.mine && item.id > initialRead.current)?.id;
  return <>
    <div className="chat-main-header inquiry-header"><button className="button quiet chat-overview-return" onClick={onBack} aria-label="이전 화면으로"><ChatIcon name="back" /></button><a className="workspace-room-header" href={external || undefined} target="_blank" rel="noopener noreferrer"><DiscoveryAvatar src={side === "business" ? context.channel_thumbnail : context.company_logo_url} name={name} company={side === "creator"} /><span className="workspace-room-identity"><strong>{name} {external ? "↗" : ""}</strong><small>{context.campaign_title || "새로운 협업 문의"}</small></span></a>{inquiryId ? <button className="button quiet chat-info-button" aria-label="협업 관리" aria-expanded={panel} onClick={() => guardNavigation(() => setPanel(previous => !previous))}><ChatIcon name="info" /><span>협업 관리</span></button> : null}</div>
    <section className="collab-room chat-room inquiry-room" aria-label="채팅방"><div className="chat-conversation">
      {error ? <p className="notice chat-error" role="alert">{error}<button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p> : null}
      <div className="room-messages ph-no-capture" ref={scroll} aria-label="대화 내역" onScroll={() => { if (scroll.current) nearBottom.current = isNearBottom(scroll.current); if (nearBottom.current) setHasNew(false); markRead(); }}>
        {room?.has_more ? <button className="room-older" type="button" onClick={() => void load(room.messages[0].id).catch(e => setError(e.message))}>이전 메시지 더 보기</button> : <section className="inquiry-context"><span className="discovery-type">{context.ppl_type_label || "협업 문의"}</span><h3>{context.campaign_title || "가볍게 대화를 시작하세요"}</h3>{context.reference_price != null ? <p>공개 확정가 {feeWonLabel(context.reference_price)} · 협의 참고용</p> : null}<p>궁금한 점과 원하는 협업을 이야기해 보세요. 조건은 대화하며 정리할 수 있어요.</p>{!inquiryId && side === "creator" && channels.filter(item => item.status === "CONNECTED").length > 1 ? <Select id="inquiry-channel" label="문의 채널" value={selectedTarget?.channel_id || ""} disabled={sending || !!pending} onChange={channel_id => setSelectedTarget(previous => previous && { ...previous, channel_id })} options={channels.filter(item => item.status === "CONNECTED").map(item => ({ value: item.id, label: channelTitle(item) }))} /> : null}</section>}
        {room?.messages.map((message, index) => <div className="chat-entry" key={message.id} data-message-id={message.id}>{!index || messageDate(message.created_at) !== messageDate(room.messages[index - 1].created_at) ? <p className="chat-date">{messageDate(message.created_at)}</p> : null}{firstUnread === message.id ? <UnreadDivider /> : null}<ChatBubble message={message} unread={message.mine && message.id > room.peer_last_read} files={Array.isArray(message.payload.files) ? message.payload.files as RoomFile[] : []} fileHref={id => `/api/${endpoint}files/${id}/`} /></div>)}
      </div>
      {hasNew ? <button className="chat-new-message" onClick={() => { nearBottom.current = true; scroll.current?.scrollTo({ top: scroll.current.scrollHeight }); setHasNew(false); }}><ChatIcon name="down" />새 메시지</button> : null}
      {inquiry?.open ? <div className="inquiry-terms-action"><button className="inline-action" onClick={() => guardNavigation(() => { setPanel(true); setTermsOpen(true); })}>협업 조건 정리</button></div> : null}
      <ChatComposer text={text} onTextChange={setText} onSend={() => void send()} open={room?.open ?? true} blocked={room?.can_send === false} reason={room?.send_block_reason} sending={sending} pending={!!pending} uploading={uploading} error={sendError} onClearError={() => setSendError("")} files={files} onAttach={inquiryId ? file => void upload(file) : undefined} onRemove={id => setFiles(previous => previous.filter(file => file.id !== id))} placeholder={inquiryId ? "메시지를 입력하세요" : "궁금한 점이나 협업 이야기를 남겨보세요"} />
    </div>{panel ? <ChatDetailPanel title="협업 관리" onClose={() => setPanel(false)}>
      <section className="management-section"><h3>문의 요약</h3><dl className="detail-list"><div><dt>상대</dt><dd>{name}</dd></div><div><dt>캠페인</dt><dd>{context.campaign_title || "캠페인 없이 문의"}</dd></div><div><dt>진행 단계</dt><dd>{inquiry?.open ? "문의·조건 협의" : "종료"}</dd></div></dl></section>
      {inquiry?.open ? <details className="management-section" open={termsOpen} onToggle={event => setTermsOpen(event.currentTarget.open)}><summary>협업 조건 정리</summary><InquiryTerms inquiry={inquiry} side={side} csrf={csrf} campaigns={campaigns} onChanged={onChanged} onOpenThread={onOpenThread} /></details> : null}
      {inquiryId ? <section className="management-section"><h3>문의·신고</h3><ReportButton inquiryId={inquiryId} side={side} csrf={csrf} />{inquiry?.open ? <button className="button quiet" disabled={sending} onClick={() => void closeInquiry()}>문의 종료</button> : null}</section> : null}
    </ChatDetailPanel> : null}</section>
  </>;
}

function InquiryTerms({ inquiry, side, csrf, onChanged, onOpenThread }: { inquiry: Inquiry; side: "business" | "creator"; csrf: string; campaigns: Campaign[]; onChanged: () => Promise<void>; onOpenThread: (id: string) => void }) {
  const [campaignId, setCampaignId] = useState(inquiry.campaign_id || "");
  const [ppl, setPpl] = useState(inquiry.ppl_type || "");
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [fee, setFee] = useState("");
  const [note, setNote] = useState("");
  const [schedule, setSchedule] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [compose, setCompose] = useState(false);
  const [campaignRefreshKey, setCampaignRefreshKey] = useState(0);
  const [selectedCampaign, setSelectedCampaign] = useState<CampaignOption | null>(null);
  const [notice, setNotice] = useState("");
  const attempt = useRef(crypto.randomUUID());
  const dirty = campaignId !== (inquiry.campaign_id || "") || ppl !== (inquiry.ppl_type || "") || !!range.min || !!range.max || !!fee || !!note || !!schedule;
  const protection = useUnsavedChanges(dirty, busy);
  async function createCampaign(payload: CampaignDraftPayload, submit: boolean) {
    setBusy(true);
    try {
      const result = await matchingApi<{ campaign: Campaign }>("business/campaigns/save/", csrf, { ...payload, submit });
      if (submit) setCampaignId(result.campaign.id);
      setNotice(submit ? "캠페인을 공개했습니다. 제안 내용을 확인하고 보내세요." : "초안을 저장했습니다. 내 의뢰에서 공개 후 제안할 수 있습니다.");
      setCompose(false);
      void onChanged().catch(() => setError("의뢰는 저장했습니다. 목록을 새로고침해 주세요."));
      return "";
    }
    finally { setBusy(false); }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const invalid = side === "business" ? validateProposalInput({ feeMin: range.min === "" ? NaN : Number(range.min), feeMax: range.max === "" ? null : Number(range.max), note }) : validateApplicationInput({ fee: fee === "" ? NaN : Number(fee), pplType: ppl, idea: note, schedule, sharedFields: [] });
    if (invalid || !ppl || (side === "business" && (!campaignId || selectedCampaign?.id !== campaignId))) { setError(invalid || "캠페인과 PPL 유형을 선택해 주세요."); return; }
    setBusy(true); setError("");
    try {
      const payload = side === "business" ? { campaign_id: campaignId, ppl_type: ppl, proposed_fee_min: Number(range.min), proposed_fee_max: range.max === "" ? null : Number(range.max), business_note: note.trim() } : { ppl_type: ppl, creator_fee: Number(fee), idea: note.trim(), available_schedule: schedule.trim(), shared_fields: [], client_key: attempt.current };
      const result = await matchingApi<{ thread: ContactThread }>(`${side === "business" ? "business" : "matching"}/inquiries/${inquiry.id}/convert/`, csrf, payload);
      await onChanged().catch(() => {}); afterFormSaved(() => onOpenThread(`${result.thread.kind}:${result.thread.id}`));
    } catch (e) {
      setError((e as Error).message);
      if (side === "business" && e instanceof ApiError && ["VALIDATION_ERROR", "NOT_FOUND"].includes(e.code)) setCampaignRefreshKey(previous => previous + 1);
    }
    finally { setBusy(false); }
  }
  return <>
    {protection.dialog}
    <form className="matching-form" onSubmit={submit}>
      {notice ? <p className="small-muted" role="status">{notice}</p> : null}
      {error ? <p className="notice" role="alert">{error}</p> : null}
      {side === "business" ? <>
        <CampaignPicker refreshKey={campaignRefreshKey} value={campaignId} disabled={busy || !!inquiry.campaign_id} onChange={setCampaignId} onSelected={setSelectedCampaign} />
        {!inquiry.campaign_id ? <button type="button" className="inline-action" disabled={busy} onClick={() => setCompose(true)}>새 캠페인 작성</button> : null}
      </> : null}
      <Select id="inquiry-terms-ppl" label="PPL 유형" value={ppl} disabled={busy} onChange={setPpl} options={PPL_TYPES} />
      {side === "business" ? <FeeRangePicker label="제안 보수 범위" value={range} onChange={setRange} disabled={busy} /> : <ExactFeeInput label="희망 보수 확정가" value={fee} onChange={setFee} disabled={busy} />}
      <label>{side === "business" ? "제안 내용" : "콘텐츠 아이디어·조건"}<textarea required maxLength={5000} value={note} onChange={event => setNote(event.target.value)} disabled={busy} /></label>
      {side === "creator" ? <label>가능 일정<input required maxLength={300} value={schedule} onChange={event => setSchedule(event.target.value)} disabled={busy} /></label> : null}
      <p className="small-muted">{side === "business" ? "제안 후 조건을 협의하며, 최종 조건은 양쪽 확인 후 확정됩니다." : "조건을 전달하면 이 대화에서 협업을 이어갑니다. 최종 조건은 양쪽의 확인 후 확정됩니다."}</p>
      <button className="button primary" disabled={busy || (side === "business" && selectedCampaign?.id !== campaignId)} type="submit">{busy ? "연결 중…" : side === "business" ? "제안 보내기" : "조건 전달하고 협업 시작"}</button>
    </form>
    {compose ? <CampaignComposerModal busy={busy} onSubmit={createCampaign} onClose={() => { if (!busy) setCompose(false); }} /> : null}
  </>;
}
