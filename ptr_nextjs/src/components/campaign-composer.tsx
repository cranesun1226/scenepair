"use client";

import { useRef, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/creator-api";
import type { Campaign } from "@/lib/matching-api";
import { AUDIENCE_AGES, AUDIENCE_GENDERS, CAMPAIGN_OBJECTIVES, COMPETITOR_LIMIT, PPL_TYPES, REVISIONS, SECONDARY_USE, composeAudience, composeRights, composeSchedule, feeRangeLabel } from "@/lib/matching-options";
import { CAMPAIGN_SECTIONS, FIELD_SECTION, draftPayload, emptyDraft, toDraft, validateCampaignDraft, type CampaignDraftPayload } from "@/lib/campaign-form";
import { Modal, Segmented, Select } from "./ui";
export type { CampaignDraftPayload } from "@/lib/campaign-form";

export function CampaignComposerModal({ campaign, busy, onSubmit, onClose, saveOnly = false }: { campaign?: Campaign; busy: boolean; onSubmit: (payload: CampaignDraftPayload, submit: boolean) => Promise<string>; onClose: () => void; saveOnly?: boolean }) {
  const [initial] = useState(() => campaign ? toDraft(campaign) : { ...emptyDraft });
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState("");
  const [review, setReview] = useState(false);
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const firstMissing = Object.keys(validateCampaignDraft(initial, true))[0];
  const [opened, setOpened] = useState<number[]>([campaign ? FIELD_SECTION[firstMissing] ?? 0 : 0]);
  const mode = campaign?.mode || "DIRECT";
  const locked = busy || saving;
  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);
  const incomplete = validateCampaignDraft(draft, true);
  const summaries = [draft.brand || "브랜드·제품을 입력하세요", [draft.objective, PPL_TYPES.find(type => type.value === draft.desiredPplType)?.label, composeSchedule({ type: draft.scheduleType, date: draft.scheduleDate, from: draft.scheduleFrom, until: draft.scheduleUntil })].filter(Boolean).join(" · ") || "목표와 조건을 선택하세요", draft.budgetMin || draft.budgetMax ? feeRangeLabel(Number(draft.budgetMin), Number(draft.budgetMax)) : "총예산 범위를 입력하세요", draft.deliverables.trim() || "산출물과 권리를 입력하세요"];

  function reveal(target: HTMLElement | null | undefined, block: "center" | "start") {
    if (!target) return;
    target.focus({ preventScroll: true });
    const scroll = target.closest<HTMLElement>(".dialog-body, .chat-tool-body");
    const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
    if (scroll) {
      const offset = target.getBoundingClientRect().top - scroll.getBoundingClientRect().top - scroll.clientTop;
      scroll.scrollTo({ top: scroll.scrollTop + offset - (block === "center" ? Math.max(0, (scroll.clientHeight - target.offsetHeight) / 2) : 0), behavior });
    } else target.scrollIntoView({ block, behavior });
  }

  function showErrors(next: Record<string, string>) {
    setErrors(next); setReview(false);
    const field = Object.keys(next)[0];
    const section = FIELD_SECTION[field];
    if (section != null) setOpened(previous => [...new Set([...previous, section])]);
    requestAnimationFrame(() => {
      const target = form.current?.querySelector<HTMLElement>(`[name="${field}"], [data-field="${field}"] button, [data-field="${field}"] input`);
      reveal(target, "center");
    });
  }
  function check() {
    const next = validateCampaignDraft(draft, true);
    setSubmitError("");
    if (Object.keys(next).length) { showErrors(next); return; }
    setErrors({}); setReview(true);
    requestAnimationFrame(() => reveal(form.current?.querySelector<HTMLElement>(".campaign-review"), "start"));
  }
  async function save(submit: boolean) {
    if (savingRef.current || busy) return false;
    const next = validateCampaignDraft(draft, submit);
    if (Object.keys(next).length) { showErrors(next); return false; }
    savingRef.current = true; setSaving(true); setErrors({}); setSubmitError("");
    try {
      const message = await onSubmit(draftPayload(draft), submit);
      if (message) { setSubmitError(message); return false; }
      return true;
    } catch (error) {
      if (error instanceof ApiError && Object.keys(error.fieldErrors).length) showErrors(Object.fromEntries(Object.entries(error.fieldErrors).map(([key, values]) => [key, values.join(" ")])));
      setSubmitError((error as Error).message); return false;
    } finally { savingRef.current = false; setSaving(false); }
  }
  function fieldError(name: string) { return errors[name] ? <p id={`campaign-error-${name}`} className="field-error" role="alert">{errors[name]}</p> : null; }
  function invalid(name: string) { return { "aria-invalid": !!errors[name], "aria-describedby": errors[name] ? `campaign-error-${name}` : undefined }; }
  function section(index: number, children: ReactNode) {
    const open = opened.includes(index);
    const missing = Object.keys(incomplete).some(field => FIELD_SECTION[field] === index);
    return <section className={`campaign-section${open ? " is-open" : ""}`}>
      <button type="button" className="campaign-section-toggle" aria-expanded={open} aria-controls={`campaign-section-${index}`} disabled={locked} onClick={() => setOpened(previous => open ? previous.filter(value => value !== index) : [...previous, index])}>
        <span><strong>{index + 1}. {CAMPAIGN_SECTIONS[index]}</strong><small>{summaries[index]}</small></span><span className="campaign-section-state">{missing ? "입력 필요" : "입력됨"}<span aria-hidden="true">{open ? " −" : " +"}</span></span>
      </button>
      <div id={`campaign-section-${index}`} hidden={!open}><fieldset disabled={locked} className="form-section"><legend className="sr-only">{CAMPAIGN_SECTIONS[index]}</legend>{children}</fieldset></div>
    </section>;
  }
  return <Modal title={campaign ? "의뢰 수정" : "새 의뢰"} onClose={onClose} busy={locked} dirty={dirty} onSaveDraft={() => save(false)}>
    <p className="section-description">{mode === "DIRECT" ? "조건을 작성하고 확인한 뒤 인플루언서에게 공개하세요." : "조건을 작성하면 포투런 상담을 요청할 수 있습니다."} 작성 중에는 초안으로 저장할 수 있어요.</p>
    {submitError ? <div role="alert" className="notice">{submitError}</div> : null}
    <form ref={form} className="matching-form campaign-form" noValidate onSubmit={event => { event.preventDefault(); if (saveOnly) void save(false); else if (review) void save(true); else check(); }} onChange={() => setReview(false)}>
      {draft.legacy.length ? <p className="small-muted">이전 조건: {draft.legacy.join(" · ")} · 공개 전에 해당 항목을 다시 선택해 주세요.</p> : null}
      {section(0, <div className="form-grid">
        <label>브랜드·제품<input name="brand" required maxLength={120} {...invalid("brand")} value={draft.brand} onChange={e => setDraft(p => ({ ...p, brand: e.target.value }))} placeholder="예: 슬립웰 베개" />{fieldError("brand")}</label>
        <label className="full-width">제품 URL (선택)<input name="product_url" type="url" {...invalid("product_url")} value={draft.productUrl} onChange={e => setDraft(p => ({ ...p, productUrl: e.target.value }))} placeholder="https://" />{fieldError("product_url")}</label>
      </div>)}
      {section(1, <><div className="form-grid">
        <div data-field="objective"><Select id="campaign-objective" {...invalid("objective")} label="캠페인 목표" value={draft.objective} onChange={objective => { setDraft(p => ({ ...p, objective })); setReview(false); }} options={CAMPAIGN_OBJECTIVES.map(value => ({ value, label: value }))} placeholder="목표 선택" />{fieldError("objective")}</div>
        <div data-field="desired_ppl_type"><Select id="campaign-ppl-type" {...invalid("desired_ppl_type")} label="희망 PPL 유형" value={draft.desiredPplType} onChange={desiredPplType => { setDraft(p => ({ ...p, desiredPplType })); setReview(false); }} options={PPL_TYPES} placeholder="유형 선택" />{fieldError("desired_ppl_type")}</div>
        <div className="chip-field"><span className="chip-label">목표 시청자 연령대 (선택)</span><div className="chip-group">{AUDIENCE_AGES.map(age => <button key={age} type="button" className={draft.audienceAges.includes(age) ? "chip active" : "chip"} aria-pressed={draft.audienceAges.includes(age)} onClick={() => { setReview(false); setDraft(p => ({ ...p, audienceAges: p.audienceAges.includes(age) ? p.audienceAges.filter(a => a !== age) : [...p.audienceAges, age] })); }}>{age}</button>)}</div></div>
        <Segmented label="목표 시청자 성별" options={AUDIENCE_GENDERS.map(value => ({ value, label: value }))} value={draft.audienceGender} onChange={audienceGender => { setReview(false); setDraft(p => ({ ...p, audienceGender })); }} />
        <div className="chip-field full-width" data-field="schedule"><Segmented label="희망 일정" options={[{ value: "DATE", label: "게시 희망일" }, { value: "RANGE", label: "기간 지정" }, { value: "FLEXIBLE", label: "협의" }]} value={draft.scheduleType} onChange={scheduleType => { setReview(false); setDraft(p => ({ ...p, scheduleType })); }} />
          {draft.scheduleType === "DATE" ? <input type="date" aria-label="게시 희망일" {...invalid("schedule")} value={draft.scheduleDate} onChange={e => setDraft(p => ({ ...p, scheduleDate: e.target.value }))} /> : null}
          {draft.scheduleType === "RANGE" ? <div className="range-inputs date-range-inputs"><label>시작일<input type="date" aria-label="희망 시작일" value={draft.scheduleFrom} onChange={e => setDraft(p => ({ ...p, scheduleFrom: e.target.value }))} /></label><label>종료일<input type="date" aria-label="희망 종료일" min={draft.scheduleFrom} value={draft.scheduleUntil} onChange={e => setDraft(p => ({ ...p, scheduleUntil: e.target.value }))} /></label></div> : null}{fieldError("schedule")}
        </div>
      </div><p className="small-muted">연령대를 선택하지 않으면 시청자는 상관 없음으로 처리됩니다.</p></>)}
      {section(2, <><div className="form-grid">
        <label>최소 총예산 (원)<input name="budget_min" type="text" inputMode="numeric" {...invalid("budget_min")} value={draft.budgetMin} onChange={e => setDraft(p => ({ ...p, budgetMin: e.target.value }))} />{fieldError("budget_min")}</label>
        <label>최대 총예산 (원)<input name="budget_max" type="text" inputMode="numeric" {...invalid("budget_max")} value={draft.budgetMax} onChange={e => setDraft(p => ({ ...p, budgetMax: e.target.value }))} />{fieldError("budget_max")}</label>
        <div data-field="revisions"><Select id="campaign-revisions" label="검수·수정 횟수" value={String(draft.revisions)} onChange={value => { setReview(false); setDraft(p => ({ ...p, revisions: Number(value) })); }} options={[...new Set([...REVISIONS, draft.revisions])].map(count => ({ value: String(count), label: `${count}회` }))} />{fieldError("revisions")}</div>
      </div><p className="small-muted">포투런 이용료는 무료입니다. 보수·제품·촬영 등 필요한 비용을 포함해 주세요. 계약과 지급은 외부에서 진행합니다.</p></>)}
      {section(3, <div className="form-grid">
        <label className="full-width">산출물·필수 메시지<textarea name="deliverables" required maxLength={5000} {...invalid("deliverables")} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, 노출 분량, 필수 메시지와 금지 표현 등" />{fieldError("deliverables")}</label>
        <Select id="campaign-rights-use" label="2차 활용" value={draft.rightsUse} onChange={rightsUse => { setReview(false); setDraft(p => ({ ...p, rightsUse })); }} options={SECONDARY_USE.map(value => ({ value, label: value }))} />
        <Select id="campaign-rights-competitor" label="경쟁사 제한" value={draft.rightsCompetitor} onChange={rightsCompetitor => { setReview(false); setDraft(p => ({ ...p, rightsCompetitor })); }} options={COMPETITOR_LIMIT.map(value => ({ value, label: value }))} />
      </div>)}
      {review ? <section className="campaign-review" tabIndex={-1} aria-label="공개 전 확인"><h3>{mode === "DIRECT" ? "공개 전 확인" : "상담 요청 전 확인"}</h3><dl className="detail-list">{[...CAMPAIGN_SECTIONS.map((label, i) => [label, summaries[i]]), ["대상 시청자", composeAudience({ ages: draft.audienceAges, gender: draft.audienceGender })], ["권리", composeRights({ use: draft.rightsUse, competitor: draft.rightsCompetitor })]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl><p className="small-muted">{mode === "DIRECT" ? "공개하면 인플루언서가 조건을 보고 지원할 수 있습니다." : "요청하면 포투런 상담방이 열립니다."}</p><button className="button quiet" type="button" onClick={() => setReview(false)}>조건 수정</button></section> : null}
      <div className="form-actions sticky-form-actions campaign-actions"><button className={saveOnly ? "button primary" : "button quiet"} type="button" disabled={locked} onClick={() => void save(false)}>{saveOnly ? "변경 저장" : "초안 저장"}</button>{!saveOnly ? <button className="button primary" type="submit" disabled={locked}>{locked ? "저장 중…" : review ? mode === "DIRECT" ? "캠페인 공개" : "상담 요청" : "공개 전 확인"}</button> : null}</div>
    </form>
  </Modal>;
}
