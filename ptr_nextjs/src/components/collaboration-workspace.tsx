"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from "react";
import dynamic from "next/dynamic";
import { number, timestamp, type Channel } from "@/lib/creator-api";
import { matchingApi, type Campaign, type Inquiry, type DiscoveryTarget, type NextAction, type Offer, type SchedulePlan } from "@/lib/matching-api";
import { validateScheduleInput } from "@/lib/safety";
import { feeRangeLabel } from "@/lib/matching-options";
import { EXPIRING_OFFER_STATUSES, chatSectionKey, consultationSectionKey, dDay, offerHistoryResult, offerStage, timeAgo, type ChatSectionKey, type StageTone } from "@/lib/thread-format";
import { PINNED_THREADS_KEY, readPinnedThreads, togglePinnedThread } from "@/lib/chat-pins";
import { ConsultationRoom } from "./consultation-room";
export { ConsultationRoom } from "./consultation-room";
import { CollabRoom, type CollabRoomActions, type RoomDraft } from "./collab-room";
import { OfferCard, creatorFeeSummary } from "./matching-shared";
import { EmptyState, Modal, SectionHeader, TabPanel, Tabs } from "./ui";
import { IdentityAvatar } from "./identity-avatar";
import { guardNavigation } from "./use-unsaved-changes";
import { safeExternalUrl, youtubeChannelUrl } from "@/lib/external-links";
import { ChatIcon } from "./chat-icon";
import { ChatMenu } from "./chat-menu";
import { THREAD_EVENT, notifyThreadChange } from "./use-url-tab";

const InquiryChat = dynamic(() => import("./inquiry-chat").then(module => module.InquiryChat));

type Side = "business" | "creator";
const EMPTY_CAMPAIGNS: Campaign[] = [];
const EMPTY_INQUIRIES: Inquiry[] = [];
type RoomItem = { image?: string | null; company?: boolean; id: string; section: ChatSectionKey; title: string; subtitle: string; status: string; stage: string; stageTone: StageTone; result: string; mine: boolean; dDayLabel: string | null; dDayUrgent: boolean; lastText: string; lastAt: string | null; unread: number; action: NextAction; offer?: Offer; campaign?: Campaign; inquiry?: Inquiry };
const EXPIRING_OFFER = EXPIRING_OFFER_STATUSES;
const ACTORS: Record<string, string> = { business: "광고주", creator: "인플루언서", operator: "포투런", none: "완료" };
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

function buildItems(side: Side, offers: Offer[], campaigns: Campaign[] = [], inquiries: Inquiry[] = []): RoomItem[] {
  const offerItems: RoomItem[] = offers.map(offer => {
    const stage = offerStage(offer.status);
    const section = chatSectionKey(offer);
    const due = section === "history" ? null : dDay(offer.next_action.due_at || (EXPIRING_OFFER.includes(offer.status) ? offer.expires_at : null));
    const result = section === "history" ? offerHistoryResult(offer) : "";
    return {
      id: `offer:${offer.id}`, section, offer, image: side === "business" ? offer.channel_thumbnail : offer.company_logo_url, company: side === "creator",
      title: side === "business" ? offer.channel_title : offer.campaign.brand,
      subtitle: offer.campaign.title || offer.campaign.brand,
      status: offer.status, stage: result || (offer.status === "CONFIRMED" ? offer.room?.progress_label || "진행 중" : stage?.label || offer.status_label), stageTone: result ? "neutral" as const : stage?.tone || "neutral" as const, result,
      dDayLabel: due?.label || null, dDayUrgent: due?.urgent || false,
      lastText: offer.room?.last_text || offer.operator_note || offer.status_label,
      lastAt: offer.room?.last_at || offer.updated_at, unread: offer.room?.unread || 0,
      action: offer.next_action, mine: section !== "history" && offer.next_action.actor === side,
    };
  });
  offerItems.push(...inquiries.filter(inquiry => inquiry.status !== "LINKED").map(inquiry => ({
    id: `inquiry:${inquiry.id}`, inquiry, image: side === "business" ? inquiry.channel_thumbnail : inquiry.company_logo_url, company: side === "creator", section: inquiry.open ? "active" as const : "history" as const,
    title: side === "business" ? inquiry.channel_title : inquiry.company_name,
    subtitle: inquiry.campaign_title || "새로운 협업 문의", status: inquiry.status,
    stage: inquiry.open ? inquiry.replied ? "문의 중" : "응답 대기" : "문의 종료", stageTone: inquiry.open ? "info" as const : "neutral" as const,
    result: inquiry.open ? "" : "문의 종료", mine: inquiry.room.unread > 0, dDayLabel: null, dDayUrgent: false,
    lastText: inquiry.room.last_text, lastAt: inquiry.room.last_at || inquiry.updated_at, unread: inquiry.room.unread,
    action: { label: "", actor: "none" as const, due_at: null, key: "" },
  })));
  if (side !== "business") return offerItems;
  return [...offerItems, ...campaigns.filter(campaign => campaign.mode === "OPERATOR" && campaign.status !== "DRAFT").map(campaign => {
    const section = consultationSectionKey(campaign.status, campaign.consultation?.has_text_message);
    const due = section === "history" ? null : dDay(campaign.next_action.due_at);
    return {
      id: `consultation:${campaign.id}`, section, campaign, title: "포투런 상담", subtitle: campaign.title || campaign.brand,
      status: campaign.status, stage: campaign.status === "COMPLETED" ? "완료" : campaign.status === "CLOSED" ? "종료" : campaign.status_label,
      stageTone: "neutral" as const, result: section === "history" ? campaign.status === "COMPLETED" ? "완료" : "종료" : "",
      dDayLabel: due?.label || null, dDayUrgent: due?.urgent || false, lastText: campaign.consultation?.last_text || campaign.public_note || campaign.status_label,
      lastAt: campaign.consultation?.last_at || campaign.created_at, unread: campaign.consultation?.unread || 0, action: campaign.next_action,
      mine: section !== "history" && campaign.next_action.actor === side,
    };
  })];
}


