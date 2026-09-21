"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { matchingApi, type Campaign, type Consultation, type NextAction, type Offer, type RoomMessage, type SchedulePlan } from "@/lib/matching-api";
import { validateScheduleInput } from "@/lib/safety";
import { feeRangeLabel } from "@/lib/matching-options";
import { EXPIRING_OFFER_STATUSES, chatSectionKey, dDay, isPitchPending, offerStage, timeAgo, type ChatSectionKey, type StageTone } from "@/lib/thread-format";
import { readPinnedThreads, togglePinnedThread, writePinnedThreads } from "@/lib/chat-pins";
import { CollabRoom } from "./collab-room";
import { OfferCard, creatorFeeSummary } from "./matching-shared";
import { Badge, EmptyState, Modal, SectionHeader, Tabs } from "./ui";
import { THREAD_EVENT, notifyMenuOpen, notifyThreadChange } from "./use-url-tab";

type Side = "business" | "creator";
type RoomItem = { id: string; title: string; subtitle: string; status: string; stage: string; stageTone: StageTone; dDayLabel: string | null; dDayUrgent: boolean; lastText: string; lastAt: string | null; unread: number; action: NextAction; offer?: Offer };
const EXPIRING_OFFER = EXPIRING_OFFER_STATUSES;
const ACTORS: Record<string, string> = { business: "광고주", creator: "크리에이터", operator: "포투런", none: "완료" };
const SCHEDULE_ROWS: { key: keyof SchedulePlan; label: string }[] = [
  { key: "brief_due_at", label: "가이드 전달" },
  { key: "plan_due_at", label: "기획안 제출" },
  { key: "plan_review_due_at", label: "기획안 검수" },
  { key: "draft_due_at", label: "초안 제출" },
  { key: "draft_review_due_at", label: "초안 검수" },
  { key: "publication_due_at", label: "공개" },
  { key: "settlement_due_at", label: "지급 완료 보고" },
];

function dateLabel(value: string | null) {
  return value ? timestamp(value) : "기한 미정";
}

function buildItems(side: Side, offers: Offer[]): RoomItem[] {
  return offers.map(offer => {
    const stage = offerStage(offer.status);
    const due = EXPIRING_OFFER.includes(offer.status) ? dDay(offer.expires_at) : null;
    return {
      id: `offer:${offer.id}`, offer,
      title: side === "business" ? offer.channel_title : offer.campaign.brand,
      subtitle: offer.campaign.title || offer.campaign.brand,
      status: offer.status, stage: stage?.label || offer.status_label, stageTone: stage?.tone || "neutral",
      dDayLabel: due?.label || null, dDayUrgent: due?.urgent || false,
      lastText: offer.room?.last_text || offer.operator_note || offer.status_label,
      lastAt: offer.room?.last_at || offer.updated_at, unread: offer.room?.unread || 0,
      action: offer.next_action,
    };
  });
}

function isHistory(item: RoomItem) {
  const expiredOffer = ["APPLIED", "SENT", "COUNTER", "INTERESTED"].includes(item.status) &&
    new Date(item.offer?.expires_at || 0).getTime() <= Date.now();
  return ["CLOSED", "COMPLETED"].includes(item.offer?.campaign.status || "") ||
    ["DECLINED", "EXPIRED", "WITHDRAWN"].includes(item.status) || expiredOffer;
}

function isPitch(item: RoomItem) {
  return !isHistory(item) && isPitchPending(item.offer);
}

function introCopy(offer: Offer, side: Side) {
  const pitched = offer.source === "CREATOR_PITCHED";
  if (offer.status === "APPLIED") {
    if (side === "business") return pitched ? "크리에이터가 보낸 역제안입니다. 내용을 확인하고 협의할 후보를 선택하세요." : "지원 내용을 확인하고 협의할 후보를 선택하세요.";
    return pitched ? "기업이 역제안을 검토하고 있습니다. 수락 전에도 아래 채팅에서 조건을 협의할 수 있습니다." : "기업이 지원을 검토하고 있습니다. 검토 전에는 지원을 수정하거나 철회할 수 있습니다.";
  }
  if (side === "business" && offer.status === "SENT" && offer.source === "BUSINESS_SOURCED") return "크리에이터의 응답을 기다리고 있습니다. 응답 전에는 제안을 철회할 수 있습니다.";
  if (side === "creator" && offer.status === "SENT" && offer.source === "BUSINESS_SOURCED") return "기업이 직접 보낸 제안입니다. 조건을 확인하고 응답하세요.";
  return "제안 내용과 진행 기록을 확인하세요.";
}

