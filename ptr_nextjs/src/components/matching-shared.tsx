"use client";

import { useEffect, useRef, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { countryLabel } from "@/lib/creator-labels";
import { matchingApi, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { creatorReputationLabel, validateTermsInput } from "@/lib/safety";
import { CollabRoom } from "./collab-room";
import { Badge } from "./ui";

const OFFER_TONES: Record<string, "neutral" | "success" | "warn" | "info"> = { APPLIED: "info", SENT: "warn", COUNTER: "warn", INTERESTED: "info", SELECTED: "info", CONFIRMED: "success", DECLINED: "neutral", WITHDRAWN: "neutral", EXPIRED: "neutral" };
const EXPIRING_STATUSES = ["APPLIED", "SENT", "COUNTER", "INTERESTED"];

export function NotificationBell({ items, busy, open, onOpenChange, onRead, onOpen }: { items: MatchingNotification[]; busy: boolean; open: boolean; onOpenChange: (open: boolean) => void; onRead: (id: number) => Promise<void>; onOpen: (item: MatchingNotification) => void }) {
  const wrap = useRef<HTMLDivElement>(null);
  const unread = items.filter(item => !item.read_at).length;
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) { if (!wrap.current?.contains(event.target as Node)) onOpenChange(false); }
    function onKeyDown(event: KeyboardEvent) { if (event.key === "Escape") onOpenChange(false); }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("pointerdown", onPointerDown); document.removeEventListener("keydown", onKeyDown); };
  }, [open, onOpenChange]);
  return <div className="bell-wrap" ref={wrap}>
    <button className="bell-button" aria-label={unread ? `알림 · 읽지 않음 ${unread}개` : "알림"} aria-expanded={open} aria-haspopup="true" onClick={() => onOpenChange(!open)}>
      <svg width="19" height="21" viewBox="0 0 19 21" fill="none" aria-hidden="true"><path d="M9.5 1.8a6 6 0 0 0-6 6v3.2L1.8 14.4a1 1 0 0 0 .8 1.6h13.8a1 1 0 0 0 .8-1.6L15.5 11V7.8a6 6 0 0 0-6-6Z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" /><path d="M7.4 18.2a2.2 2.2 0 0 0 4.2 0" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>
      {unread ? <span className="bell-count">{unread > 9 ? "9+" : unread}</span> : null}
    </button>
    {open ? <div className="bell-panel"><NotificationList items={items} busy={busy} onRead={onRead} onOpen={item => { onOpenChange(false); onOpen(item); }} /></div> : null}
  </div>;
}

export function NotificationList({ items, onRead, onOpen, busy }: { items: MatchingNotification[]; onRead: (id: number) => Promise<void>; onOpen?: (item: MatchingNotification) => void; busy: boolean }) {
  return <section className="matching-section"><h2>알림</h2>{items.length ? <div className="card-list">{items.map(item => <article className="matching-card" key={item.id}><div className="card-heading"><p>{item.text}</p>{!item.read_at ? <button className="button quiet" disabled={busy} onClick={() => void onRead(item.id)}>확인</button> : <span className="status-badge">읽음</span>}</div><p className="small-muted">{timestamp(item.created_at)}</p>{item.target && onOpen ? <button className="notification-open" disabled={busy} onClick={() => { void onRead(item.id); onOpen(item); }}>관련 화면으로 이동 →</button> : null}</article>)}</div> : <p className="empty-report">새로운 안내가 도착하면 이곳에서 확인할 수 있습니다.</p>}</section>;
}

function SharedStatistics({ offer }: { offer: Offer }) {
  const summary = offer.reports.summary?.rows[0];
  return <>{summary ? <div className="offer-stats"><span>최근 28일 유효 조회 <strong>{number(summary.engagedViews)}회</strong></span><span>최근 28일 조회 <strong>{number(summary.views)}회</strong></span><p className="small-muted">YouTube 인증 데이터 · 수집 {timestamp(offer.reports.summary.collected_at)} · 향후 광고 성과를 보장하지 않습니다.</p></div> : null}{Object.entries(offer.reports).filter(([key]) => key !== "summary").map(([key, report]) => <details key={key}><summary>{key === "demographics" ? "연령·성별" : "국가별 시청자"} · 공유 승인 데이터</summary><div className="shared-rows">{report.rows.map((row, index) => <p key={index}>{Object.entries(row).map(([field, value]) => `${field === "country" ? "국가" : field === "ageGroup" ? "연령" : field === "gender" ? "성별" : field === "viewerPercentage" ? "시청자 비율" : field === "views" ? "조회수" : field}: ${field === "country" ? countryLabel(String(value)) : field === "gender" ? value === "male" ? "남성" : value === "female" ? "여성" : "기타" : value}`).join(" · ")}</p>)}</div><p className="small-muted">수집 {timestamp(report.collected_at)}</p></details>)}</>;
}