function NextActionCard({ action, side, onOpen, disabled }: { action: NextAction; side: Side; onOpen: () => void; disabled?: boolean }) {
  const mine = action.actor === side;
  return <div className={`workspace-next-action${mine ? " mine" : ""}`}>
    <div><span className="workspace-next-caption">{action.actor === "none" ? "협업 기록" : mine ? "다음 할 일" : "진행 대기"}</span>{mine ? null : <strong>{action.label}</strong>}<small>{action.actor === "none" ? "종료된 협업의 기록을 확인할 수 있어요" : ACTORS[action.actor] + " 담당"}{action.due_at ? " · " + new Date(action.due_at).toLocaleDateString("ko-KR", { month: "long", day: "numeric" }) : ""}</small></div>
    {mine ? <button type="button" className="button primary" disabled={disabled} onClick={event => { event.currentTarget.focus({ preventScroll: true }); onOpen(); }}>{action.label}</button> : null}
  </div>;
}

function SchedulePanel({ offer, side, csrf, onChanged, onError }: { offer: Offer; side: Side; csrf: string; onChanged: () => Promise<void>; onError: (value: string) => void }) {
  const [busy, setBusy] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [formError, setFormError] = useState("");
  const [dateError, setDateError] = useState("");
  const [dates, setDates] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const pending = offer.schedule_pending;
  const effective = offer.schedule_effective;
  const prefix = side === "business" ? "business" : "matching";
  const closed = ["CLOSED", "COMPLETED"].includes(offer.campaign.status);
  const canPropose = !closed && offer.campaign.mode === "DIRECT" && ["SELECTED", "CONFIRMED"].includes(offer.status);
  async function approve() {
    if (!pending || busy) return;
    setBusy(true); onError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/ack/`, csrf, { version: pending.version });
      await onChanged();
    } catch (error) { onError((error as Error).message); }
    finally { setBusy(false); }
  }
  async function propose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const invalid = validateScheduleInput(dates);
    if (invalid) {
      const picked = SCHEDULE_ROWS.filter(row => dates[row.key]);
      const offending = picked.find((row, index) => !Number.isFinite(Date.parse(dates[row.key])) || index > 0 && Date.parse(dates[row.key]) < Date.parse(dates[picked[index - 1].key]));
      setDateError(offending?.key || SCHEDULE_ROWS[0].key); setFormError(invalid);
      const form = event.currentTarget; requestAnimationFrame(() => form.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus()); return;
    }
    setDateError("");
    if ((pending || effective) && !note.trim()) { setFormError("일정 변경 사유를 입력해 주세요."); return; }
    if (note.trim().length > 300) { setFormError("변경 사유는 300자 이하로 입력해 주세요."); return; }
    setBusy(true); setFormError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/propose/`, csrf, { ...Object.fromEntries(Object.entries(dates).map(([key, value]) => [key, value ? `${value}+09:00` : ""])), note: note.trim() });
      setDates({}); setNote(""); setProposing(false);
      await onChanged();
    } catch (error) { setFormError((error as Error).message); }
    finally { setBusy(false); }
  }

  function closePropose() { setProposing(false); setFormError(""); }
  return <section className="workspace-context-section">
    <h3>일정</h3><p className="small-muted">모든 협업 일정은 한국 시간(KST) 기준입니다.</p>
    {pending ? <div className="schedule-proposal"><strong>일정안 v{pending.version} · 양측 확인 대기</strong>{pending.note ? <p>{pending.note}</p> : null}<ScheduleRows plan={pending} previous={effective} />
      {pending.mine_approved ? <p className="small-muted">확인 완료 · 상대방 확인을 기다립니다.</p> : <button className="button primary" disabled={busy || closed} onClick={() => void approve()}>일정안 확인</button>}
    </div> : null}
    {effective ? <details open={!pending}><summary>확정된 일정 v{effective.version}</summary><ScheduleRows plan={effective} /></details> : !pending ? <p className="small-muted">{offer.campaign.mode === "DIRECT" ? "단계별 기한을 제안하면 양쪽이 확인합니다." : "포투런이 단계별 기한을 제안하면 양쪽이 확인합니다."}</p> : null}
    {canPropose ? <>
      <button className="button quiet" disabled={busy} onClick={() => { const source = pending || effective; setDates(Object.fromEntries(SCHEDULE_ROWS.map(row => [row.key, source?.[row.key] ? new Date(new Date(source[row.key] as string).getTime() + 9 * 3600000).toISOString().slice(0, 16) : ""]))); setNote(""); setFormError(""); setProposing(true); }}>새 일정안 제안</button>
      {proposing ? <Modal busy={busy} title="새 일정안 제안" onClose={closePropose}>
        {formError ? <div role="alert" className="notice">{formError}</div> : null}
        <form className="matching-form schedule-form" onSubmit={propose}>
          {SCHEDULE_ROWS.map(row => <label key={row.key}>{row.label}<input type="datetime-local" aria-invalid={dateError === row.key} aria-describedby={dateError === row.key ? `schedule-error-${row.key}` : undefined} value={dates[row.key] || ""} onChange={e => { setDateError(""); setDates(previous => ({ ...previous, [row.key]: e.target.value })); }} />{dateError === row.key ? <span className="field-error" id={`schedule-error-${row.key}`}>{formError}</span> : null}</label>)}
          <label className="full-width">변경 사유{(pending || effective) ? " (필수)" : " (선택)"}<input required={Boolean(pending || effective)} maxLength={300} value={note} onChange={e => setNote(e.target.value)} placeholder="일정을 조정하는 이유" /></label>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>일정안 제안</button></div>
        </form>
      </Modal> : null}
    </> : null}
  </section>;
}