function NextActionCard({ action, side }: { action: NextAction; side: Side }) {
  const mine = action.actor === side;
  return <div className={`workspace-next-action${mine ? " mine" : ""}`}>
    <div><span className="workspace-next-caption">{mine ? "내 다음 행동" : "다음 진행"}</span><strong>{action.label}</strong><small>{ACTORS[action.actor]} 담당 · {dateLabel(action.due_at)}</small></div>
  </div>;
}

function SchedulePanel({ offer, side, csrf, onChanged, onError }: { offer: Offer; side: Side; csrf: string; onChanged: () => Promise<void>; onError: (value: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [formError, setFormError] = useState("");
  const [dates, setDates] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const pending = offer.schedule_pending;
  const effective = offer.schedule_effective;
  const prefix = side === "business" ? "business" : "matching";
  const closed = ["CLOSED", "COMPLETED"].includes(offer.campaign.status);
  const canPropose = !closed && offer.campaign.mode === "DIRECT" && ["SELECTED", "CONFIRMED"].includes(offer.status);
  async function approve() {
    if (!pending) return;
    setBusy(true); onError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/ack/`, csrf, { version: pending.version });
      await onChanged();
    } catch (error) { onError((error as Error).message); }
    finally { setBusy(false); }
  }
  async function propose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = validateScheduleInput(dates);
    if (invalid) { setFormError(invalid); return; }
    if ((pending || effective) && !note.trim()) { setFormError("일정 변경 사유를 입력해 주세요."); return; }
    if (note.trim().length > 300) { setFormError("변경 사유는 300자 이하로 입력해 주세요."); return; }
    setBusy(true); setFormError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/propose/`, csrf, { ...dates, note: note.trim() });
      setDates({}); setNote(""); setProposing(false);
      await onChanged();
    } catch (error) { setFormError((error as Error).message); }
    finally { setBusy(false); }
  }

  function closePropose() { setProposing(false); setFormError(""); }
  return <section className="workspace-context-section">
    <h3>일정</h3>
    {pending ? <div className="schedule-proposal"><strong>일정안 v{pending.version} · 양측 확인 대기</strong>{pending.note ? <p>{pending.note}</p> : null}<ScheduleRows plan={pending} />
      {pending.mine_approved ? <p className="small-muted">확인 완료 · 상대방 확인을 기다립니다.</p> : <button className="button primary" disabled={busy || closed} onClick={() => void approve()}>일정안 확인</button>}
    </div> : null}
    {effective ? <details open={!pending}><summary>확정된 일정 v{effective.version}</summary><ScheduleRows plan={effective} /></details> : !pending ? <p className="small-muted">{offer.campaign.mode === "DIRECT" ? "단계별 기한을 제안하면 양쪽이 확인합니다." : "포투런이 단계별 기한을 제안하면 양쪽이 확인합니다."}</p> : null}
    {canPropose ? <>
      <button className="button quiet" disabled={busy} onClick={() => { setFormError(""); setProposing(true); }}>새 일정안 제안</button>
      {proposing ? <Modal title="새 일정안 제안" onClose={closePropose}>
        {formError ? <div role="alert" className="notice">{formError}</div> : null}
        <form className="matching-form schedule-form" onSubmit={propose}>
          {SCHEDULE_ROWS.map(row => <label key={row.key}>{row.label}<input type="datetime-local" value={dates[row.key] || ""} onChange={e => setDates(previous => ({ ...previous, [row.key]: e.target.value }))} /></label>)}
          <label className="full-width">변경 사유{(pending || effective) ? " (필수)" : " (선택)"}<input required={Boolean(pending || effective)} maxLength={300} value={note} onChange={e => setNote(e.target.value)} placeholder="일정을 조정하는 이유" /></label>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>일정안 제안</button></div>
        </form>
      </Modal> : null}
    </> : null}
  </section>;
}

function ScheduleRows({ plan }: { plan: SchedulePlan }) {
  return <dl className="schedule-rows">{SCHEDULE_ROWS.filter(row => plan[row.key]).map(row => <div key={row.key}><dt>{row.label}</dt><dd>{dateLabel(plan[row.key] as string)}</dd></div>)}</dl>;
}

