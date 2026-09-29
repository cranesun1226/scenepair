"use client";

import { useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { timestamp } from "@/lib/creator-api";
import { matchingApi, type Offer, type SchedulePlan } from "@/lib/matching-api";
import type { RoomItem } from "@/lib/chat-summary";
import { validateScheduleInput } from "@/lib/safety";
import { feeRangeLabel } from "@/lib/matching-options";
import { EXPIRING_OFFER_STATUSES, dDay } from "@/lib/thread-format";
import { OfferCard, creatorFeeSummary } from "./matching-shared";
import { DisclosureSummary, Modal } from "./ui";

type Side = "business" | "creator";
const EXPIRING_OFFER = EXPIRING_OFFER_STATUSES;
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
  const closed = !!offer.closed_at;
  const canPropose = !closed && offer.member_ready && ["SELECTED", "CONFIRMED"].includes(offer.status);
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
    {effective ? <details open={!pending}><DisclosureSummary>확정된 일정 v{effective.version}</DisclosureSummary><ScheduleRows plan={effective} /></details> : !pending ? <p className="small-muted">{"단계별 기한을 제안하면 양쪽이 확인합니다."}</p> : null}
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
  const conditions = offer.collaboration;
  return <div className="offer-detail">
    <dl className="detail-list">{[["브랜드·제품", conditions.product_name], ["PPL 유형", offer.ppl_type_label || "협의"], ["일정", offer.available_schedule], ["산출물·필수 메시지", conditions.deliverables], ["활용 권리", conditions.rights], ["수정 횟수", `${conditions.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
    {conditions.product_url ? <a href={conditions.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
  </div>;
}

function ContextSummary({ offer, side }: { offer: Offer; side: Side }) {
  const due = EXPIRING_OFFER.includes(offer.status) ? dDay(offer.expires_at) : null;
  return <div className="workspace-context-section">
    <dl className="schedule-rows">
      <div><dt>상대</dt><dd>{side === "business" ? offer.channel_title : offer.company_name}</dd></div>
      <div><dt>PPL 유형</dt><dd>{offer.ppl_type_label || "협의"}</dd></div>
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

export function OfferContextPanel({ item, side, csrf, onChanged, setError, initialTab, request }: { item: RoomItem; side: Side; csrf: string; onChanged: () => Promise<void>; setError: (error: string) => void; initialTab: string; request: number }) {
  const terms = useRef<HTMLDetailsElement>(null);
  const schedule = useRef<HTMLDetailsElement>(null);
  useLayoutEffect(() => {
    const section = initialTab === "terms" ? terms.current : initialTab === "schedule" ? schedule.current : null;
    if (section) section.open = true;
  }, [initialTab, request]);
  const offer = item.offer;
  if (!offer) return null;
  return <div className="management-context">
    <section className="management-section"><h3>협업 요약</h3><ContextSummary offer={offer} side={side} /></section>
    <details ref={terms} className="management-section" open={initialTab === "terms"}><DisclosureSummary>협업 조건</DisclosureSummary><ContextTerms offer={offer} side={side} csrf={csrf} reload={onChanged} setError={setError} /></details>
    <details ref={schedule} className="management-section" open={initialTab === "schedule"}><DisclosureSummary>일정</DisclosureSummary><SchedulePanel offer={offer} side={side} csrf={csrf} onChanged={onChanged} onError={setError} /></details>
    <details className="management-section"><DisclosureSummary>{"제안 내용"}</DisclosureSummary><OfferDetailBody offer={offer} side={side} /></details>
  </div>;
}


/** URL ?thread 값을 읽고 popstate·스레드 이벤트에 동기화한다. 패널과 메인이 공유한다. */