function ScheduleRows({ plan, previous }: { plan: SchedulePlan; previous?: SchedulePlan | null }) {
  return <dl className="schedule-rows">{SCHEDULE_ROWS.filter(row => plan[row.key] || previous?.[row.key]).map(row => { const changed = !!previous && plan[row.key] !== previous[row.key]; return <div key={row.key} className={changed ? "schedule-changed" : undefined}><dt>{row.label}{changed ? " · 변경" : ""}</dt><dd>{changed ? <small>기존: {dateLabel(previous[row.key] as string)}</small> : null}{dateLabel(plan[row.key] as string)}</dd></div>; })}</dl>;
}

function byRecent(a: RoomItem, b: RoomItem) {
  return new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime();
}

/** 패널 행. 본문 버튼과 핀 버튼을 형제로 둬 중첩 버튼을 피한다. */
function RoomRow({ item, selected, pinned, onOpen, onTogglePin }: { item: RoomItem; selected: boolean; pinned: boolean; onOpen: (item: RoomItem) => void; onTogglePin: (id: string) => void }) {
  return <div className={`workspace-room-row${selected ? " selected" : ""}`}>
    <button type="button" className="workspace-room-item" aria-current={selected || undefined} aria-label={`${item.subtitle} · ${item.title} 대화 열기`} onClick={() => onOpen(item)}>
      <IdentityAvatar src={item.image} name={item.title} company={item.company} /><span className="workspace-room-copy">
        <strong className="workspace-room-title">{item.subtitle}</strong>
        <span className="workspace-room-partner"><span>{item.title}</span><time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time></span>
        <small className="workspace-room-preview">{item.lastText}</small>
        <span className="workspace-room-detail"><span className="workspace-room-stage">{item.stage}</span>{item.dDayLabel ? <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>{item.dDayLabel}</span> : null}{item.mine ? <span className="workspace-room-action" title={item.action.label}>내 할 일</span> : null}{item.unread ? <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>{item.unread > 9 ? "9+" : item.unread}</b> : null}</span>
      </span>
    </button>
    <button type="button" className="chat-pin" aria-pressed={pinned} aria-label={pinned ? `고정 해제: ${item.title}` : `고정하기: ${item.title}`} onClick={() => onTogglePin(item.id)}><PinIcon /></button>
  </div>;
}

function PinIcon() {
  return <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 4h6l1 7 3 3v2H5v-2l3-3Z" /><path d="M12 16v5" /></svg>;
}

/** 접힘형 섹션의 화살표. */
function ChevronIcon() {
  return <svg className="fold-chevron" width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m3 4.5 3 3 3-3" /></svg>;
}

/** 버튼식 접힘 섹션. 네이티브 details 마커의 엔진별 편차를 피한다. */
function RoomSection({ title, items, currentId, limit, open, emptyText, separator = false, history = false, pinnedIds, onOpen, onTogglePin, onToggle, onMore }: { title: string; items: RoomItem[]; currentId: string; limit: number; open: boolean; emptyText?: string; separator?: boolean; history?: boolean; pinnedIds: string[]; onOpen: (item: RoomItem) => void; onTogglePin: (id: string) => void; onToggle: () => void; onMore: () => void }) {
  if (!items.length && !emptyText) return null;
  const visible = items.slice(0, limit);
  return <div className={`workspace-section${separator ? " workspace-section-separated" : ""}${history ? " workspace-history" : ""}`}>
    {items.length ? <button type="button" className="workspace-section-title workspace-fold-toggle" aria-expanded={open} onClick={onToggle}>
      {title}<span className="workspace-section-count">{items.length}</span><ChevronIcon />
    </button> : <h3 className="workspace-section-title">{title}</h3>}
    {items.length ? (open ? <>{visible.map(item => <RoomRow key={item.id} item={item} selected={currentId === item.id} pinned={pinnedIds.includes(item.id)} onOpen={onOpen} onTogglePin={onTogglePin} />)}{visible.length < items.length ? <button type="button" className="button quiet" onClick={onMore}>더 보기 ({visible.length}/{items.length})</button> : null}</> : null) : <p className="workspace-list-empty">{emptyText}</p>}
  </div>;
}

