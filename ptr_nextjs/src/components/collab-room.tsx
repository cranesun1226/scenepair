"use client";

import { useCallback, useEffect, useImperativeHandle, useRef, useState, type FormEvent, type Ref } from "react";
import { timestamp } from "@/lib/creator-api";
import { matchingApi, type Offer, type QuickPhrase, type ReviewComment, type Room, type RoomFile, type RoomMessage, type Submission } from "@/lib/matching-api";
import { BlockButton, ReportButton } from "./safety-report";
import { Badge, EmptyState, LoadingBlock, Modal } from "./ui";

const STEPS: { key: string; label: string }[] = [
  { key: "NONE", label: "조건 협의" },
  { key: "BRIEF", label: "가이드" },
  { key: "PRODUCTION", label: "제작" },
  { key: "REVIEW", label: "검수" },
  { key: "SCHEDULED", label: "공개 예정" },
  { key: "LIVE", label: "공개" },
  { key: "SETTLED", label: "완료" },
];

const ACTION_LABELS: Record<string, string> = {
  share_brief: "제작 가이드 전달",
  acknowledge_brief: "가이드 확인",
  submit_plan: "기획안 제출",
  submit_draft: "초안 제출",
  report_live: "공개 링크 등록",
  verify_live: "공개 확인",
  report_settlement: "지급 완료 보고",
  confirm_settlement: "수령 확인",
};

const SIDE_LABELS: Record<string, string> = { operator: "포투런", business: "광고주", creator: "인플루언서" };
const SUBMISSION_LABELS: Record<string, string> = { PLAN: "기획안", DRAFT: "초안" };
const COMMENT_KINDS = [
  { value: "REQUIRED", label: "필수 수정" },
  { value: "SUGGESTION", label: "권고" },
  { value: "QUESTION", label: "질문" },
];
const COMMENT_KIND_LABELS: Record<string, string> = { REQUIRED: "필수 수정", SUGGESTION: "권고", QUESTION: "질문" };
const LIVE_CHECKS: { key: string; label: string }[] = [
  { key: "paid_promotion", label: "유료 프로모션 표시" },
  { key: "description_tag", label: "더보기란 광고 표기" },
  { key: "pinned_comment", label: "고정댓글·링크" },
  { key: "link_works", label: "링크 정상 동작" },
];

