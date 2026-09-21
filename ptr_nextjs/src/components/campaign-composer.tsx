"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Campaign } from "@/lib/matching-api";
import {
  AUDIENCE_AGES,
  AUDIENCE_GENDERS,
  CAMPAIGN_OBJECTIVES,
  COMPETITOR_LIMIT,
  PPL_TYPES,
  REVISIONS,
  SECONDARY_USE,
  composeAudience,
  composeRights,
  composeSchedule,
  parseAudience,
  parseRights,
  parseSchedule,
} from "@/lib/matching-options";
import { Modal, Segmented, Select } from "./ui";

type DraftState = {
  brand: string; productUrl: string; objective: string; desiredPplType: string;
  audienceAges: string[]; audienceGender: string;
  scheduleType: string; scheduleDate: string; scheduleFrom: string; scheduleUntil: string;
  scheduleFallback: string;
  budgetMin: string; budgetMax: string; revisions: number;
  deliverables: string; rightsUse: string; rightsCompetitor: string;
  legacy: string[];
};

const emptyDraft: DraftState = {
  brand: "", productUrl: "", objective: "", desiredPplType: "",
  audienceAges: [], audienceGender: "무관",
  scheduleType: "", scheduleDate: "", scheduleFrom: "", scheduleUntil: "",
  scheduleFallback: "",
  budgetMin: "", budgetMax: "", revisions: 1,
  deliverables: "", rightsUse: "없음", rightsCompetitor: "없음",
  legacy: [],
};

function toDraft(campaign: Campaign): DraftState {
  const audience = parseAudience(campaign.audience);
  const schedule = parseSchedule(campaign.schedule);
  const rights = parseRights(campaign.rights);
  const legacy = [audience.legacy, schedule.legacy, rights.legacy].filter((item): item is string => !!item);
  return {
    brand: campaign.brand, productUrl: campaign.product_url,
    objective: CAMPAIGN_OBJECTIVES.includes(campaign.objective) ? campaign.objective : "",
    desiredPplType: PPL_TYPES.some(type => type.value === campaign.desired_ppl_type) ? campaign.desired_ppl_type! : "",
    audienceAges: audience.ages, audienceGender: audience.gender,
    scheduleType: schedule.type, scheduleDate: schedule.date, scheduleFrom: schedule.from, scheduleUntil: schedule.until,
    scheduleFallback: schedule.legacy || "",
    budgetMin: campaign.budget_min ? String(campaign.budget_min) : "",
    budgetMax: campaign.budget_max ? String(campaign.budget_max) : "",
    revisions: campaign.revisions,
    deliverables: campaign.deliverables,
    rightsUse: SECONDARY_USE.includes(rights.use) ? rights.use : "협의",
    rightsCompetitor: COMPETITOR_LIMIT.includes(rights.competitor) ? rights.competitor : "없음",
    legacy,
  };
}

function draftPayload(draft: DraftState) {
  return {
    brand: draft.brand,
    product_url: draft.productUrl,
    objective: draft.objective,
    desired_ppl_type: draft.desiredPplType,
    audience: composeAudience({ ages: draft.audienceAges, gender: draft.audienceGender }),
    budget_min: Number(draft.budgetMin) || 0,
    budget_max: Number(draft.budgetMax) || 0,
    schedule: composeSchedule({ type: draft.scheduleType, date: draft.scheduleDate, from: draft.scheduleFrom, until: draft.scheduleUntil }) || draft.scheduleFallback,
    deliverables: draft.deliverables,
    rights: composeRights({ use: draft.rightsUse, competitor: draft.rightsCompetitor }),
    revisions: draft.revisions,
  };
}

export type CampaignDraftPayload = ReturnType<typeof draftPayload>;