function OfferRoomHeader({ offer, side, stage, contextOpen, onToggleContext }: { offer: Offer; side: Side; stage: string; contextOpen: boolean; onToggleContext: () => void }) {
  const name = side === "business" ? offer.channel_title : offer.campaign.brand;
  const href = side === "business" ? youtubeChannelUrl(offer.channel_youtube_id) : safeExternalUrl(offer.company_website);
  return <div className="workspace-room-header">
    <IdentityAvatar src={side === "business" ? offer.channel_thumbnail : offer.company_logo_url} name={name} company={side === "creator"} />
    <span className="workspace-room-identity"><strong>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{name} ↗</a> : name}</strong><small>{offer.campaign.title || offer.campaign.brand} · {stage}</small></span>
    <button type="button" className="button quiet chat-info-button" aria-label="협업 정보" aria-expanded={contextOpen} onClick={event => { event.currentTarget.focus({ preventScroll: true }); onToggleContext(); }}><ChatIcon name="info" /><span>협업 정보</span></button>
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
    <dl className="detail-list">{[["브랜드·제품", campaign.brand], ["목표", campaign.objective], ["희망 PPL 유형", campaign.desired_ppl_type_label || "미정"], ["목표 시청자", campaign.audience], ["광고주 총예산", `${number(campaign.budget_min)}~${number(campaign.budget_max)}원`], ["일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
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
  return <div className="workspace-context-section"><OfferCard key={offer.id} offer={offer} side={side} csrf={csrf} reload={reload} setError={setError} showRoom={false} /></div>;
}

function OfferContextPanel({ item, side, csrf, onChanged, setError, initialTab, onDetail }: { item: RoomItem; side: Side; csrf: string; onChanged: () => Promise<void>; setError: (error: string) => void; initialTab: string; onDetail: () => void }) {
  const [tab, setTab] = useState(initialTab);
  const offer = item.offer;
  if (!offer) return null;
  return <>
    <div className="chat-context-caption"><p>{offer.campaign.title} · {item.stage}</p><button type="button" className="button quiet" onClick={onDetail}>{side === "business" ? "제안 요약" : "공고 보기"}<ChatIcon name="info" /></button></div>
    <Tabs variant="pill" label="현황 정보" value={tab} onChange={next => guardNavigation(() => setTab(next))} items={[{ key: "summary", label: "요약" }, { key: "schedule", label: "일정" }, { key: "terms", label: "조건" }]} />
    <TabPanel label="현황 정보" value={tab}>
      {tab === "summary" ? <ContextSummary offer={offer} side={side} /> : tab === "schedule" ? <SchedulePanel key={item.id} offer={offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} /> : <ContextTerms key={item.id} offer={offer} side={side} csrf={csrf} reload={onChanged} setError={setError} />}
    </TabPanel>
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

const SECTION_TITLES: Record<ChatSectionKey, string> = { active: "협업 진행 중", before: "대화 시작 전", history: "지난 대화" };
const PINNED_TITLE = "고정됨";
const BOARD_SECTIONS: ChatSectionKey[] = ["active", "before", "history"];

/** 좌측 목록과 중앙 현황이 같은 요약·고정 상태를 사용한다. */
export function useChatWorkspace(side: Side, offers: Offer[], csrf: string, campaigns: Campaign[] = EMPTY_CAMPAIGNS, inquiries: Inquiry[] = EMPTY_INQUIRIES) {
  const items = useMemo(() => buildItems(side, offers, campaigns, inquiries), [side, offers, campaigns, inquiries]);
  const [pinnedIds, setPinnedIds] = useState<string[]>([]);
  const [pinError, setPinError] = useState("");
  const pinning = useRef(new Set<string>());
  const pinVersion = useRef(0);
  const accessibleIds = items.map(item => item.id).join(",");

  useEffect(() => {
    if (!csrf) return;
    let active = true;
    const prefix = side === "business" ? "business" : "matching";
    async function loadPins() {
      const version = pinVersion.current;
      try {
        const response = await matchingApi<{ pins: string[] }>(`${prefix}/chat-pins/`);
        const accessible = new Set(accessibleIds ? accessibleIds.split(",") : []);
        const stored = readPinnedThreads(window.localStorage);
        const legacy = stored.filter(id => accessible.has(id));
        for (const thread of legacy) await matchingApi(`${prefix}/chat-pins/`, csrf, { thread, pinned: true });
        if (stored.length && accessible.size) {
          try { window.localStorage.removeItem(PINNED_THREADS_KEY); } catch { /* 서버 고정은 유지한다. */ }
        }
        if (active) {
          if (version === pinVersion.current && pinning.current.size === 0) setPinnedIds([...new Set([...response.pins, ...legacy])]);
          setPinError("");
        }
      } catch {
        if (active) setPinError("고정 목록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.");
      }
    }
    void loadPins();
    return () => { active = false; };
  }, [side, csrf, accessibleIds]);

  async function togglePin(id: string) {
    if (pinning.current.has(id)) return;
    const pinned = !pinnedIds.includes(id);
    pinning.current.add(id);
    pinVersion.current += 1;
    setPinnedIds(previous => togglePinnedThread(previous, id));
    setPinError("");
    try {
      await matchingApi(`${side === "business" ? "business" : "matching"}/chat-pins/`, csrf, { thread: id, pinned });
    } catch (error) {
      setPinnedIds(previous => togglePinnedThread(previous, id));
      setPinError((error as Error).message);
    } finally { pinning.current.delete(id); }
  }
  return { items, pinnedIds, pinError, togglePin, campaigns };
}

type ChatWorkspace = ReturnType<typeof useChatWorkspace>;

/** 고정 대화는 단일 소속으로 맨 위에 둔다. 각 구분 안은 최근 활동순이다. */
function groupChatItems(items: RoomItem[], pinnedIds: string[]): { pinned: RoomItem[] } & Record<ChatSectionKey, RoomItem[]> {
  const pinnedSet = new Set(pinnedIds);
  const grouped: { pinned: RoomItem[] } & Record<ChatSectionKey, RoomItem[]> = { pinned: [], active: [], before: [], history: [] };
  for (const item of items) {
    if (pinnedSet.has(item.id)) { grouped.pinned.push(item); continue; }
    grouped[item.section].push(item);
  }
  grouped.pinned.sort(byRecent);
  grouped.active.sort(byRecent);
  grouped.before.sort(byRecent);
  grouped.history.sort(byRecent);
  return grouped;
}

function matchesQuery(item: RoomItem, query: string) {
  return `${item.title} ${item.subtitle} ${item.stage} ${item.action.label}`.toLowerCase().includes(query);
}

/** 좌측 패널의 채팅 목록: 검색 + 대화 단계 섹션. */
export function ChatPanelList({ workspace, currentId, onOpenThread }: { workspace: ChatWorkspace; currentId: string; onOpenThread: (id: string) => void }) {
  const [query, setQuery] = useState("");
  const [limits, setLimits] = useState<Record<string, number>>({ pinned: SECTION_PAGE_SIZE, active: SECTION_PAGE_SIZE, before: SECTION_PAGE_SIZE, history: SECTION_PAGE_SIZE });
  const { items, pinnedIds, pinError, togglePin } = workspace;
  const searchRef = useRef<HTMLInputElement>(null);
  /** Escape 판정용 검색어. 신뢰할 수 있는 Escape는 DOM 값을 먼저 비우므로 상태 대신 본다. */
  const queryRef = useRef("");
  const normalized = query.trim().toLowerCase();
  const sections = useMemo(() => groupChatItems(normalized ? items.filter(item => matchesQuery(item, normalized)) : items, pinnedIds), [items, normalized, pinnedIds]);
  const total = sections.pinned.length + sections.active.length + sections.before.length + sections.history.length;
  const [fold, setFold] = useState<Record<string, boolean>>({ pinned: true, active: true, before: true, history: false });

  function toggleFold(section: string) {
    setFold(previous => ({ ...previous, [section]: !previous[section] }));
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
  }, []);

  function more(section: string) {
    setLimits(previous => ({ ...previous, [section]: (previous[section] || SECTION_PAGE_SIZE) + SECTION_PAGE_SIZE }));
  }
  // 딥링크 등으로 제한 밖 방이 선택되면 해당 섹션을 펼쳐 선택을 보이게 한다.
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
    <div className="chat-search"><ChatIcon name="search" />
      <input ref={searchRef} type="search" role="searchbox" aria-label="채팅 검색" aria-keyshortcuts="Control+k Meta+k" placeholder="채팅 검색" autoComplete="off" value={query} onChange={event => { queryRef.current = event.target.value; setQuery(event.target.value); }} />
    </div>
    {pinError ? <p className="workspace-list-error" role="alert">{pinError}</p> : null}
    {total ? <>
      <RoomSection title={PINNED_TITLE} items={sections.pinned} currentId={currentId} limit={limits.pinned} open={fold.pinned || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("pinned")} onMore={() => more("pinned")} />
      <RoomSection title={SECTION_TITLES.active} items={sections.active} currentId={currentId} limit={limits.active} open={fold.active || searching} pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("active")} onMore={() => more("active")} />
      <RoomSection title={SECTION_TITLES.before} items={sections.before} currentId={currentId} limit={limits.before} open={fold.before || searching} separator pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("before")} onMore={() => more("before")} />
      <RoomSection title={SECTION_TITLES.history} items={sections.history} currentId={currentId} limit={limits.history} open={fold.history || searching} emptyText={searching ? undefined : "종료된 협업이 없습니다."} separator history pinnedIds={pinnedIds} onOpen={open} onTogglePin={togglePin} onToggle={() => toggleFold("history")} onMore={() => more("history")} />
    </> : <p className="workspace-list-empty">{searching ? "검색 결과가 없습니다." : "아직 협업이 없습니다."}</p>}
  </section>;
}

