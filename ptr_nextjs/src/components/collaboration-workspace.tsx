"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { timestamp } from "@/lib/creator-api";
import { matchingApi, type Campaign, type Consultation, type NextAction, type Offer, type RoomMessage, type SchedulePlan } from "@/lib/matching-api";
import { validateScheduleInput } from "@/lib/safety";
import { offerStage, timeAgo, type StageTone } from "@/lib/thread-format";
import { CollabRoom } from "./collab-room";
import { OfferCard } from "./matching-shared";
import { Badge } from "./ui";
import { THREAD_EVENT, useIsomorphicLayoutEffect } from "./use-url-tab";

type Side = "business" | "creator";
type RoomItem = { id: string; kind: "campaign" | "offer"; title: string; subtitle: string; status: string; stage: string; stageTone: StageTone; lastText: string; lastAt: string | null; unread: number; action: NextAction; campaign?: Campaign; offer?: Offer };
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

function buildItems(side: Side, campaigns: Campaign[], offers: Offer[]): RoomItem[] {
  const requests: RoomItem[] = side === "business" ? campaigns.map(campaign => ({
    id: `campaign:${campaign.id}`, kind: "campaign", campaign,
    title: campaign.title || campaign.brand || "작성 중인 의뢰", subtitle: campaign.mode === "DIRECT" ? "직접 거래" : "포투런 상담",
    status: campaign.status, stage: campaign.status_label, stageTone: "neutral",
    lastText: campaign.consultation?.last_text || campaign.public_note || campaign.status_label,
    lastAt: campaign.consultation?.last_at || campaign.created_at, unread: campaign.consultation?.unread || 0,
    action: campaign.next_action,
  })) : [];
  const proposals: RoomItem[] = offers.map(offer => {
    const stage = offerStage(offer.status);
    return {
      id: `offer:${offer.id}`, kind: "offer", offer,
      title: side === "business" ? offer.channel_title : offer.campaign.brand,
      subtitle: offer.campaign.title || offer.campaign.brand,
      status: offer.status, stage: stage?.label || offer.status_label, stageTone: stage?.tone || "neutral",
      lastText: offer.room?.last_text || offer.operator_note || offer.status_label,
      lastAt: offer.room?.last_at || offer.updated_at, unread: offer.room?.unread || 0,
      action: offer.next_action,
    };
  });
  return [...requests, ...proposals];
}

function isHistory(item: RoomItem) {
  const expiredOffer = item.kind === "offer" &&
    ["APPLIED", "SENT", "COUNTER", "INTERESTED"].includes(item.status) &&
    new Date(item.offer?.expires_at || 0).getTime() <= Date.now();
  return ["CLOSED", "COMPLETED"].includes(item.campaign?.status || item.offer?.campaign.status || "") ||
    ["DECLINED", "EXPIRED", "WITHDRAWN"].includes(item.status) || expiredOffer;
}