export function ConsultationRoom({ campaign, csrf, onChanged, onError }: { campaign: Campaign; csrf: string; onChanged: () => Promise<void>; onError: (value: string) => void }) {
  const [room, setRoom] = useState<Consultation>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const lastIdRef = useRef(0);
  const changedRef = useRef(onChanged);
  const errorRef = useRef(onError);
  useEffect(() => { changedRef.current = onChanged; errorRef.current = onError; }, [onChanged, onError]);
  const load = useCallback(async (before = 0) => {
    const data = await matchingApi<Consultation>(`business/campaigns/${campaign.id}/consultation/${before ? `?before=${before}` : ""}`);
    if (before) setRoom(previous => previous ? { ...previous, has_more: data.has_more, messages: [...data.messages, ...previous.messages] } : data);
    else {
      setRoom(previous => previous && previous.messages.length > data.messages.length && previous.last_id === data.last_id ? previous : data);
      if (data.last_id !== lastIdRef.current) { lastIdRef.current = data.last_id; void changedRef.current(); }
      if (data.last_id > data.last_read) void matchingApi(`business/campaigns/${campaign.id}/consultation/read/`, csrf, { last_read_id: data.last_id }).then(() => changedRef.current()).catch(() => {});
    }
  }, [campaign.id, csrf]);
  useEffect(() => {
    void load().catch(error => errorRef.current((error as Error).message));
    const timer = setInterval(() => void load().catch(() => {}), 5000);
    return () => clearInterval(timer);
  }, [load]);
  useEffect(() => { if (room) scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [room?.last_id]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = text.trim();
    if (!value || busy) return;
    setBusy(true); onError("");
    try {
      await matchingApi(`business/campaigns/${campaign.id}/consultation/messages/`, csrf, { text: value, client_key: crypto.randomUUID() });
      setText(""); await load();
    } catch (error) { onError((error as Error).message); }
    finally { setBusy(false); }
  }

  return <div className="consultation-room ph-no-capture">
    <div className="workspace-room-heading"><span>포투런 상담방</span><h2>{campaign.title || campaign.brand}</h2><p>광고 의뢰의 조건과 진행 안내를 이곳에서 확인하세요.</p></div>
    <div className="workspace-conversation" ref={scrollRef}>
      {room?.has_more ? <button className="button quiet" onClick={() => void load(room.messages[0]?.id)}>이전 메시지 더 보기</button> : null}
      <div className="consultation-intro"><strong>광고 의뢰 접수</strong><p>{campaign.brand} · {campaign.schedule}</p><span>{campaign.public_note || campaign.status_label}</span></div>
      {room?.messages.map((item: RoomMessage) => <div className={`room-bubble${item.mine ? " mine" : ""}`} key={item.id}>{!item.mine ? <small className="room-side">포투런</small> : null}<p>{item.text}</p><small className="room-time">{timestamp(item.created_at)}</small></div>)}
    </div>
    {room?.open ? <form className="room-composer" onSubmit={send}><textarea aria-label="상담 메시지 입력" maxLength={3000} rows={2} placeholder="포투런에 문의하거나 조건을 알려주세요" value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button type="submit" className="button primary" disabled={busy || !text.trim()}>보내기</button></form> : <p className="small-muted">상담이 종료되었습니다. 기록을 확인할 수 있습니다.</p>}
  </div>;
}

function byRecent(a: RoomItem, b: RoomItem) {
  return new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime();
}

/** 패널 2줄 행. 본문 버튼과 핀 버튼을 형제로 둬 중첩 버튼을 피한다. */
function RoomRow({ item, selected, pinned, onOpen, onTogglePin }: { item: RoomItem; selected: boolean; pinned: boolean; onOpen: (item: RoomItem) => void; onTogglePin: (id: string) => void }) {
  return <div className={`workspace-room-row${selected ? " selected" : ""}`}>
    <button type="button" className="workspace-room-item" aria-current={selected || undefined} onClick={() => onOpen(item)}>
      <span className="workspace-room-copy"><span className="workspace-room-top"><strong>{item.title}</strong><span className="workspace-room-meta">{item.dDayLabel ? <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>{item.dDayLabel}</span> : null}<time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time></span></span><small>{item.offer?.source === "CREATOR_PITCHED" ? <Badge tone="info">역제안</Badge> : null}{item.subtitle}</small></span>
      {item.unread ? <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>{item.unread > 9 ? "9+" : item.unread}</b> : null}
    </button>
    <button type="button" className="chat-pin" aria-pressed={pinned} aria-label={pinned ? `고정 해제: ${item.title}` : `고정하기: ${item.title}`} onClick={() => onTogglePin(item.id)}><PinIcon /></button>
  </div>;
}

function PinIcon() {
  return <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 4h6l1 7 3 3v2H5v-2l3-3Z" /><path d="M12 16v5" /></svg>;
}

/** 접힘형 섹션. 검색 중에는 forceOpen으로 펼치고, 종료는 구분선 스타일을 쓴다. */
function ChevronIcon() {
  return <svg className="fold-chevron" width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg>;
}

/** 버튼식 접힘 섹션. 네이티브 details 마커의 엔진별 편차를 피한다. */
function RoomSection({ title, items, currentId, limit, open, emptyText, separator = false, pinnedIds, onOpen, onTogglePin, onToggle, onMore }: { title: string; items: RoomItem[]; currentId: string; limit: number; open: boolean; emptyText?: string; separator?: boolean; pinnedIds: string[]; onOpen: (item: RoomItem) => void; onTogglePin: (id: string) => void; onToggle: () => void; onMore: () => void }) {
  if (!items.length && !emptyText) return null;
  const visible = items.slice(0, limit);
  return <div className={`workspace-section${separator ? " workspace-history" : ""}`}>
    {items.length ? <button type="button" className="workspace-section-title workspace-fold-toggle" aria-expanded={open} onClick={onToggle}>
      {title}<span className="workspace-section-count">{items.length}</span><ChevronIcon />
    </button> : <h3 className="workspace-section-title">{title}</h3>}
    {items.length ? (open ? <>{visible.map(item => <RoomRow key={item.id} item={item} selected={currentId === item.id} pinned={pinnedIds.includes(item.id)} onOpen={onOpen} onTogglePin={onTogglePin} />)}{visible.length < items.length ? <button type="button" className="button quiet" onClick={onMore}>더 보기 ({visible.length}/{items.length})</button> : null}</> : null) : <p className="workspace-list-empty">{emptyText}</p>}
  </div>;
}

function OfferRoomHeader({ offer, side, onDetail, contextOpen, onToggleContext }: { offer: Offer; side: Side; onDetail: () => void; contextOpen: boolean; onToggleContext: () => void }) {
  const name = side === "business" ? offer.channel_title : offer.campaign.brand;
  const stage = offerStage(offer.status);
  return <div className="workspace-room-header">
    <span className="workspace-room-avatar" aria-hidden="true">{name.charAt(0)}</span>
    <span className="workspace-room-identity"><strong>{name}</strong><small>{offer.campaign.title || offer.campaign.brand}</small></span>
    {stage ? <Badge tone={stage.tone}>{stage.label}</Badge> : <Badge tone="neutral">{offer.status_label}</Badge>}
    <button type="button" className="button quiet" aria-expanded={contextOpen} onClick={onToggleContext}>현황</button>
    <button type="button" className="button quiet" onClick={onDetail}>{side === "business" ? "제안 요약" : "공고 보기"}</button>
  </div>;
}

function OfferDetailBody({ offer, side }: { offer: Offer; side: Side }) {
  if (side === "business") {
    return <div className="offer-detail">
      <dl className="detail-list">
        <div><dt>채널</dt><dd>{offer.channel_title}</dd></div>
        {feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max) ? <div><dt>제안 보수</dt><dd>{feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max)}</dd></div> : null}
        {creatorFeeSummary(offer) ? <div><dt>희망 보수</dt><dd>{creatorFeeSummary(offer)}</dd></div> : null}
        {offer.idea ? <div><dt>아이디어·조건</dt><dd className="preserve-text">{offer.idea}</dd></div> : null}
        {offer.available_schedule ? <div><dt>가능 일정</dt><dd>{offer.available_schedule}</dd></div> : null}
        {offer.business_note ? <div><dt>제안 메시지</dt><dd className="preserve-text">{offer.business_note}</dd></div> : null}
      </dl>
      {offer.channel_youtube_id ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(offer.channel_youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 보기 ↗</a> : null}
    </div>;
  }
  const campaign = offer.campaign;
  return <div className="offer-detail">
    <dl className="detail-list">{[["브랜드·제품", campaign.brand], ["목표", campaign.objective], ["희망 PPL 유형", campaign.desired_ppl_type_label || "미정"], ["목표 시청자", campaign.audience], ["기업 총예산", `${number(campaign.budget_min)}~${number(campaign.budget_max)}원`], ["일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
    {campaign.product_url ? <a href={campaign.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
  </div>;
}

function ContextSummary({ offer, side }: { offer: Offer; side: Side }) {
  const due = EXPIRING_OFFER.includes(offer.status) ? dDay(offer.expires_at) : null;
  return <div className="workspace-context-section">
    <dl className="schedule-rows">
      <div><dt>상대</dt><dd>{side === "business" ? offer.channel_title : offer.campaign.brand}</dd></div>
      <div><dt>캠페인</dt><dd>{offer.campaign.title || offer.campaign.brand}</dd></div>
      {feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max) ? <div><dt>제안 보수</dt><dd>{feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max)}</dd></div> : null}
      {creatorFeeSummary(offer) ? <div><dt>희망 보수</dt><dd>{creatorFeeSummary(offer)}</dd></div> : null}
      {offer.room ? <div><dt>진행 단계</dt><dd>{offer.room.progress_label}</dd></div> : null}
      {due ? <div><dt>응답 기한</dt><dd>{due.label}</dd></div> : null}
    </dl>
  </div>;
}

function ContextTerms({ offer, side, csrf, reload, setError }: { offer: Offer; side: Side; csrf: string; reload: () => Promise<void>; setError: (error: string) => void }) {
  if (!["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status)) {
    return <div className="workspace-context-section"><h3>제안 조건</h3>
      {feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max) ? <p>제안 보수 <strong>{feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max)}</strong></p> : null}
      {creatorFeeSummary(offer) ? <p>희망 보수 <strong>{creatorFeeSummary(offer)}</strong></p> : null}
      {offer.idea ? <p className="preserve-text">{offer.idea}</p> : null}
      {offer.available_schedule ? <p>가능 일정: {offer.available_schedule}</p> : null}
      {side === "creator" && offer.source === "BUSINESS_SOURCED" && offer.business_note ? <p className="preserve-text">기업 제안 메시지: {offer.business_note}</p> : null}
      <p className="small-muted">전체 내용과 응답은 대화 화면에서 확인하세요.</p>
    </div>;
  }
  return <div className="workspace-context-section"><h3>제안·확정 조건</h3><OfferCard key={offer.id} offer={offer} side={side} csrf={csrf} reload={reload} setError={setError} showRoom={false} /></div>;
}

function OfferContextPanel({ item, side, csrf, onChanged, setError, onClose }: { item: RoomItem; side: Side; csrf: string; onChanged: () => Promise<void>; setError: (error: string) => void; onClose: () => void }) {
  const [tab, setTab] = useState("summary");
  const offer = item.offer;
  if (!offer) return null;
  return <>
    <SectionHeader title="현황" actions={<><Badge tone={isHistory(item) ? "neutral" : "info"}>{offer.status_label}</Badge><button type="button" className="button quiet workspace-context-close" onClick={onClose} aria-label="현황 닫기">닫기 ×</button></>} />
    <Tabs variant="pill" label="현황 정보" value={tab} onChange={setTab} items={[{ key: "summary", label: "요약" }, { key: "schedule", label: "일정" }, { key: "terms", label: "조건" }]} />
    {tab === "summary" ? <ContextSummary offer={offer} side={side} /> : tab === "schedule" ? <SchedulePanel key={item.id} offer={offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} /> : <ContextTerms key={item.id} offer={offer} side={side} csrf={csrf} reload={onChanged} setError={setError} />}
  </>;
}

const SECTION_PAGE_SIZE = 30;

/** URL ?thread 값을 읽고 popstate·스레드 이벤트에 동기화한다. 패널과 메인이 공유한다. */
export function useThreadId() {
  const [threadId, setThreadId] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("thread") || "");
  useEffect(() => {
    const sync = () => setThreadId(new URLSearchParams(window.location.search).get("thread") || "");
    window.addEventListener("popstate", sync);
    window.addEventListener(THREAD_EVENT, sync);
    return () => { window.removeEventListener("popstate", sync); window.removeEventListener(THREAD_EVENT, sync); };
  }, []);
  return threadId;
}

const SECTION_TITLES: Record<ChatSectionKey, string> = { mine: "내 차례", progressing: "진행 중", pending: "검토 대기", history: "종료" };
const PINNED_TITLE = "고정됨";

/** 고정+상태 섹션별로 묶는다. 핀은 고정됨에만 단일 소속되고, 검토 대기 안에서는 수락 전 역제안을 뒤에 둔다. */
function groupChatItems(items: RoomItem[], side: Side, pinnedIds: string[]): { pinned: RoomItem[] } & Record<ChatSectionKey, RoomItem[]> {
  const pinnedSet = new Set(pinnedIds);
  const grouped: { pinned: RoomItem[] } & Record<ChatSectionKey, RoomItem[]> = { pinned: [], mine: [], progressing: [], pending: [], history: [] };
  for (const item of items) {
    if (pinnedSet.has(item.id)) { grouped.pinned.push(item); continue; }
    grouped[item.offer ? chatSectionKey(item.offer, item.action.actor, side) : "pending"].push(item);
  }
  grouped.pinned.sort(byRecent);
  grouped.mine.sort(byRecent);
  grouped.progressing.sort(byRecent);
  grouped.pending.sort((a, b) => Number(isPitch(a)) - Number(isPitch(b)) || byRecent(a, b));
  grouped.history.sort(byRecent);
  return grouped;
}

function matchesQuery(item: RoomItem, query: string) {
  return `${item.title} ${item.subtitle} ${item.stage}`.toLowerCase().includes(query);
}

/** 좌측 패널의 채팅 목록: 검색 + 상태 그룹 섹션. 방 선택은 앱의 openThread에 위임한다. */
export function ChatPanelList({ side, offers, currentId, onOpenThread }: { side: Side; offers: Offer[]; currentId: string; onOpenThread: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const [limits, setLimits] = useState<Record<string, number>>({ pinned: SECTION_PAGE_SIZE, mine: SECTION_PAGE_SIZE, progressing: SECTION_PAGE_SIZE, pending: SECTION_PAGE_SIZE, history: SECTION_PAGE_SIZE });
  const [pinnedIds, setPinnedIds] = useState<string[]>(() => {
    try {
      return typeof window === "undefined" ? [] : readPinnedThreads(window.localStorage);
    } catch {
      return [];
    }
  });
  const searchRef = useRef<HTMLInputElement>(null);
  /** Escape 판정용 검색어. 신뢰할 수 있는 Escape는 DOM 값을 먼저 비우므로 상태 대신 본다. */
  const queryRef = useRef("");
  const items = useMemo(() => buildItems(side, offers), [side, offers]);
  const normalized = query.trim().toLowerCase();
  const sections = useMemo(() => groupChatItems(normalized ? items.filter(item => matchesQuery(item, normalized)) : items, side, pinnedIds), [items, normalized, side, pinnedIds]);
  const total = sections.pinned.length + sections.mine.length + sections.progressing.length + sections.pending.length + sections.history.length;
  const [fold, setFold] = useState<Record<string, boolean>>(() => {
    const grouped = groupChatItems(items, side, pinnedIds);
    const anyActive = grouped.pinned.length + grouped.mine.length + grouped.progressing.length + grouped.pending.length > 0;
    return { pinned: true, mine: true, progressing: true, pending: true, history: !anyActive };
  });

  function toggleFold(section: string) {
    setFold(previous => ({ ...previous, [section]: !previous[section] }));
  }

  function togglePin(id: string) {
    const next = togglePinnedThread(pinnedIds, id);
    setPinnedIds(next);
    try {
      writePinnedThreads(window.localStorage, next);
    } catch {
      // 저장 차단 환경은 메모리 상태로만 유지한다.
    }
  }

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "k") {
        const target = event.target as HTMLElement | null;
        if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) return;
        event.preventDefault();
        searchRef.current?.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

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
    setLimits(previous => ({ ...previous, [section]: (previous[section] || SECTION_PAGE_SIZE) + SECTION_PAGE_SIZE }));
  }
  // 알림 딥링크 등으로 제한 밖 방이 선택되면 해당 섹션을 펼쳐 선택을 보이게 한다.
  useEffect(() => {
    if (!currentId) return;
    for (const [section, rows] of Object.entries(sections)) {
      const index = rows.findIndex(item => item.id === currentId);
      if (index < 0) continue;
      if (index >= (limits[section] || SECTION_PAGE_SIZE)) {
        setLimits(previous => ({ ...previous, [section]: index + 1 }));
      }
      setFold(previous => (previous[section] ? previous : { ...previous, [section]: true }));
    }
  }, [currentId, sections, limits]);
  const open = (item: RoomItem) => onOpenThread(item.id);
  const searching = normalized !== "";
  return <section className="chat-panel ph-no-capture" aria-label="채팅 목록">
    <div className="chat-search">
      <input ref={searchRef} type="search" role="searchbox" aria-label="채팅 검색" aria-keyshortcuts="Control+k Meta+k" placeholder="채팅 검색" autoComplete="off" value={query} onChange={event => { queryRef.current = event.target.value; setQuery(event.target.value); }} />
    </div>
    {total ? <>
      <RoomSection title={PINNED_TITLE} items={sections.pinned} currentId={currentId} limit={limits.pinned} open={fold.pinned || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("pinned")} onMore={() => more("pinned")} />
      <RoomSection title={SECTION_TITLES.mine} items={sections.mine} currentId={currentId} limit={limits.mine} open={fold.mine || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("mine")} onMore={() => more("mine")} />
      <RoomSection title={SECTION_TITLES.progressing} items={sections.progressing} currentId={currentId} limit={limits.progressing} open={fold.progressing || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("progressing")} onMore={() => more("progressing")} />
      <RoomSection title={SECTION_TITLES.pending} items={sections.pending} currentId={currentId} limit={limits.pending} open={fold.pending || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("pending")} onMore={() => more("pending")} />
      <RoomSection title={SECTION_TITLES.history} items={sections.history} currentId={currentId} limit={limits.history} open={fold.history || searching} emptyText={searching ? undefined : "종료된 협업이 없습니다."} separator pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("history")} onMore={() => more("history")} />
    </> : <p className="workspace-list-empty">{searching ? "검색 결과가 없습니다." : "아직 협업이 없습니다."}</p>}
  </section>;
}