const OVERVIEW_PAGE_SIZE = 10;

function OverviewCard({ item, pinned, onOpen, onTogglePin }: { item: RoomItem; pinned: boolean; onOpen: (id: string) => void; onTogglePin: (id: string) => void }) {
  return <div className="chat-overview-card">
    <button type="button" className="chat-overview-card-main" onClick={() => onOpen(item.id)} aria-label={`${item.subtitle} · ${item.title} 대화 열기`}>
      <span className="chat-overview-card-top"><IdentityAvatar src={item.image} name={item.title} company={item.company} /><strong>{item.subtitle}</strong></span>
      <span className="chat-overview-card-partner"><span>{item.title}{item.offer?.source === "CREATOR_PITCHED" ? " · 역제안" : ""}</span><time className="chat-overview-card-time" dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time></span>
      <span className="chat-overview-card-meta"><span className="chat-overview-stage">{item.stage}</span>{item.dDayLabel ? <span className={`workspace-dday${item.dDayUrgent ? " urgent" : ""}`}>{item.dDayLabel}</span> : null}{item.unread ? <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>읽지 않음 {item.unread > 99 ? "99+" : item.unread}</b> : null}</span>
      {item.mine && item.action.label ? <span className="chat-overview-action">내 할 일 · {item.action.label}</span> : <span className="chat-overview-preview">{item.lastText === item.stage ? "대화 내용을 확인해 주세요" : item.lastText}</span>}
    </button>
    <button type="button" className="chat-pin" aria-pressed={pinned} aria-label={pinned ? `고정 해제: ${item.subtitle}` : `고정하기: ${item.subtitle}`} onClick={() => onTogglePin(item.id)}><PinIcon /></button>
  </div>;
}