/** 어느 탭에서든 열리는 의뢰 작성·수정 모달. 저장은 부모가 처리하고 결과 메시지를 반환한다. */
export function CampaignComposerModal({ campaign, busy, onSubmit, onClose, saveOnly = false }: { campaign?: Campaign; busy: boolean; onSubmit: (payload: CampaignDraftPayload, submit: boolean) => Promise<string>; onClose: () => void; saveOnly?: boolean }) {
  const [draft, setDraft] = useState<DraftState>(() => campaign ? toDraft(campaign) : emptyDraft);
  const [step, setStep] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  const previousStep = useRef(step);
  useEffect(() => {
    if (previousStep.current === step) return;
    previousStep.current = step;
    formRef.current?.querySelector<HTMLElement>("fieldset:not([hidden]) legend")?.focus();
  }, [step]);
  const [submitError, setSubmitError] = useState("");
  const mode = campaign?.mode || "DIRECT";

  function advanceStep() {
    const invalid = step === 0 ? !draft.brand.trim()
      : step === 1 ? !draft.objective || !draft.desiredPplType || (draft.scheduleType === "DATE" && !draft.scheduleDate) || (draft.scheduleType === "RANGE" && (!draft.scheduleFrom || !draft.scheduleUntil))
      : step === 2 ? !draft.budgetMin || !draft.budgetMax || Number(draft.budgetMax) < Number(draft.budgetMin)
      : false;
    if (invalid) { setSubmitError("현재 단계의 필수 항목을 확인해 주세요."); return; }
    setSubmitError(""); setStep(previous => Math.min(3, previous + 1));
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const submit = submitter?.value === "submit";
    setSubmitError("");
    const message = await onSubmit(draftPayload(draft), submit);
    // 성공하면 부모가 모달을 닫는다. 실패 메시지만 이곳에 표시한다.
    if (message) setSubmitError(message);
  }

  return <Modal title={campaign ? "의뢰 수정" : "새 의뢰"} onClose={onClose}>
    <p className="section-description">목표와 조건을 단계별로 알려주세요. {mode === "DIRECT" ? "접수하면 크리에이터에게 바로 공개됩니다." : "접수 후 포투런 상담방이 열립니다."}</p>
    {submitError ? <div role="alert" className="notice">{submitError}</div> : null}
    <form ref={formRef} className="matching-form campaign-form" onSubmit={save}>
      <div className="request-step-heading"><p>{campaign ? "의뢰 수정" : "새 의뢰"} · {step + 1}/4</p><div className="request-step-track" role="progressbar" aria-label="의뢰 작성 단계" aria-valuemin={1} aria-valuemax={4} aria-valuenow={step + 1} aria-valuetext={`${step + 1}/4단계`}><span style={{ width: `${(step + 1) * 25}%` }} /></div></div>
      {draft.legacy.length ? <p className="small-muted">이전 입력값은 새 선택지로 다시 선택해 주세요: {draft.legacy.join(" · ")}</p> : null}
      <fieldset className="form-section" hidden={step !== 0} disabled={busy || step !== 0}><legend tabIndex={-1}>기본 정보</legend><div className="form-grid">
        <label>브랜드·제품<input required maxLength={120} value={draft.brand} onChange={e => setDraft(p => ({ ...p, brand: e.target.value }))} placeholder="예: 슬립웰 베개" /></label>
        <label className="full-width">제품 URL (선택)<input type="url" value={draft.productUrl} onChange={e => setDraft(p => ({ ...p, productUrl: e.target.value }))} placeholder="https://" /></label>
      </div></fieldset>
      <fieldset className="form-section" hidden={step !== 1} disabled={busy || step !== 1}><legend tabIndex={-1}>목표·시청자·일정</legend>
        <div className="form-grid">
          <Select id="campaign-objective" label="캠페인 목표" value={draft.objective} onChange={objective => setDraft(p => ({ ...p, objective }))} options={CAMPAIGN_OBJECTIVES.map(value => ({ value, label: value }))} placeholder="목표 선택" />
          <Select id="campaign-ppl-type" label="희망 PPL 유형" value={draft.desiredPplType} onChange={desiredPplType => setDraft(p => ({ ...p, desiredPplType }))} options={PPL_TYPES} placeholder="유형 선택" />
          <div className="chip-field"><span className="chip-label">목표 시청자 연령대</span><div className="chip-group">{AUDIENCE_AGES.map(age => <button key={age} type="button" className={draft.audienceAges.includes(age) ? "chip active" : "chip"} aria-pressed={draft.audienceAges.includes(age)} onClick={() => setDraft(p => ({ ...p, audienceAges: p.audienceAges.includes(age) ? p.audienceAges.filter(a => a !== age) : [...p.audienceAges, age] }))}>{age}</button>)}</div></div>
          <Segmented label="목표 시청자 성별" options={AUDIENCE_GENDERS.map(value => ({ value, label: value }))} value={draft.audienceGender} onChange={gender => setDraft(p => ({ ...p, audienceGender: gender }))} />
          <div className="chip-field">
            <Segmented label="희망 일정" options={[{ value: "DATE", label: "게시 희망일" }, { value: "RANGE", label: "기간 지정" }, { value: "FLEXIBLE", label: "협의" }]} value={draft.scheduleType} onChange={type => setDraft(p => ({ ...p, scheduleType: type }))} />
            {draft.scheduleType === "DATE" ? <input type="date" aria-label="게시 희망일" value={draft.scheduleDate} onChange={e => setDraft(p => ({ ...p, scheduleDate: e.target.value }))} /> : null}
            {draft.scheduleType === "RANGE" ? <div className="range-inputs"><input type="date" aria-label="희망 시작일" value={draft.scheduleFrom} onChange={e => setDraft(p => ({ ...p, scheduleFrom: e.target.value }))} /><span className="range-sep">~</span><input type="date" aria-label="희망 종료일" value={draft.scheduleUntil} onChange={e => setDraft(p => ({ ...p, scheduleUntil: e.target.value }))} /></div> : null}
          </div>
        </div>
        <p className="small-muted">연령대를 선택하지 않으면 시청자는 상관 없음으로 처리됩니다.</p>
      </fieldset>
      <fieldset className="form-section" hidden={step !== 2} disabled={busy || step !== 2}><legend tabIndex={-1}>예산</legend><div className="form-grid">
        <div className="chip-field"><span className="chip-label">총예산 범위 (필수)</span><div className="range-inputs"><input type="number" min="0" inputMode="numeric" placeholder="최소 (원)" aria-label="최소 총예산" value={draft.budgetMin} onChange={e => setDraft(p => ({ ...p, budgetMin: e.target.value }))} /><span className="range-sep">~</span><input type="number" min="0" inputMode="numeric" placeholder="최대 (원)" aria-label="최대 총예산" value={draft.budgetMax} onChange={e => setDraft(p => ({ ...p, budgetMax: e.target.value }))} /></div></div>
        <Select id="campaign-revisions" label="검수·수정 횟수" value={String(draft.revisions)} onChange={value => setDraft(p => ({ ...p, revisions: Number(value) }))} options={REVISIONS.map(count => ({ value: String(count), label: count === 3 ? "3회" : `${count}회` }))} />
      </div><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수·제품 제공·촬영 등 필요한 비용을 포함한 총예산을 입력해 주세요. 계약과 지급은 외부에서 진행합니다.</p></fieldset>
      <fieldset className="form-section" hidden={step !== 3} disabled={busy || step !== 3}><legend tabIndex={-1}>산출물·권리</legend><div className="form-grid">
        <label className="full-width">산출물·필수 메시지<textarea required maxLength={5000} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, 노출 분량, 필수 메시지와 금지 표현 등" /></label>
        <Select id="campaign-rights-use" label="2차 활용" value={draft.rightsUse} onChange={use => setDraft(p => ({ ...p, rightsUse: use }))} options={SECONDARY_USE.map(value => ({ value, label: value }))} />
        <Select id="campaign-rights-competitor" label="경쟁사 제한" value={draft.rightsCompetitor} onChange={competitor => setDraft(p => ({ ...p, rightsCompetitor: competitor }))} options={COMPETITOR_LIMIT.map(value => ({ value, label: value }))} />
      </div></fieldset>
      <div className="form-actions">{step > 0 ? <button className="button quiet" type="button" disabled={busy} onClick={() => { setSubmitError(""); setStep(step - 1); }}>이전</button> : null}<button className={saveOnly && step === 3 ? "button primary" : "button quiet"} type="submit" name="action" value="draft" formNoValidate disabled={busy}>{saveOnly ? "저장하기" : "초안 저장"}</button>{step < 3 ? <button key="advance" className="button primary" type="button" disabled={busy} onClick={advanceStep}>다음</button> : saveOnly ? null : <button key="submit" className="button primary" type="submit" name="action" value="submit" disabled={busy}>매칭 요청 접수</button>}<button className="button quiet" type="button" disabled={busy} onClick={onClose}>닫기</button></div>
    </form>
  </Modal>;
}