/** 메인 영역의 채팅방: URL ?thread의 대화를 그리고, 없으면 빈 상태를 둔다. */
export function ChatMain({ side, offers, csrf, onChanged, onNew, onProfile, onDiscover, onMarket }: { side: Side; offers: Offer[]; csrf: string; onChanged: () => Promise<void>; onNew?: () => void; onProfile: () => void; onDiscover?: () => void; onMarket?: () => void }) {
  const threadId = useThreadId();
  const [error, setError] = useState("");
  const [cleared, setCleared] = useState("");
  const [detail, setDetail] = useState<Offer | null>(null);
  const [contextOpen, setContextOpen] = useState(false);
  const reloadRef = useRef(onChanged);
  /** 현재 방 항목이 push로 열린 것인지. 닫기 버튼의 back/replace 판정에 쓴다. */
  const pushedRef = useRef(false);
  useEffect(() => { reloadRef.current = onChanged; }, [onChanged]);
  useEffect(() => {
    const timer = setInterval(() => { if (document.visibilityState === "visible") void reloadRef.current().catch(() => {}); }, 15000);
    return () => clearInterval(timer);
  }, []);
  const items = useMemo(() => buildItems(side, offers), [side, offers]);
  const current = items.find(item => item.id === threadId) || null;
  const introRoomActive = !!current?.offer && !["DECLINED", "WITHDRAWN", "EXPIRED"].includes(current.offer.status) && !["CLOSED", "COMPLETED", "AGREED"].includes(current.offer.campaign.status);

  // 스레드가 바뀌면 방별 UI 상태를 초기화한다.
  useEffect(() => { setError(""); setDetail(null); setContextOpen(false); }, [threadId]);
  // 존재하지 않거나 권한 없는 값이면 목록으로 돌리고 안내한다. replace 정규화라 알리지 않는다.
  useEffect(() => {
    if (!threadId || current || threadId === cleared) return;
    setCleared(threadId);
    setError("대화를 찾을 수 없습니다. 목록에서 다시 선택해 주세요.");
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
    pushedRef.current = false;
  }, [threadId, current, cleared]);
  useEffect(() => {
    const handle = () => {
      const fromUrl = new URLSearchParams(window.location.search).get("thread") || "";
      pushedRef.current = fromUrl !== "" && items.some(item => item.id === fromUrl);
    };
    window.addEventListener("popstate", handle);
    window.addEventListener(THREAD_EVENT, handle);
    return () => { window.removeEventListener("popstate", handle); window.removeEventListener(THREAD_EVENT, handle); };
  }, [items]);
  function back() {
    setContextOpen(false);
    // 목록이 드로어 안에 있으므로 복귀할 때 드로어를 열어 방 목록을 보여준다.
    // push로 연 방은 뒤로가기로 닫아 브라우저 버튼과 같은 결과를 낸다.
    // 직접 URL 진입이면 목록 URL을 replace로 만들고 패널에 알린다.
    if (pushedRef.current) { pushedRef.current = false; window.history.back(); notifyMenuOpen(); return; }
    const url = new URL(window.location.href); url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
    notifyMenuOpen();
  }
  useEffect(() => {
    if (!contextOpen) return;
    function onKeyDown(event: KeyboardEvent) { if (event.key === "Escape") setContextOpen(false); }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [contextOpen]);
  const grouped = useMemo(() => groupChatItems(items, side, []), [items, side]);
  const summaryParts = (Object.keys(SECTION_TITLES) as ChatSectionKey[]).filter(key => grouped[key].length).map(key => `${SECTION_TITLES[key]} ${grouped[key].length}개`);
  return <section className="collaboration-workspace chat-main ph-no-capture" aria-label="채팅">
    <div className="workspace-main">{error ? <div role="alert" className="notice">{error}</div> : null}{current ? <><div className="workspace-mobile-back"><button className="button quiet" onClick={back}>← 채팅 목록</button></div>
      <NextActionCard action={current.action} side={side} />
      {current.offer?.schedule_pending ? <details className="workspace-main-schedule"><summary>일정안 v{current.offer.schedule_pending.version} 확인</summary><SchedulePanel key={current.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} /></details> : null}
      {current.offer ? ["INTERESTED", "SELECTED", "CONFIRMED"].includes(current.offer.status) ? <div className="workspace-offer-room"><OfferRoomHeader offer={current.offer} side={side} onDetail={() => setDetail(current.offer || null)} contextOpen={contextOpen} onToggleContext={() => setContextOpen(previous => !previous)} /><CollabRoom key={current.offer.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} /></div> : <div className="workspace-offer-intro"><div className="workspace-intro-head"><SectionHeader title={current.title} description={introCopy(current.offer, side)} actions={<button type="button" className="button quiet" aria-expanded={contextOpen} onClick={() => setContextOpen(previous => !previous)}>현황 보기</button>} /></div><OfferCard key={current.id} offer={current.offer} side={side} csrf={csrf} reload={onChanged} setError={setError} showRoom={false} /><div className="workspace-intro-room"><h3>{introRoomActive ? "문의 메시지" : "대화 기록"}</h3><CollabRoom key={`intro-${current.offer.id}`} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} /></div></div> : null}
    </> : <div className="workspace-empty-detail">{!items.length ? <EmptyState title="아직 시작된 대화가 없어요" description={side === "business" ? "조건에 맞는 크리에이터를 찾아 제안하면 여기서 대화가 시작됩니다." : "공개 캠페인을 둘러보고 지원하면 여기서 대화가 시작됩니다."} actions={side === "business" ? <>{onDiscover ? <button className="button primary" onClick={onDiscover}>크리에이터 탐색하기</button> : null}{onNew ? <button className={onDiscover ? "button quiet" : "button primary"} onClick={onNew}>새 의뢰 작성</button> : null}</> : <>{onMarket ? <button className="button primary" onClick={onMarket}>캠페인 탐색하기</button> : null}<button className={onMarket ? "button quiet" : "button primary"} onClick={onProfile}>협업 조건 등록하기</button></>} /> : <EmptyState title="대화를 선택해 주세요" description={`${summaryParts.join(" · ")}가 있습니다. 목록에서 대화를 고르면 여기서 이어집니다.`} actions={side === "business" ? <><button type="button" className="button primary workspace-list-open" onClick={notifyMenuOpen}>채팅 목록</button>{onDiscover ? <button className="button primary" onClick={onDiscover}>크리에이터 탐색하기</button> : null}</> : <><button type="button" className="button primary workspace-list-open" onClick={notifyMenuOpen}>채팅 목록</button>{onMarket ? <button className="button primary" onClick={onMarket}>캠페인 탐색하기</button> : null}</>} />}</div>}</div>
    {current?.offer ? <aside className={`workspace-context${contextOpen ? " open" : ""}`} aria-label="현황" aria-hidden={!contextOpen} inert={!contextOpen}><OfferContextPanel item={current} side={side} csrf={csrf} onChanged={onChanged} setError={setError} onClose={() => setContextOpen(false)} /></aside> : null}
    {detail ? <Modal title={side === "business" ? "제안 요약" : "캠페인 공고"} onClose={() => setDetail(null)}><OfferDetailBody offer={detail} side={side} /></Modal> : null}
  </section>;
}