function ChatOverview({ workspace, hidden, onOpenThread, onNew, onProfile, onDiscover, onMarket, side }: { workspace: ChatWorkspace; hidden: boolean; onOpenThread: (id: string) => void; onNew?: () => void; onProfile: () => void; onDiscover?: () => void; onMarket?: () => void; side: Side }) {
  const { items, pinnedIds, pinError, togglePin } = workspace;
  const [query, setQuery] = useState("");
  const [mineOnly, setMineOnly] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [mobileSection, setMobileSection] = useState<ChatSectionKey>("active");
  const [limits, setLimits] = useState<Record<ChatSectionKey, number>>({ active: OVERVIEW_PAGE_SIZE, before: OVERVIEW_PAGE_SIZE, history: OVERVIEW_PAGE_SIZE });
  const pinnedSet = useMemo(() => new Set(pinnedIds), [pinnedIds]);
  const filtered = useMemo(() => items.filter(item => (!query.trim() || matchesQuery(item, query.trim().toLowerCase())) && (!mineOnly || item.mine) && (!unreadOnly || item.unread > 0)), [items, query, mineOnly, unreadOnly]);
  const sorted = useMemo(() => [...filtered].sort((a, b) => Number(pinnedSet.has(b.id)) - Number(pinnedSet.has(a.id)) || byRecent(a, b)), [filtered, pinnedSet]);
  const sections = useMemo(() => Object.fromEntries(BOARD_SECTIONS.map(key => [key, sorted.filter(item => item.section === key)])) as Record<ChatSectionKey, RoomItem[]>, [sorted]);
  const emptyActions = side === "business" ? <>{onDiscover ? <button className="button primary" onClick={onDiscover}>인플루언서 탐색하기</button> : null}{onNew ? <button className="button quiet" onClick={onNew}>새 의뢰 작성</button> : null}</> : <>{onMarket ? <button className="button primary" onClick={onMarket}>캠페인 탐색하기</button> : null}<button className="button quiet" onClick={onProfile}>협업 조건 등록하기</button></>;
  function more(key: ChatSectionKey) { setLimits(previous => ({ ...previous, [key]: previous[key] + OVERVIEW_PAGE_SIZE })); }
  return <section className="chat-overview" aria-label="협업 현황" hidden={hidden}>
    <SectionHeader title="협업 현황" />
    <div className="chat-overview-toolbar">
      <div className="chat-overview-tools"><label className="chat-overview-search"><ChatIcon name="search" /><input type="search" aria-label="협업 현황 검색" placeholder="의뢰명·대화 상대 검색" value={query} onChange={event => setQuery(event.target.value)} /></label><button type="button" className="chat-overview-filter" aria-pressed={mineOnly} onClick={() => setMineOnly(value => !value)}>내 할 일</button><button type="button" className="chat-overview-filter" aria-pressed={unreadOnly} onClick={() => setUnreadOnly(value => !value)}>읽지 않음</button></div>
    </div>
    {pinError ? <p role="alert" className="workspace-list-error">{pinError}</p> : null}
    {!items.length ? <div className="chat-overview-empty"><EmptyState title="아직 시작된 대화가 없어요" description={side === "business" ? "인플루언서를 찾아 제안하거나 포투런에 의뢰하면 여기서 현황을 볼 수 있습니다." : "캠페인에 지원하거나 제안을 받으면 여기서 현황을 볼 수 있습니다."} actions={emptyActions} /></div> : <>
      <div className="chat-overview-mobile-stages" role="tablist" aria-label="대화 단계">{BOARD_SECTIONS.map(key => <button type="button" role="tab" key={key} id={`board-stage-${key}`} aria-controls={`board-section-${key}`} tabIndex={mobileSection === key ? 0 : -1} aria-selected={mobileSection === key} onClick={() => setMobileSection(key)} onKeyDown={event => { if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return; event.preventDefault(); const index = BOARD_SECTIONS.indexOf(key); const next = event.key === "Home" ? 0 : event.key === "End" ? BOARD_SECTIONS.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + BOARD_SECTIONS.length) % BOARD_SECTIONS.length; setMobileSection(BOARD_SECTIONS[next]); document.getElementById(`board-stage-${BOARD_SECTIONS[next]}`)?.focus(); }}>{SECTION_TITLES[key]} <span>{sections[key].length}</span></button>)}</div>
      <div className="chat-overview-board">{BOARD_SECTIONS.map(key => <section key={key} id={`board-section-${key}`} className={`chat-overview-column${mobileSection === key ? " mobile-selected" : ""}`} aria-label={SECTION_TITLES[key]}><h2>{SECTION_TITLES[key]} <span>{sections[key].length}</span></h2><div className="chat-overview-column-body">{sections[key].length ? sections[key].slice(0, limits[key]).map(item => <OverviewCard key={item.id} item={item} pinned={pinnedSet.has(item.id)} onOpen={onOpenThread} onTogglePin={togglePin} />) : <p className="chat-overview-no-results">{filtered.length ? "이 단계의 대화가 없습니다." : "표시할 대화가 없습니다."}</p>}</div>{sections[key].length > limits[key] ? <button type="button" className="chat-overview-more" onClick={() => more(key)}>더 보기 ({sections[key].length - limits[key]}개 남음)</button> : null}</section>)}</div>
    </>}
  </section>;
}