export function OfferCard({ offer, side, csrf, reload, setError, showRoom = true }: { offer: Offer; side: "business" | "creator"; csrf: string; reload: () => Promise<void>; setError: (error: string) => void; showRoom?: boolean }) {
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [manageOpen, setManageOpen] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [terms, setTerms] = useState(offer.final_terms);
  const [fee, setFee] = useState(String(offer.creator_fee || offer.proposed_fee));
  const [idea, setIdea] = useState(offer.idea);
  const [schedule, setSchedule] = useState(offer.available_schedule);
  const [summary, setSummary] = useState(offer.shared_fields.includes("summary"));
  const [audience, setAudience] = useState(offer.shared_fields.includes("audience"));
  const prefix = side === "business" ? "business" : "matching";
  const expiresMs = new Date(offer.expires_at).getTime();
  const expired = expiresMs <= Date.now();
  const daysLeft = Math.ceil((expiresMs - Date.now()) / 86_400_000);
  const active = !["CLOSED", "COMPLETED", "AGREED"].includes(offer.campaign.status);
  const applied = offer.status === "APPLIED";
  const showForm = side === "creator" && !expired && active && (
    ["SENT", "COUNTER"].includes(offer.status) || (["INTERESTED", "APPLIED"].includes(offer.status) && editing)
  );
  const approved = side === "business" ? offer.business_approved_version : offer.creator_approved_version;
  const dateOf = (value: string) => new Date(value).toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric" });

  async function act(action: string, data: Record<string, unknown> = {}) {
    setBusy(true); setError("");
    try { await matchingApi(`${prefix}/offers/${offer.id}/action/`, csrf, { action, ...data }); setEditing(false); setProposing(false); await reload(); }
    catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }
  const sharedFields = [...(summary ? ["summary"] : []), ...(audience ? ["audience"] : [])];

  return <article className="matching-card offer-card">
    <div className="card-heading"><div><p className="eyebrow">{offer.campaign.title}</p><h3>{side === "business" ? offer.channel_title : offer.campaign.brand}{offer.room?.unread ? <span className="unread-badge" aria-label={`읽지 않은 메시지 ${offer.room.unread}개`}>{offer.room.unread > 9 ? "9+" : offer.room.unread}</span> : null}</h3></div><Badge tone={expired && EXPIRING_STATUSES.includes(offer.status) ? "warn" : OFFER_TONES[offer.status] || "neutral"}>{expired && EXPIRING_STATUSES.includes(offer.status) ? "응답 기한 만료" : offer.status_label}</Badge></div>
    {offer.room && offer.status !== "INTERESTED" && (offer.room.open || offer.room.last_text) ? <p className="room-summary-line">{offer.room.progress_label}{offer.room.last_text ? ` · ${offer.room.last_text}` : ""}</p> : null}
    {side === "creator" ? <p className="small-muted">{offer.company_name} · {offer.company_verification}</p> : <p className="small-muted">{applied ? "크리에이터가 직접 지원한 후보입니다." : offer.status === "SENT" && offer.source === "BUSINESS_SOURCED" ? "크리에이터의 응답을 기다리는 직접 제안입니다." : "크리에이터가 참여 의향과 기업 공유를 승인한 후보입니다."}</p>}
    {side === "creator" && offer.campaign.mode === "DIRECT" && offer.status === "INTERESTED" ? <p className="small-muted">기업이 지원을 확인했습니다. 채팅방에서 조건을 직접 협의하세요.</p> : null}
    {side === "creator" && offer.source === "BUSINESS_SOURCED" && offer.status === "SENT" ? <p className="small-muted">기업이 직접 보낸 제안입니다. 조건을 확인하고 참여 의향을 알려주세요.</p> : null}
    <div className="offer-summary"><p>{offer.proposed_fee ? <>제안 보수 <strong>{number(offer.proposed_fee)}원</strong></> : <>지원 접수 <strong>{offer.source_label}</strong></>}{offer.creator_fee ? ` · 크리에이터 희망 ${number(offer.creator_fee)}원` : ""}</p>{EXPIRING_STATUSES.includes(offer.status) ? <p>응답 기한 <strong className={`d-day${expired || daysLeft <= 2 ? " urgent" : ""}`}>{expired ? "만료" : daysLeft <= 0 ? "오늘 마감" : `D-${daysLeft}`}</strong> <span className="small-muted">{dateOf(offer.expires_at)}</span></p> : null}</div>
    <details className="campaign-details"><summary>캠페인 조건 확인</summary><dl className="detail-list">{[["브랜드·제품", offer.campaign.brand], ["목표", offer.campaign.objective], ["목표 시청자", offer.campaign.audience], ["기업 총예산", `${number(offer.campaign.budget_min)}~${number(offer.campaign.budget_max)}원`], ["콘텐츠 형식", offer.campaign.format], ["일정", offer.campaign.schedule], ["산출물·필수 메시지", offer.campaign.deliverables], ["활용 권리", offer.campaign.rights], ["수정 횟수", `${offer.campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>{offer.campaign.product_url ? <a href={offer.campaign.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}</details>
    {offer.operator_note ? <p className="preserve-text">포투런 안내: {offer.operator_note}</p> : null}
    {side === "creator" && offer.source === "BUSINESS_SOURCED" && offer.business_note ? <p className="preserve-text">기업 제안 메시지: {offer.business_note}</p> : null}
    {side === "business" ? <>{offer.status === "SENT" && offer.source === "BUSINESS_SOURCED" ? <p className="preserve-text">제안 메시지: {offer.business_note}</p> : <><p className="preserve-text">{offer.idea}</p><p>가능 일정: {offer.available_schedule}</p></>}{offer.creator_reputation ? <p className="small-muted">{creatorReputationLabel(offer.creator_reputation)}</p> : null}<SharedStatistics offer={offer} />{offer.channel_youtube_id ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(offer.channel_youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 보기 ↗</a> : <p className="small-muted">{offer.campaign.mode === "DIRECT" ? "채널 정보 공유가 중단되었습니다. 크리에이터가 다시 공유하면 표시됩니다." : "채널 정보 공유가 중단되었습니다. 포투런이 진행 여부를 확인합니다."}</p>}{applied && active ? <div className="form-actions"><button className="button primary" disabled={busy || expired} onClick={() => void act("shortlist")}>숏리스트에 추가</button><button className="button quiet" disabled={busy} onClick={() => void act("decline")}>거절</button></div> : null}{offer.status === "INTERESTED" && active ? <div className="form-actions"><button className="button primary" disabled={busy || expired} onClick={() => void act("select")}>이 후보와 협의 요청</button>{offer.source === "BUSINESS_SOURCED" ? <button className="button quiet" disabled={busy} onClick={() => void act("withdraw")}>제안 철회</button> : null}</div> : null}{offer.status === "SENT" && offer.source === "BUSINESS_SOURCED" && active ? <div className="form-actions"><button className="button quiet" disabled={busy || expired} onClick={() => void act("withdraw")}>제안 철회</button></div> : null}</> : null}
    {side === "creator" && ["INTERESTED", "APPLIED"].includes(offer.status) && !editing ? <section className="response-summary"><h4>{applied ? "보낸 지원" : "보낸 응답"}</h4><dl className="detail-list">{[["희망 보수", `${number(offer.creator_fee)}원`], ["콘텐츠 아이디어·조건", offer.idea], ["가능 일정", offer.available_schedule]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}{offer.shared_fields.length ? <div><dt>공유한 인증 데이터</dt><dd>{offer.shared_fields.map(field => field === "summary" ? "성과" : "연령·성별·국가별 시청자").join(", ")}</dd></div> : null}</dl>{active && !expired ? <div className="form-actions"><button className="button quiet" disabled={busy} onClick={() => setEditing(true)}>{applied ? "지원 수정" : "응답 수정"}</button>{applied ? <button className="button quiet" disabled={busy} onClick={() => void act("withdraw")}>지원 철회</button> : null}</div> : null}</section> : null}
    {showForm ? <form className="matching-form response-form" onSubmit={event => { event.preventDefault(); void act(applied ? "update_application" : "interested", { creator_fee: Number(fee), idea, available_schedule: schedule, shared_fields: sharedFields }); }}>
      <h4>{applied ? "지원 수정" : offer.status === "INTERESTED" ? "응답 수정" : "참여 조건"}</h4><label>희망 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label><label>콘텐츠 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} /></label><label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} /></label>
      <p className="action-consent">참여 의향을 전달하면 {offer.company_name}에 채널 이름·주소와 이번 제안의 보수·일정·아이디어가 공유됩니다.</p>
      <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend><label className="consent"><input type="checkbox" className="check" checked={summary} onChange={e => setSummary(e.target.checked)} /><span>최근 28일 성과</span></label><label className="consent"><input type="checkbox" className="check" checked={audience} onChange={e => setAudience(e.target.checked)} /><span>최근 28일 연령·성별·국가별 시청자</span></label></fieldset>
      <div className="form-actions"><button className="button primary" disabled={busy} type="submit">{applied ? "수정한 지원 전달" : offer.status === "INTERESTED" ? "수정한 응답 전달" : "참여 의향 전달"}</button>{applied || offer.campaign.mode === "DIRECT" ? null : <button className="button quiet" type="button" disabled={busy || !fee || !idea || !schedule} onClick={() => void act("counter", { creator_fee: Number(fee), idea, available_schedule: schedule, shared_fields: [] })}>조건 조율 요청</button>}{editing ? <button className="button quiet" type="button" disabled={busy} onClick={() => setEditing(false)}>수정 취소</button> : null}<button className="button quiet" type="button" disabled={busy} onClick={() => void act(applied ? "withdraw" : "decline")}>{applied ? "지원 철회" : "거절"}</button></div>
    </form> : null}
    {offer.final_terms ? <section className="final-terms"><h4>최종 거래 조건 · 버전 {offer.terms_version}</h4><p className="preserve-text">{offer.final_terms}</p><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수 지급·계약은 외부에서 진행합니다. 양쪽이 같은 버전을 승인해야 조건이 확정됩니다.</p>{offer.status === "SELECTED" && active ? <button className="button primary" disabled={busy || approved === offer.terms_version} onClick={() => void act("approve_terms", { terms_version: offer.terms_version })}>{approved === offer.terms_version ? "승인 완료 · 상대방 확인 대기" : "최종 조건 승인"}</button> : null}</section> : null}
    {offer.status === "SELECTED" && active && offer.campaign.mode === "DIRECT" ? (proposing ? <form className="matching-form terms-form" onSubmit={event => { event.preventDefault(); const invalid = validateTermsInput(terms); if (invalid) { setError(invalid); return; } void act("propose_terms", { final_terms: terms.trim() }); }}>
      <h4>{offer.final_terms ? "최종 조건 다시 제안" : "최종 조건 제안"}</h4>
      <label className="full-width">거래 조건<textarea required maxLength={5000} rows={4} value={terms} onChange={e => setTerms(e.target.value)} placeholder="보수·일정·산출물·수정 범위 등 합의할 조건" /></label>
      <p className="small-muted">제안하면 버전이 올라가고 양쪽 승인이 초기화됩니다.</p>
      <div className="form-actions"><button className="button primary" disabled={busy} type="submit">제안하기</button><button className="button quiet" type="button" disabled={busy} onClick={() => setProposing(false)}>취소</button></div>
    </form> : <div className="form-actions"><button className="button quiet" disabled={busy} onClick={() => { setTerms(offer.final_terms); setProposing(true); }}>{offer.final_terms ? "조건 다시 제안" : "조건 제안하기"}</button></div>) : null}
    {["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status) ? (() => {
      const manage = <>
        {showRoom ? <CollabRoom offer={offer} side={side} csrf={csrf} onChanged={reload} /> : null}
        {["SELECTED", "CONFIRMED"].includes(offer.status) ? <section className="contact-sharing"><label className="consent"><input type="checkbox" className="check" checked={offer.contact_consent} disabled={busy} onChange={e => void act("contact", { consent: e.target.checked })} /><span>이 상대방에게 확인된 계정 이메일 공유를 승인합니다. 양쪽이 승인할 때만 표시됩니다.</span></label>{offer.contacts ? <p className="preserve-text">기업: {offer.contacts.business}<br />크리에이터: {offer.contacts.creator}</p> : null}</section> : null}
        {side === "creator" ? <button className="button quiet" disabled={busy} onClick={() => void act("revoke_share")}>{offer.campaign.mode === "DIRECT" && offer.status !== "CONFIRMED" ? "지원·정보 공유 철회" : "기업에 대한 정보 공유 철회"}</button> : null}
      </>;
      return offer.status === "INTERESTED" ? <details className="offer-manage" onToggle={e => { if ((e.target as HTMLDetailsElement).open) setManageOpen(true); }}><summary>협의·공유 관리{offer.room?.unread ? ` · 새 메시지 ${offer.room.unread}개` : ""}</summary>{manageOpen ? manage : null}</details> : manage;
    })() : null}
  </article>;
}

export function OfferList({ offers, side, csrf, reload, setError, ongoing = false }: { offers: Offer[]; side: "business" | "creator"; csrf: string; reload: () => Promise<void>; setError: (error: string) => void; ongoing?: boolean }) {
  return <section className="matching-section"><h2>{ongoing ? "진행 중 협업" : side === "business" ? "받은 후보 제안" : "받은 광고 제안"}</h2><p className="section-description">{ongoing ? "조건과 협의 내용을 한곳에서 확인하세요." : side === "business" ? "보수·타겟·일정을 비교하고 협의를 요청하세요." : "조건을 확인하고 참여·조건 변경·거절을 선택하세요."}</p>{offers.length ? <div className="card-list">{offers.map(offer => <OfferCard key={offer.id + offer.updated_at} offer={offer} side={side} csrf={csrf} reload={reload} setError={setError} />)}</div> : <p className="empty-report">{ongoing ? "진행 중인 협업이 없습니다." : side === "business" ? "후보를 기다리고 있어요. 요청 현황에서 진행 안내를 확인하세요." : "새 광고 제안을 기다리고 있어요. 제안이 도착하면 이곳에 표시됩니다."}</p>}</section>;
}