function isMine(item: RoomItem, side: Side) {
  return !isHistory(item) && item.action.actor === side;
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
    if (invalid) { onError(invalid); return; }
    if ((pending || effective) && !note.trim()) { onError("일정 변경 사유를 입력해 주세요."); return; }
    if (note.trim().length > 300) { onError("변경 사유는 300자 이하로 입력해 주세요."); return; }
    setBusy(true); onError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/propose/`, csrf, { ...dates, note: note.trim() });
      setDates({}); setNote(""); setProposing(false);
      await onChanged();
    } catch (error) { onError((error as Error).message); }
    finally { setBusy(false); }
  }
  return <section className="workspace-context-section">
    <h3>일정</h3>
    {pending ? <div className="schedule-proposal"><strong>일정안 v{pending.version} · 양측 확인 대기</strong>{pending.note ? <p>{pending.note}</p> : null}<ScheduleRows plan={pending} />
      {pending.mine_approved ? <p className="small-muted">확인 완료 · 상대방 확인을 기다립니다.</p> : <button className="button primary" disabled={busy || closed} onClick={() => void approve()}>일정안 확인</button>}
    </div> : null}
    {effective ? <details open={!pending}><summary>확정된 일정 v{effective.version}</summary><ScheduleRows plan={effective} /></details> : !pending ? <p className="small-muted">{offer.campaign.mode === "DIRECT" ? "단계별 기한을 제안하면 양쪽이 확인합니다." : "포투런이 단계별 기한을 제안하면 양쪽이 확인합니다."}</p> : null}
    {canPropose ? (proposing ? <form className="matching-form schedule-form" onSubmit={propose}>
      <h4>새 일정안 제안</h4>
      {SCHEDULE_ROWS.map(row => <label key={row.key}>{row.label}<input type="datetime-local" value={dates[row.key] || ""} onChange={e => setDates(previous => ({ ...previous, [row.key]: e.target.value }))} /></label>)}
      <label className="full-width">변경 사유{(pending || effective) ? " (필수)" : " (선택)"}<input required={Boolean(pending || effective)} maxLength={300} value={note} onChange={e => setNote(e.target.value)} placeholder="일정을 조정하는 이유" /></label>
      <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>일정안 제안</button><button className="button quiet" type="button" disabled={busy} onClick={() => setProposing(false)}>취소</button></div>
    </form> : <button className="button quiet" disabled={busy} onClick={() => setProposing(true)}>새 일정안 제안</button>) : null}
  </section>;
}

function ScheduleRows({ plan }: { plan: SchedulePlan }) {
  return <dl className="schedule-rows">{SCHEDULE_ROWS.filter(row => plan[row.key]).map(row => <div key={row.key}><dt>{row.label}</dt><dd>{dateLabel(plan[row.key] as string)}</dd></div>)}</dl>;
}

function ConsultationRoom({ campaign, csrf, onChanged, onError }: { campaign: Campaign; csrf: string; onChanged: () => Promise<void>; onError: (value: string) => void }) {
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

  return <div className="consultation-room">
    <div className="workspace-room-heading"><span>포투런 상담방</span><h2>{campaign.title || campaign.brand}</h2><p>광고 의뢰의 조건과 진행 안내를 이곳에서 확인하세요.</p></div>
    <div className="workspace-conversation" ref={scrollRef}>
      {room?.has_more ? <button className="button quiet" onClick={() => void load(room.messages[0]?.id)}>이전 메시지 더 보기</button> : null}
      <div className="consultation-intro"><strong>광고 의뢰 접수</strong><p>{campaign.brand} · {campaign.format} · {campaign.schedule}</p><span>{campaign.public_note || campaign.status_label}</span></div>
      {room?.messages.map((item: RoomMessage) => <div className={`room-bubble${item.mine ? " mine" : ""}`} key={item.id}>{!item.mine ? <small className="room-side">포투런</small> : null}<p>{item.text}</p><small className="room-time">{timestamp(item.created_at)}</small></div>)}
    </div>
    {room?.open ? <form className="room-composer" onSubmit={send}><textarea aria-label="상담 메시지 입력" maxLength={3000} rows={2} placeholder="포투런에 문의하거나 조건을 알려주세요" value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button type="submit" className="button primary" disabled={busy || !text.trim()}>보내기</button></form> : <p className="small-muted">상담이 종료되었습니다. 기록을 확인할 수 있습니다.</p>}
  </div>;
}

function DirectCampaignPanel({ campaign, offers }: { campaign: Campaign; offers: Offer[] }) {
  const related = offers.filter(offer => offer.campaign.id === campaign.id);
  const applied = related.filter(offer => offer.status === "APPLIED").length;
  const proposed = related.filter(offer => offer.status === "SENT" && offer.source === "BUSINESS_SOURCED").length;
  const talking = related.filter(offer => ["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status)).length;
  return <div className="consultation-room">
    <div className="workspace-room-heading"><span>직접 거래</span><h2>{campaign.title || campaign.brand}</h2><p>크리에이터와 직접 협의하는 캠페인입니다.</p></div>
    <div className="workspace-conversation">
      <div className="consultation-intro"><strong>캠페인 현황</strong><p>{campaign.brand} · {campaign.format} · {campaign.schedule}</p><span>{campaign.published_at ? "크리에이터에게 공개 중" : "비공개"} · 검토 대기 지원 {applied}건 · 응답 대기 제안 {proposed}건 · 협의 중 {talking}건</span></div>
      <p className="small-muted">지원 내용은 채팅 목록의 제안 카드에서 검토하고, 관심 있는 후보와 채팅방에서 협의하세요. 공개 상태는 현황에서 변경할 수 있습니다.</p>
    </div>
  </div>;
}

export function CollaborationWorkspace({ side, campaigns = [], offers, csrf, onChanged, onNew, onEdit, onClose, onPublish, onProfile, onDiscover, onMarket }: { side: Side; campaigns?: Campaign[]; offers: Offer[]; csrf: string; onChanged: () => Promise<void>; onNew?: () => void; onEdit?: (campaign: Campaign) => void; onClose?: (campaign: Campaign) => void; onPublish?: (campaign: Campaign, publish: boolean) => void; onProfile: () => void; onDiscover?: () => void; onMarket?: () => void }) {
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [mobileDetail, setMobileDetail] = useState(false);
  const reloadRef = useRef(onChanged);
  useEffect(() => { reloadRef.current = onChanged; }, [onChanged]);
  useEffect(() => {
    const timer = setInterval(() => { if (document.visibilityState === "visible") void reloadRef.current().catch(() => {}); }, 15000);
    return () => clearInterval(timer);
  }, []);
  const items = useMemo(() => buildItems(side, campaigns, offers), [side, campaigns, offers]);
  const active = useMemo(() => items.filter(item => !isHistory(item)).sort((a, b) => Number(isMine(b, side)) - Number(isMine(a, side)) || new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime()), [items, side]);
  const history = useMemo(() => items.filter(isHistory).sort((a, b) => new Date(b.lastAt || 0).getTime() - new Date(a.lastAt || 0).getTime()), [items]);
  const visible = filter === "needs" ? active.filter(item => isMine(item, side)) : filter === "active" ? active : filter === "history" ? history : [...active, ...history];
  // 필터로 현재 항목이 숨겨져도 목록과 상세가 서로 다른 협업을 가리키지 않도록 한다.
  const current = visible.find(item => item.id === selected) || visible[0] || null;
  const currentId = current?.id || "";
  const filterHasNoItems = items.length > 0 && visible.length === 0;

  useIsomorphicLayoutEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("thread") || "";
    if (items.some(item => item.id === fromUrl)) { setSelected(fromUrl); setMobileDetail(true); }
    else if (!selected || !items.some(item => item.id === selected)) setSelected(active[0]?.id || history[0]?.id || "");
  }, [items, active, history, selected]);
  useEffect(() => {
    const handle = () => {
      const fromUrl = new URLSearchParams(window.location.search).get("thread") || "";
      if (items.some(item => item.id === fromUrl)) { setSelected(fromUrl); setMobileDetail(true); }
      else setMobileDetail(false);
    };
    window.addEventListener("popstate", handle);
    window.addEventListener(THREAD_EVENT, handle);
    return () => { window.removeEventListener("popstate", handle); window.removeEventListener(THREAD_EVENT, handle); };
  }, [items]);
  function open(item: RoomItem) {
    setSelected(item.id); setMobileDetail(true); setError("");
    const url = new URL(window.location.href); url.searchParams.set("thread", item.id);
    window.history.pushState(null, "", url);
  }
  function back() {
    setMobileDetail(false);
    const url = new URL(window.location.href); url.searchParams.delete("thread");
    window.history.replaceState(null, "", url);
  }
  return <section className={`collaboration-workspace${mobileDetail ? " mobile-detail" : ""}`} aria-label="채팅">
    <aside className="workspace-list"><div className="workspace-list-header"><h2>채팅</h2>{side === "business" && onNew ? <button className="button primary" onClick={onNew}>+ 새 의뢰</button> : null}</div>
      <div className="workspace-filters" role="group" aria-label="채팅 목록 필터">{[["all", "전체"], ["needs", "응답 필요"], ["active", "진행 중"], ["history", "완료·종료"]].map(([key, label]) => <button key={key} type="button" className={filter === key ? "active" : ""} aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}{key === "needs" ? ` ${active.filter(item => isMine(item, side)).length}` : ""}</button>)}</div>
      <div className="workspace-room-list">{visible.length ? visible.map(item => <button className={`workspace-room-item${currentId === item.id ? " selected" : ""}`} key={item.id} onClick={() => open(item)}><span className="workspace-room-icon">{item.kind === "campaign" ? "P" : item.title.charAt(0)}</span><span className="workspace-room-copy"><span className="workspace-room-top"><strong>{item.title}</strong><time dateTime={item.lastAt || undefined}>{timeAgo(item.lastAt)}</time></span><small><Badge tone={item.stageTone}>{item.stage}</Badge>{item.subtitle}</small><span>{item.lastText}</span>{isMine(item, side) ? <em>내 행동: {item.action.label}</em> : null}</span>{item.unread ? <b aria-label={`읽지 않은 메시지 ${item.unread}개`}>{item.unread > 9 ? "9+" : item.unread}</b> : null}</button>) : <p className="workspace-list-empty">표시할 협업이 없습니다.</p>}</div>
    </aside>
    <div className="workspace-main">{current ? <><div className="workspace-mobile-back"><button className="button quiet" onClick={back}>← 채팅 목록</button></div>
      {error ? <div role="alert" className="notice">{error}</div> : null}
      <NextActionCard action={current.action} side={side} />
      {current.offer?.schedule_pending ? <details className="workspace-main-schedule"><summary>일정안 v{current.offer.schedule_pending.version} 확인</summary><SchedulePanel key={current.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} /></details> : null}
      {current.kind === "campaign" && current.campaign ? current.campaign.status === "DRAFT" ? <div className="workspace-empty-detail"><h2>{current.title}</h2><p>{current.campaign.mode === "DIRECT" ? "의뢰를 접수하면 크리에이터에게 바로 공개됩니다." : "의뢰 내용을 작성하면 포투런 상담방이 열립니다."}</p><button className="button primary" onClick={() => onEdit?.(current.campaign!)}>의뢰서 이어쓰기</button></div> : current.campaign.mode === "DIRECT" ? <DirectCampaignPanel campaign={current.campaign} offers={offers} /> : <ConsultationRoom key={current.id} campaign={current.campaign} csrf={csrf} onChanged={onChanged} onError={setError} /> : null}
      {current.kind === "offer" && current.offer ? ["INTERESTED", "SELECTED", "CONFIRMED"].includes(current.offer.status) ? <div className="workspace-offer-room"><div className="workspace-room-heading"><span>{current.subtitle}</span><h2>{current.title}</h2></div><CollabRoom key={current.offer.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} /></div> : <div className="workspace-offer-intro"><h2>{current.title}</h2><p>{current.offer.status === "APPLIED" ? side === "business" ? "지원 내용을 확인하고 협의할 후보를 선택하세요." : "기업이 지원을 검토하고 있습니다. 검토 전에는 지원을 수정하거나 철회할 수 있습니다." : side === "business" && current.offer.status === "SENT" && current.offer.source === "BUSINESS_SOURCED" ? "크리에이터의 응답을 기다리고 있습니다. 응답 전에는 제안을 철회할 수 있습니다." : side === "creator" && current.offer.status === "SENT" && current.offer.source === "BUSINESS_SOURCED" ? "기업이 직접 보낸 제안입니다. 조건을 확인하고 응답하세요." : "제안 내용과 진행 기록을 확인하세요."}</p><OfferCard key={current.id} offer={current.offer} side={side} csrf={csrf} reload={onChanged} setError={setError} showRoom={false} /></div> : null}
    </> : <div className="workspace-empty-detail"><h2>{filterHasNoItems ? "이 필터에 해당하는 협업이 없습니다" : "아직 시작된 대화가 없어요"}</h2><p>{filterHasNoItems ? "전체 협업을 선택하면 다른 상태의 협업도 확인할 수 있습니다." : side === "business" ? "조건에 맞는 크리에이터를 찾아 제안하면 여기서 대화가 시작됩니다." : "공개 캠페인을 둘러보고 지원하면 여기서 대화가 시작됩니다."}</p>{filterHasNoItems ? <button className="button quiet" onClick={() => setFilter("all")}>전체 협업 보기</button> : side === "business" ? <div className="empty-actions">{onDiscover ? <button className="button primary" onClick={onDiscover}>크리에이터 섭외하기</button> : null}{onNew ? <button className={onDiscover ? "button quiet" : "button primary"} onClick={onNew}>의뢰 작성하기</button> : null}</div> : <div className="empty-actions">{onMarket ? <button className="button primary" onClick={onMarket}>캠페인 둘러보기</button> : null}<button className={onMarket ? "button quiet" : "button primary"} onClick={onProfile}>협업 조건 등록하기</button></div>}</div>}</div>
    {current ? <aside className="workspace-context"><div className="workspace-context-top"><h2>현황</h2><Badge tone={isHistory(current) ? "neutral" : "info"}>{current.kind === "campaign" ? current.campaign?.status_label : current.offer?.status_label}</Badge></div>
      <NextActionCard action={current.action} side={side} />
      {current.kind === "offer" && current.offer ? <><SchedulePanel key={current.id} offer={current.offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} />{["INTERESTED", "SELECTED", "CONFIRMED"].includes(current.offer.status) ? <div className="workspace-context-section"><h3>제안·확정 조건</h3><OfferCard key={current.id} offer={current.offer} side={side} csrf={csrf} reload={onChanged} setError={setError} showRoom={false} /></div> : null}</> : null}
      {current.kind === "campaign" && current.campaign ? <div className="workspace-context-section"><h3>의뢰 요약</h3><dl className="schedule-rows"><div><dt>브랜드</dt><dd>{current.campaign.brand}</dd></div><div><dt>콘텐츠</dt><dd>{current.campaign.format || "협의 중"}</dd></div><div><dt>희망 일정</dt><dd>{current.campaign.schedule || "협의 중"}</dd></div><div><dt>공개 상태</dt><dd>{current.campaign.mode === "DIRECT" ? (current.campaign.published_at ? "크리에이터 공개 중" : "비공개") : "운영 중재"}</dd></div></dl>{current.campaign.public_note ? <p>{current.campaign.public_note}</p> : null}{onPublish && current.campaign.mode === "DIRECT" && !["DRAFT", "NEEDS_INFO", "AGREED", "CLOSED", "COMPLETED"].includes(current.campaign.status) ? <button className="button quiet" onClick={() => onPublish(current.campaign!, !current.campaign!.published_at)}>{current.campaign.published_at ? "비공개로 전환" : "캠페인 공개"}</button> : null}{onClose && !["AGREED", "CLOSED", "COMPLETED"].includes(current.campaign.status) ? <button className="button danger" onClick={() => onClose(current.campaign!)}>의뢰 종료</button> : null}</div> : null}
    </aside> : null}
  </section>;
}