/** 메인 영역의 채팅방: URL ?thread가 없으면 현황 보드를 보여준다. */
export function ChatMain({ side, workspace, channels = [], csrf, onChanged, onOpenThread, onNew, onProfile, onDiscover, onMarket, onOpenRequest }: { side: Side; workspace: ChatWorkspace; channels?: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onNew?: () => void; onProfile: () => void; onDiscover?: () => void; onMarket?: () => void; onOpenRequest?: (id: string, action?: boolean) => void }) {
  const threadId = useThreadId();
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
    return () => { window.removeEventListener("popstate", normalize); window.removeEventListener(THREAD_EVENT, normalize); };
  }, []);
  const [error, setError] = useState("");
  const [cleared, setCleared] = useState("");
  const [detail, setDetail] = useState<Offer | null>(null);
  const [contextOpen, setContextOpen] = useState(false);
  const [contextTab, setContextTab] = useState("summary");
  const roomActions = useRef<CollabRoomActions>(null);
  const [readyThread, setReadyThread] = useState("");
  const mainRef = useRef<HTMLDivElement>(null);
  const overviewScroll = useRef(0);
  const workspaceRef = useRef<HTMLElement>(null);
  // 본문·첨부·재시도 키는 브라우저 영구 저장소에 남기지 않는다.
  const drafts = useRef<Record<string, RoomDraft>>({});
  useLayoutEffect(() => {
    const update = () => {
      const node = workspaceRef.current;
      if (!node) return;
      const viewport = window.visualViewport;
      const bottom = viewport ? viewport.height + viewport.offsetTop : window.innerHeight;
      node.style.setProperty("--chat-available-height", Math.max(0, bottom - node.getBoundingClientRect().top) + "px");
    };
    update();
    const frame = requestAnimationFrame(update);
    window.addEventListener("resize", update);
    window.visualViewport?.addEventListener("resize", update);
    window.visualViewport?.addEventListener("scroll", update);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("resize", update); window.visualViewport?.removeEventListener("resize", update); window.visualViewport?.removeEventListener("scroll", update); };
  }, [threadId]);
  const { items } = workspace;
  const current = items.find(item => item.id === threadId) || null;
  let draftTarget: DiscoveryTarget | undefined;
  if (threadId.startsWith("draft:")) {
    try {
      const candidate = JSON.parse(decodeURIComponent(threadId.slice(6))) as DiscoveryTarget;
      if (candidate && typeof candidate.channel_id === "string" && /^[a-f0-9-]{36}$/i.test(candidate.channel_id)) draftTarget = { channel_id: candidate.channel_id, campaign_id: candidate.campaign_id, company_id: candidate.company_id, ppl_type: candidate.ppl_type };
    } catch { /* 잘못된 초안 주소는 일반 없는 대화 처리로 이어진다. */ }
  }
  const inquiryId = /^inquiry:[a-f0-9-]{36}$/i.test(threadId) ? threadId.slice(8) : undefined;

  useLayoutEffect(() => {
    if (!threadId && mainRef.current) mainRef.current.scrollTop = overviewScroll.current;
  }, [threadId]);

  // 스레드가 바뀌면 방별 UI 상태를 초기화한다.
  useEffect(() => { setError(""); setDetail(null); setContextOpen(false); setContextTab("summary"); }, [threadId]);
  // 존재하지 않거나 권한 없는 값이면 목록으로 돌리고 안내한다. replace 정규화라 알리지 않는다.
  useEffect(() => {
    if (!threadId || current || draftTarget || inquiryId || threadId === cleared) return;
    setCleared(threadId);
    setError("대화를 찾을 수 없습니다. 목록에서 다시 선택해 주세요.");
    const url = new URL(window.location.href);
    url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }, [threadId, current, cleared, !!draftTarget, inquiryId]);
  function showOverview() { guardNavigation(showOverviewUnchecked); }
  function showOverviewUnchecked() {
    setContextOpen(false);
    const url = new URL(window.location.href); url.searchParams.delete("thread"); url.searchParams.delete("chatView");
    window.history.replaceState(null, "", url);
    notifyThreadChange();
  }
  function openContext(tab = "summary") { guardNavigation(() => openContextUnchecked(tab)); }
  function openContextUnchecked(tab: string) {
    roomActions.current?.closeDetails();
    setContextTab(tab);
    setContextOpen(true);
  }
  if (draftTarget || inquiryId) return <section ref={workspaceRef} className="collaboration-workspace chat-main ph-no-capture" aria-label="채팅"><div ref={mainRef} className="workspace-main"><InquiryChat key={threadId} side={side} csrf={csrf} target={draftTarget} inquiryId={inquiryId} channels={channels} campaigns={workspace.campaigns} onChanged={onChanged} onOpenThread={onOpenThread} draft={drafts.current[threadId]} onDraft={draft => { drafts.current[threadId] = draft; }} onBack={() => { if (window.history.state?.discoveryOrigin) window.history.back(); else showOverview(); }} /></div></section>;
  return <section ref={workspaceRef} className={`collaboration-workspace chat-main ph-no-capture${current ? "" : " overview-mode"}`} aria-label="채팅">
    <div ref={mainRef} className="workspace-main" onScroll={event => { if (!threadId) overviewScroll.current = event.currentTarget.scrollTop; }}>{error ? <div role="alert" className="notice">{error}</div> : null}{current ? <>
      <div className="chat-main-header">
        <button type="button" className="button quiet chat-overview-return" onClick={() => window.history.state?.discoveryOrigin ? window.history.back() : showOverview()} aria-label={window.history.state?.discoveryOrigin ? "탐색으로 돌아가기" : "협업 현황으로"}><ChatIcon name="back" /><span>{window.history.state?.discoveryOrigin ? "탐색으로" : "협업 현황"}</span></button>
        {current.offer ? <OfferRoomHeader offer={current.offer} side={side} stage={current.stage} contextOpen={contextOpen} onToggleContext={() => guardNavigation(() => contextOpen ? setContextOpen(false) : openContext())} /> : current.campaign ? <div className="workspace-room-header"><span className="workspace-room-avatar" aria-hidden="true">포</span><span className="workspace-room-identity"><strong>포투런 상담</strong><small>{current.campaign.title || current.campaign.brand} · {current.campaign.status_label}</small></span>{onOpenRequest ? <button type="button" className="button quiet" onClick={() => onOpenRequest(current.campaign!.id)}>의뢰 보기</button> : null}</div> : null}
        <ChatMenu key={current.id} ready={readyThread === current.offer?.id} onManage={current.offer ? () => guardNavigation(() => { setContextOpen(false); roomActions.current?.openAction("manage"); }) : undefined} onHistory={current.offer ? () => guardNavigation(() => { setContextOpen(false); roomActions.current?.openAction("overview"); }) : undefined} />
      </div>
      <NextActionCard action={current.action} side={side} disabled={!!current.offer && readyThread !== current.offer.id} onOpen={() => {
        if (current.campaign) { onOpenRequest?.(current.campaign.id, true); return; }
        if (readyThread !== current.offer?.id) return;
        if (roomActions.current?.openAction(current.action.key)) return;
        if (["share_brief", "acknowledge_brief", "submit_work", "submit_plan", "submit_draft", "review", "report_live", "verify_live", "report_settlement", "confirm_settlement"].includes(current.action.key)) return;
        openContext(current.action.key === "approve_schedule" ? "schedule" : "terms");
      }} />
      {current.campaign ? <div className="workspace-offer-room"><ConsultationRoom key={current.campaign.id} campaign={current.campaign} csrf={csrf} onChanged={onChanged} onError={setError} embedded draft={drafts.current[current.id]} onDraft={draft => { drafts.current[current.id] = draft; }} /></div> : current.offer ? <div className="workspace-offer-room"><CollabRoom onReady={setReadyThread} actionRef={roomActions} key={current.offer.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged}
        draft={drafts.current[current.id]} onDraft={draft => { drafts.current[current.id] = draft; }}
        onCloseContext={() => setContextOpen(false)}
        contextPanel={contextOpen ? { title: "협업 정보", content: <>{error ? <div role="alert" className="notice">{error}</div> : null}<OfferContextPanel key={current.id + contextTab} item={current} side={side} csrf={csrf} onChanged={onChanged} setError={setError} initialTab={contextTab} onDetail={() => setDetail(current.offer || null)} /></> } : undefined}
        intro={current.offer.status !== "CONFIRMED" ? <section className="chat-offer-summary">
          <span className="chat-card-kind">{current.offer.source_label} · {current.offer.status_label}</span>
          <SectionHeader title={current.offer.campaign.title || current.title} />
          <p className="chat-offer-facts">{feeRangeLabel(current.offer.proposed_fee_min, current.offer.proposed_fee_max) || "보수 협의"}{current.offer.campaign.desired_ppl_type_label ? ` · ${current.offer.campaign.desired_ppl_type_label}` : ""}</p>
          <button type="button" className="button quiet" onClick={event => { event.currentTarget.focus({ preventScroll: true }); openContext("terms"); }}>제안·조건 보기</button>
        </section> : undefined}
      /></div> : null}
    </> : null}<ChatOverview workspace={workspace} hidden={!!current} onOpenThread={onOpenThread} onNew={onNew} onProfile={onProfile} onDiscover={onDiscover} onMarket={onMarket} side={side} /></div>
    {detail ? <Modal title={side === "business" ? "제안 요약" : "캠페인 공고"} onClose={() => setDetail(null)}><OfferDetailBody offer={detail} side={side} /></Modal> : null}
  </section>;
}
