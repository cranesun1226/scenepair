"use client";

import { useEffect, useState } from "react";
import { matchingApi, type Collaboration, type Offer } from "@/lib/matching-api";
import {
  AVAILABILITY,
  CATEGORIES,
  CONTENT_FORMATS,
  composeAvailability,
  parseAvailability,
  splitList,
} from "@/lib/matching-options";
import { OfferList } from "./matching-shared";
import { Chips, Segmented, Tabs } from "./ui";
import { groupCreatorOffers } from "@/lib/workspace-home";

type ProfileState = {
  available: boolean;
  categories: string[];
  excluded: string[];
  feeMin: string;
  feeMax: string;
  formats: string[];
  availabilityType: string;
  availableFrom: string;
  availableUntil: string;
  notes: string;
  legacy: string[];
};

const emptyState: ProfileState = {
  available: false,
  categories: [],
  excluded: [],
  feeMin: "",
  feeMax: "",
  formats: [],
  availabilityType: "",
  availableFrom: "",
  availableUntil: "",
  notes: "",
  legacy: [],
};

const FORMAT_VALUES = CONTENT_FORMATS.map(option => option.value);

function toState(profile: Collaboration): ProfileState {
  const availability = parseAvailability(profile.availability);
  const known = new Set([...CATEGORIES, ...FORMAT_VALUES]);
  const legacy = [
    ...splitList(profile.categories),
    ...splitList(profile.excluded_categories),
    ...splitList(profile.formats),
    availability.legacy || "",
  ].filter(item => item && !known.has(item));
  return {
    available: profile.available,
    categories: splitList(profile.categories).filter(item => CATEGORIES.includes(item)),
    excluded: splitList(profile.excluded_categories).filter(item => CATEGORIES.includes(item)),
    feeMin: profile.minimum_fee ? String(profile.minimum_fee) : "",
    feeMax: profile.maximum_fee ? String(profile.maximum_fee) : "",
    formats: splitList(profile.formats).filter(item => FORMAT_VALUES.includes(item)),
    availabilityType: availability.type,
    availableFrom: availability.from,
    availableUntil: availability.until,
    notes: profile.notes,
    legacy: [...new Set(legacy)],
  };
}

function validate(state: ProfileState) {
  if (!state.available) return "";
  if (!state.formats.length) return "가능한 콘텐츠 형식을 선택해 주세요.";
  const min = Number(state.feeMin);
  const max = Number(state.feeMax);
  if (!state.feeMin || !state.feeMax || !(min >= 0) || !(max > 0) || max < min)
    return "희망 보수 범위를 입력해 주세요. 최대 보수는 최소 보수 이상이어야 합니다.";
  if (!composeAvailability({ type: state.availabilityType, from: state.availableFrom, until: state.availableUntil }))
    return "가능 일정을 선택해 주세요.";
  return "";
}