function secondsLabel(seconds: number | null) {
  if (seconds == null) return "";
  const minutes = Math.floor(seconds / 60);
  const rest = Math.floor(seconds % 60);
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function parseTimecode(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  if (/^\d+(\.\d+)?$/.test(trimmed)) return Math.round(Number(trimmed));
  const parts = trimmed.split(":");
  if (parts.length < 2 || parts.length > 3 || parts.some(part => !/^\d+(\.\d+)?$/.test(part))) return null;
  const numbers = parts.map(Number);
  const seconds = numbers.length === 3 ? numbers[0] * 3600 + numbers[1] * 60 + numbers[2] : numbers[0] * 60 + numbers[1];
  return Math.round(seconds);
}

function fileSize(size: number) {
  return size >= 1048576 ? `${(size / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.ceil(size / 1024))}KB`;
}

function messageFiles(message: RoomMessage): RoomFile[] {
  const files = message.payload.files;
  return Array.isArray(files) ? (files as RoomFile[]) : [];
}

export type CollabRoomActions = { openAction: (key: string) => boolean };

export function CollabRoom({ offer, side, csrf, onChanged, actionRef }: { offer: Offer; side: "business" | "creator"; csrf: string; onChanged?: () => Promise<void>; actionRef?: Ref<CollabRoomActions> }) {
  const [room, setRoom] = useState<Room>();
  const [text, setText] = useState("");
  const [files, setFiles] = useState<RoomFile[]>([]);
  const [phrases, setPhrases] = useState<QuickPhrase[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState("");
  const [live, setLive] = useState(true);
  const scrollRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sendingRef = useRef(false);
  const lastReadRef = useRef(0);
  const markedRef = useRef(0);
  const roomRef = useRef<Room | undefined>(undefined);
  useEffect(() => { roomRef.current = room; }, [room]);

  const prefix = side === "business" ? "business" : "matching";
  const fileHref = (id: string) => `/api/${prefix}/offers/${offer.id}/room/files/${id}/`;

  const mergeMessage = useCallback((message: RoomMessage) => {
    setRoom(previous => {
      if (!previous || previous.messages.some(item => item.id === message.id)) return previous;
      return { ...previous, messages: [...previous.messages, message], last_id: Math.max(previous.last_id, message.id) };
    });
  }, []);

  const load = useCallback(async (after = 0) => {
    let cursor = after;
    for (;;) {
      const data = await matchingApi<{ room: Room }>(`${prefix}/offers/${offer.id}/room/${cursor ? `?after=${cursor}` : ""}`);
      setRoom(previous => {
        if (!cursor || !previous) return data.room;
        const known = new Set(previous.messages.map(item => item.id));
        // 증분 응답의 has_more는 항상 false라 기존 값을 유지한다.
        return { ...data.room, has_more: previous.has_more, messages: [...previous.messages, ...data.room.messages.filter(item => !known.has(item.id))] };
      });
      if (!after) lastReadRef.current = data.room.last_read;
      // 서버 증분 응답은 200개로 잘린다. last_id까지 못 받았으면 이어서 요청한다.
      const lastFetched = data.room.messages[data.room.messages.length - 1];
      if (!cursor || !lastFetched || lastFetched.id >= data.room.last_id) return;
      cursor = lastFetched.id;
    }
  }, [offer.id, prefix]);

  useEffect(() => {
    const controller = new AbortController();
    void load().catch(e => { if (!controller.signal.aborted) setError(e.message); });
    void matchingApi<{ phrases: QuickPhrase[] }>(`${prefix}/phrases/`)
      .then(result => setPhrases(result.phrases))
      .catch(() => {});
    return () => controller.abort();
  }, [load, prefix]);

  // 실시간 채널(SSE) + 끊김 시 폴링 대비책
  useEffect(() => {
    if (!room) return;
    const current = () => roomRef.current?.last_id || 0;
    const source = new EventSource(`/api/${prefix}/offers/${offer.id}/room/events/?after=${current()}`);
    let poller: ReturnType<typeof setInterval> | undefined;
    const startPolling = () => {
      setLive(false);
      poller ??= setInterval(() => void load(current()).catch(() => {}), 15_000);
    };
    const stopPolling = () => {
      setLive(true);
      if (poller) { clearInterval(poller); poller = undefined; }
    };
    source.onopen = stopPolling;
    source.onmessage = event => {
      stopPolling();
      const message: RoomMessage = JSON.parse(event.data);
      mergeMessage(message);
      void onChanged?.();
      if (message.kind !== "TEXT") void load(current()).catch(() => {});
    };
    source.onerror = startPolling;
    const onVisible = () => { if (document.visibilityState === "visible") void load(current()).catch(() => {}); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { source.close(); if (poller) clearInterval(poller); document.removeEventListener("visibilitychange", onVisible); };
  }, [room !== undefined, offer.id, prefix, load, mergeMessage]);

  // 읽음 커서 갱신
  useEffect(() => {
    if (!room || !room.last_id || room.last_id <= markedRef.current) return;
    markedRef.current = room.last_id;
    void matchingApi(`${prefix}/offers/${offer.id}/room/read/`, csrf, { last_read_id: room.last_id }).then(() => onChanged?.()).catch(() => {});
  }, [room?.last_id, offer.id, prefix, csrf]);

  // 새 메시지 도착 시 하단으로 스크롤
  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [room?.messages.length]);

  async function act(action: string, data: Record<string, unknown> = {}) {
    setBusy(true); setError("");
    try {
      const result = await matchingApi<{ room: Room }>(`${prefix}/offers/${offer.id}/room/progress/`, csrf, { action, ...data });
      // 응답은 최근 50개만 담으므로 불러온 과거 메시지는 앞에 이어 붙인다.
      setRoom(previous => {
        if (!previous) return result.room;
        const known = new Set(result.room.messages.map(item => item.id));
        const first = result.room.messages[0]?.id ?? Number.MAX_SAFE_INTEGER;
        const older = previous.messages.filter(item => !known.has(item.id) && item.id < first);
        return { ...result.room, has_more: older.length ? previous.has_more : result.room.has_more, messages: [...older, ...result.room.messages] };
      });
      setForm("");
      await onChanged?.();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = text.trim();
    if ((!body && !files.length) || busy || sendingRef.current) return;
    sendingRef.current = true;
    setBusy(true); setError("");
    try {
      const result = await matchingApi<{ message: RoomMessage }>(`${prefix}/offers/${offer.id}/room/messages/`, csrf, { client_key: crypto.randomUUID(), text: body, file_ids: files.map(item => item.id) });
      mergeMessage(result.message);
      setText("");
      setFiles([]);
      await onChanged?.();
    } catch (e) { setError((e as Error).message); }
    finally { sendingRef.current = false; setBusy(false); }
  }

  async function uploadFile(list: FileList | null) {
    const upload = list?.[0];
    if (!upload) return;
    if (fileInputRef.current) fileInputRef.current.value = "";
    setBusy(true); setError("");
    try {
      const data = new FormData();
      data.append("file", upload);
      const result = await matchingApi<{ file: RoomFile }>(`${prefix}/offers/${offer.id}/room/files/`, csrf, data);
      setFiles(previous => [...previous, result.file]);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function loadOlder() {
    const first = roomRef.current?.messages[0];
    if (!first || busy) return;
    const node = scrollRef.current;
    const height = node ? node.scrollHeight : 0;
    setBusy(true);
    try {
      const data = await matchingApi<{ room: Room }>(`${prefix}/offers/${offer.id}/room/?before=${first.id}`);
      setRoom(previous => previous ? { ...previous, messages: [...data.room.messages, ...previous.messages], has_more: data.room.has_more } : previous);
      // 위에 이어 붙였으므로 보던 위치를 유지한다.
      requestAnimationFrame(() => { if (node) node.scrollTop = node.scrollHeight - height; });
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function savePhrase() {
    const value = text.trim();
    if (!value || phrases.some(item => item.text === value)) return;
    try {
      const result = await matchingApi<{ phrase: QuickPhrase }>(`${prefix}/phrases/`, csrf, { text: value });
      setPhrases(previous => previous.some(item => item.id === result.phrase.id) ? previous : [...previous, result.phrase]);
    } catch (e) { setError((e as Error).message); }
  }

  async function dropPhrase(id: number) {
    try {
      await matchingApi(`${prefix}/phrases/${id}/delete/`, csrf, {});
      setPhrases(previous => previous.filter(item => item.id !== id));
    } catch (e) { setError((e as Error).message); }
  }

  useImperativeHandle(actionRef, () => ({
    openAction(key) {
      if (!room || busy) return false;
      const action = key === "submit_work" ? room.actions.find(item => ["submit_plan", "submit_draft"].includes(item)) : key;
      if (!action || !room.actions.includes(action)) return false;
      if (!["share_brief", "submit_plan", "submit_draft", "report_live", "verify_live", "report_settlement", "review", "acknowledge_brief", "confirm_settlement"].includes(action)) return false;
      setForm(action);
      return true;
    },
  }), [room, busy]);

  if (!room) return <LoadingBlock label="채팅방을 불러오고 있습니다…" />;

  const stepIndex = Math.max(0, STEPS.findIndex(step => step.key === room.progress));
  const dockActions = room.actions.filter(action => ACTION_LABELS[action] && !(actionRef && offer.next_action.actor === side && action === offer.next_action.key));
  const firstUnread = room.messages.find(item => !item.mine && item.id > lastReadRef.current)?.id;

  return <section className="collab-room" aria-label="채팅방">
    <details className="room-progress"><summary>진행 단계 · 대화 관리</summary>
      <ol className="stepper" aria-label="진행 단계">
        {STEPS.map((step, index) => <li key={step.key} className={index < stepIndex ? "done" : index === stepIndex ? "current" : ""}>{step.label}</li>)}
      </ol>
      {!live ? <span className="room-live-note" role="status">실시간 연결을 다시 시도하고 있습니다</span> : null}
      <ReportButton offerId={offer.id} side={side} csrf={csrf} />
      <BlockButton offerId={offer.id} side={side} csrf={csrf} />
    </details>
    {error ? <div role="alert" className="notice">{error}</div> : null}
    <div className="room-messages ph-no-capture" ref={scrollRef}>
      {room.has_more ? <button type="button" className="room-older" disabled={busy} onClick={() => void loadOlder()}>이전 메시지 더 보기</button> : null}
      {room.messages.map(message => <RoomEntry key={message.id} message={message} unreadMarker={firstUnread === message.id} peerUnread={message.mine && message.id > room.peer_last_read} fileHref={fileHref} />)}
      {!room.messages.length ? <EmptyState title="아직 대화가 없습니다" description="첫 메시지를 보내 보세요." /> : null}
    </div>
    <RoomState room={room} side={side} busy={busy} onAct={act} />
    {dockActions.length ? <div className="room-actions">
      {dockActions.map(action => ["acknowledge_brief", "confirm_settlement"].includes(action)
        ? <button key={action} className="button quiet" disabled={busy} onClick={() => void act(action)}>{ACTION_LABELS[action]}</button>
        : <button key={action} className={form === action ? "button primary" : "button quiet"} disabled={busy} onClick={() => setForm(form === action ? "" : action)}>{ACTION_LABELS[action]}</button>)}
    </div> : null}
    {form ? <Modal title={ACTION_LABELS[form] || "제작물 검수"} onClose={() => { if (!busy) setForm(""); }}>
      {error ? <div role="alert" className="notice">{error}</div> : null}
    {form === "share_brief" ? <BriefForm busy={busy} onSubmit={data => void act("share_brief", data)} /> : null}
    {form === "submit_plan" || form === "submit_draft" ? <SubmitForm kind={form === "submit_plan" ? "PLAN" : "DRAFT"} busy={busy} onSubmit={data => void act("submit_work", { kind: form === "submit_plan" ? "PLAN" : "DRAFT", ...data })} /> : null}
    {form === "report_live" ? <LiveForm busy={busy} onSubmit={data => void act("report_live", data)} /> : null}
    {form === "verify_live" ? <VerifyForm busy={busy} onSubmit={data => void act("verify_live", data)} /> : null}
    {form === "report_settlement" ? <SettleForm busy={busy} onSubmit={data => void act("report_settlement", data)} /> : null}
      {["review", "acknowledge_brief", "confirm_settlement"].includes(form) ? <>
        <RoomState room={room} side={side} busy={busy} onAct={act} expanded />
        {form !== "review" ? <button type="button" className="button primary" disabled={busy} onClick={() => void act(form)}>{ACTION_LABELS[form]}</button> : null}
      </> : null}
    </Modal> : null}
    {room.open ? <form className="room-composer" onSubmit={send}>
      <div className="composer-tools">
        <button type="button" className="button quiet" disabled={busy || files.length >= 5} onClick={() => fileInputRef.current?.click()}>파일 첨부</button>
        <input ref={fileInputRef} type="file" hidden accept=".pdf,.png,.jpg,.jpeg,.txt,.hwp,.docx,.pptx,.xlsx,.zip" onChange={event => void uploadFile(event.target.files)} />
        <details className="phrase-menu">
          <summary className="button quiet">자주 쓰는 문구</summary>
          <div className="phrase-list">
            {phrases.map(item => <div key={item.id} className="phrase-item">
              <button type="button" className="phrase-text" onClick={event => { setText(previous => previous ? previous + "\n" + item.text : item.text); event.currentTarget.closest("details")?.removeAttribute("open"); }}>{item.text}</button>
              <button type="button" className="phrase-delete" aria-label="문구 삭제" onClick={() => void dropPhrase(item.id)}>×</button>
            </div>)}
            {!phrases.length ? <p className="small-muted">저장한 문구가 없습니다.</p> : null}
            <button type="button" className="button quiet" disabled={!text.trim() || phrases.length >= 10 || phrases.some(item => item.text === text.trim())} onClick={() => void savePhrase()}>현재 입력을 문구로 저장</button>
          </div>
        </details>
      </div>
      <div className="composer-input">
        {files.length ? <ul className="composer-files">
          {files.map(item => <li key={item.id}>{item.filename} <small>({fileSize(item.size)})</small> <button type="button" aria-label="첨부 취소" onClick={() => setFiles(previous => previous.filter(file => file.id !== item.id))}>×</button></li>)}
        </ul> : null}
        <textarea aria-label="메시지 입력" maxLength={5000} rows={2} placeholder="메시지를 입력하세요" value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
      </div>
      <button className="button primary" type="submit" disabled={busy || (!text.trim() && !files.length)} aria-label="보내기"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5m-6 6 6-6 6 6" /></svg></button>
    </form> : <p className="small-muted">종료된 협업입니다. 대화 내용은 기록으로 보관됩니다.</p>}
  </section>;
}

function RoomEntry({ message, unreadMarker, peerUnread, fileHref }: { message: RoomMessage; unreadMarker: boolean; peerUnread: boolean; fileHref: (id: string) => string }) {
  const files = messageFiles(message);
  const content = <>{unreadMarker ? <div className="room-unread-divider" role="separator"><span>여기부터 새 메시지</span></div> : null}
    {message.kind === "SYSTEM" ? <p className="room-system">{message.text}<small>{timestamp(message.created_at)}</small></p>
    : message.kind === "CARD" ? <div className={`room-card-entry${message.mine ? " mine" : ""}`}><CardMessage message={message} /><small>{SIDE_LABELS[message.side]} · {timestamp(message.created_at)}{peerUnread ? <em className="room-peer-unread">읽음 전</em> : null}</small></div>
    : <div className={`room-bubble${message.mine ? " mine" : ""}`}>{!message.mine ? <small className="room-side">{SIDE_LABELS[message.side]}</small> : null}{message.text ? <p>{message.text}</p> : null}{files.length ? <div className="room-files">{files.map(item => <a key={item.id} className="room-file" href={fileHref(item.id)}>{item.filename} <small>({fileSize(item.size)})</small></a>)}</div> : null}<small className="room-time">{timestamp(message.created_at)}{peerUnread ? <em className="room-peer-unread">읽음 전</em> : null}</small></div>}
  </>;
  return content;
}

function CardMessage({ message }: { message: RoomMessage }) {
  const card = typeof message.payload.card === "string" ? message.payload.card : "";
  const url = typeof message.payload.url === "string" ? message.payload.url : "";
  return <div className={`room-card card-${card || "note"}`}>
    <p>{message.text}</p>
    {url ? <a className="button quiet" href={url} target="_blank" rel="noreferrer">링크 열기 ↗</a> : null}
    {card === "brief" ? <small>아래 진행 현황에서 가이드 내용을 확인할 수 있습니다.</small> : null}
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
  const [reviewing, setReviewing] = useState(false);
  const pending = submission.status === "SUBMITTED";

  function review(decision: "approve" | "changes") {
    const comments = rows
      .map(row => ({ seconds: parseTimecode(row.seconds), kind: row.kind, text: row.text.trim() }))
      .filter(row => row.text);
    if (decision === "changes" && !note.trim() && !comments.length) return;
    if (rows.some(row => row.seconds.trim() && parseTimecode(row.seconds) == null)) return;
    onAct("review", { submission_id: submission.id, decision, note: note.trim(), comments });
    setReviewing(false);
  }

  return <div className="submission">
    <div className="submission-head">
      <strong>{SUBMISSION_LABELS[submission.kind] || submission.kind} v{submission.version}</strong>
      <Badge tone={submission.status === "APPROVED" ? "success" : submission.status === "CHANGES_REQUESTED" ? "warn" : "info"}>{submission.status_label}</Badge>
    </div>
    <p><a href={submission.url} target="_blank" rel="noreferrer">{submission.url}</a></p>
    {submission.note ? <p className="preserve-text">{submission.note}</p> : null}
    {submission.review_note ? <p className="preserve-text review-note">검수 의견: {submission.review_note}</p> : null}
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
    {canResolve ? <label className="comment-resolve"><input type="checkbox" checked={comment.resolved} disabled={busy} onChange={e => onAct("resolve_comment", { comment_id: comment.id, resolved: e.target.checked })} /> 해결</label> : comment.resolved ? <span className="comment-done">해결됨</span> : null}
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