export function CreatorMatching({ channelId, csrf, channelStatus, offers, section, onSection, onChanged, profileOnly = false }: { channelId?: string; csrf: string; channelStatus?: string; offers: Offer[]; section: string; onSection: (key: string) => void; onChanged: () => Promise<void>; profileOnly?: boolean }) {
  const [now, setNow] = useState(Date.now);
  const [state, setState] = useState(emptyState);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const groups = groupCreatorOffers(offers, now);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);

  async function reload(signal?: AbortSignal) {
    const conditions: { profile: Collaboration } | null = channelId
      ? await matchingApi(`matching/channels/${channelId}/profile/`, undefined, undefined, signal)
      : null;
    if (conditions && !signal?.aborted) setState(toState(conditions.profile));
    await onChanged();
  }
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setState(emptyState); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);

  function patch(part: Partial<ProfileState>) {
    setState(previous => ({ ...previous, ...part }));
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true); setError(""); setSuccess("");
    try {
      const message = validate(state);
      if (message) throw new Error(message);
      await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, {
        available: state.available,
        categories: state.categories.join(", "),
        excluded_categories: state.excluded.join(", "),
        minimum_fee: Number(state.feeMin) || 0,
        maximum_fee: state.feeMax ? Number(state.feeMax) : null,
        formats: state.formats.join(", "),
        availability: composeAvailability({ type: state.availabilityType, from: state.availableFrom, until: state.availableUntil }),
        notes: state.notes,
      });
      await reload();
      setSuccess("협업 조건을 저장했습니다.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const profileForm = <form className="matching-form" onSubmit={save}>
    <div className="switch-field">
      <button type="button" role="switch" aria-checked={state.available} aria-label="이 채널로 브랜드 매칭에 참여" className={state.available ? "switch active" : "switch"} disabled={channelStatus !== "CONNECTED"} onClick={() => patch({ available: !state.available })}>
        <span className="switch-knob" aria-hidden="true" />
      </button>
      <span className="switch-text">이 채널로 브랜드 매칭에 참여합니다.
        {channelStatus !== "CONNECTED" ? <small>채널이 연결된 상태에서만 참여할 수 있습니다.</small> : null}
      </span>
    </div>
    {state.available ? <>
      {state.legacy.length ? <p className="small-muted">이전 입력값은 새 선택지로 옮겨 주세요: {state.legacy.join(" · ")}</p> : null}
      <div className="form-grid">
        <Chips label="가능한 콘텐츠 형식 (필수)" options={CONTENT_FORMATS} values={state.formats} exclusive="상관 없음" onChange={formats => patch({ formats })} />
        <div className="chip-field">
          <span className="chip-label">희망 보수 범위 (필수)</span>
          <div className="range-inputs">
            <input type="number" min="0" inputMode="numeric" placeholder="최소 (원)" aria-label="최소 희망 보수" value={state.feeMin} onChange={e => patch({ feeMin: e.target.value })} />
            <span className="range-sep">~</span>
            <input type="number" min="0" inputMode="numeric" placeholder="최대 (원)" aria-label="최대 희망 보수" value={state.feeMax} onChange={e => patch({ feeMax: e.target.value })} />
          </div>
        </div>
        <div className="chip-field">
          <Segmented label="가능 일정 (필수)" options={AVAILABILITY} value={state.availabilityType} onChange={type => patch({ availabilityType: type })} />
          {state.availabilityType === "RANGE" ? <div className="range-inputs">
            <input type="date" aria-label="가능 시작일" value={state.availableFrom} onChange={e => patch({ availableFrom: e.target.value })} />
            <span className="range-sep">~</span>
            <input type="date" aria-label="가능 종료일" value={state.availableUntil} onChange={e => patch({ availableUntil: e.target.value })} />
          </div> : null}
        </div>
        <Chips label="협업 가능 업종" options={CATEGORIES.map(value => ({ value, label: value }))} values={state.categories} onChange={categories => patch({ categories })} noneLabel="상관 없음" />
        <Chips label="제외 업종" options={CATEGORIES.map(value => ({ value, label: value }))} values={state.excluded} onChange={excluded => patch({ excluded })} noneLabel="제외 없음" />
        <label className="full-width">특이사항 (선택)
          <textarea maxLength={5000} placeholder="예: 제품 사용 기간이 필요한 리뷰, 광고 표기 방식, 검수 방식 등" value={state.notes} onChange={e => patch({ notes: e.target.value })} />
        </label>
      </div>
      <p className="action-consent">저장하면 조건에 맞는 캠페인 제안을 받거나 원하는 캠페인에 직접 지원할 수 있습니다. 기업에는 개별 제안·지원에서 공유를 승인한 정보만 전달됩니다.</p>
    </> : null}
    <button className="button primary" type="submit" disabled={busy}>{busy ? "저장 중…" : "협업 조건 저장"}</button>
  </form>;

  return <section className="creator-matching"><div className="card-heading"><h2>{profileOnly ? "협업 조건" : "광고 제안과 협업"}</h2></div>{!profileOnly ? <Tabs variant="pill" className="matching-tabs" label="협업 메뉴" value={section} onChange={key => { onSection(key); setError(""); setSuccess(""); }} items={[{ key: "offers", label: `받은 제안·협업${groups.proposals.length ? ` ${groups.proposals.length}` : ""}` }, { key: "profile", label: "협업 조건" }]} /> : null}<div role={!profileOnly ? "tabpanel" : undefined} id={!profileOnly ? `tabs-${encodeURIComponent("협업 메뉴")}-panel` : undefined} aria-labelledby={!profileOnly ? `tabs-${encodeURIComponent("협업 메뉴")}-${section}` : undefined} tabIndex={!profileOnly ? 0 : undefined}>{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">협업 정보를 확인하고 있습니다…</p> : <>
    {section === "offers" && channelId && !state.available ? <div className="workspace-start"><h3>어떤 광고 제안을 받고 싶으세요?</h3><p>가능한 업종과 보수, 일정을 등록해 주세요.</p><button className="button primary" onClick={() => onSection("profile")}>협업 조건 등록</button></div> : null}
    {section === "profile" ? channelId ? <section className="matching-section"><p className="section-description">채널 분석과 별도로 협업 조건을 등록해 주세요. 조건에 맞는 제안이 오거나 캠페인 찾기에서 직접 지원할 수 있습니다.</p>{profileForm}</section> : <p className="empty-report">위에서 채널을 선택해 주세요.</p> : null}
    {section === "offers" ? <>
      <OfferList offers={groups.proposals} side="creator" csrf={csrf} reload={reload} setError={setError} />
      {groups.ongoing.length ? <OfferList offers={groups.ongoing} side="creator" csrf={csrf} reload={reload} setError={setError} ongoing /> : null}
      {groups.history.length ? <details className="workspace-history"><summary>지난 제안·협업</summary><OfferList offers={groups.history} side="creator" csrf={csrf} reload={reload} setError={setError} ongoing /></details> : null}
      {state.available && !groups.proposals.length ? <button className="button quiet" onClick={() => onSection("profile")}>협업 조건 수정</button> : null}
    </> : null}
  </>}</div></section>;
}
