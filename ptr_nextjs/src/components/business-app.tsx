"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, number, timestamp } from "@/lib/creator-api";
import { matchingApi, type Business, type BusinessSession, type Campaign, type MatchingNotification, type Offer } from "@/lib/matching-api";
import {
  AUDIENCE_AGES,
  AUDIENCE_GENDERS,
  CAMPAIGN_OBJECTIVES,
  CATEGORIES,
  COMPETITOR_LIMIT,
  CONTENT_FORMATS,
  REVISIONS,
  SECONDARY_USE,
  composeAudience,
  composeRights,
  composeSchedule,
  parseAudience,
  parseRights,
  parseSchedule,
  splitList,
} from "@/lib/matching-options";
import { RoleEntry } from "./role-entry";
import { BusinessHome } from "./business-home";
import { NotificationBell, OfferList } from "./matching-shared";
import { Badge, CAMPAIGN_TONES, ConfirmDialog, FileField, Segmented, Select, Tabs } from "./ui";
const CAMPAIGN_FALLBACK: Record<string, string> = { DRAFT: "초안을 저장했습니다.", NEEDS_INFO: "조건 보완이 필요합니다. 내용을 수정해 다시 접수해 주세요.", AGREED: "최종 조건이 확정되었습니다. 계약과 지급은 외부에서 진행합니다.", CLOSED: "종료된 요청입니다.", COMPLETED: "완료된 협업입니다." };

type DraftState = {
  brand: string; productUrl: string; category: string; objective: string;
  audienceAges: string[]; audienceGender: string;
  scheduleType: string; scheduleDate: string; scheduleFrom: string; scheduleUntil: string;
  budgetMin: string; budgetMax: string; format: string; revisions: number;
  deliverables: string; rightsUse: string; rightsCompetitor: string;
  legacy: string[];
};

const emptyDraft: DraftState = {
  brand: "", productUrl: "", category: "", objective: "",
  audienceAges: [], audienceGender: "무관",
  scheduleType: "", scheduleDate: "", scheduleFrom: "", scheduleUntil: "",
  budgetMin: "", budgetMax: "", format: "", revisions: 1,
  deliverables: "", rightsUse: "없음", rightsCompetitor: "없음",
  legacy: [],
};

const FORMAT_VALUES = CONTENT_FORMATS.map(option => option.value);

function toDraft(campaign: Campaign): DraftState {
  const audience = parseAudience(campaign.audience);
  const schedule = parseSchedule(campaign.schedule);
  const rights = parseRights(campaign.rights);
  const format = splitList(campaign.format)[0] || "";
  const legacy = [audience.legacy, schedule.legacy, rights.legacy, FORMAT_VALUES.includes(format) ? "" : campaign.format].filter((item): item is string => !!item);
  return {
    brand: campaign.brand, productUrl: campaign.product_url,
    category: CATEGORIES.includes(campaign.category) ? campaign.category : "",
    objective: CAMPAIGN_OBJECTIVES.includes(campaign.objective) ? campaign.objective : "",
    audienceAges: audience.ages, audienceGender: audience.gender,
    scheduleType: schedule.type, scheduleDate: schedule.date, scheduleFrom: schedule.from, scheduleUntil: schedule.until,
    budgetMin: campaign.budget_min ? String(campaign.budget_min) : "",
    budgetMax: campaign.budget_max ? String(campaign.budget_max) : "",
    format: FORMAT_VALUES.includes(format) ? format : "",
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
    category: draft.category,
    objective: draft.objective,
    audience: composeAudience({ ages: draft.audienceAges, gender: draft.audienceGender }),
    budget_min: Number(draft.budgetMin) || 0,
    budget_max: Number(draft.budgetMax) || 0,
    format: draft.format,
    schedule: composeSchedule({ type: draft.scheduleType, date: draft.scheduleDate, from: draft.scheduleFrom, until: draft.scheduleUntil }),
    deliverables: draft.deliverables,
    rights: composeRights({ use: draft.rightsUse, competitor: draft.rightsCompetitor }),
    revisions: draft.revisions,
  };
}

export function BusinessApp({ notice }: { notice?: string }) {
  const [session, setSession] = useState<BusinessSession>();
  const [tab, setTab] = useState("home");
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [email, setEmail] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [draft, setDraft] = useState<DraftState>(emptyDraft);
  const [editing, setEditing] = useState<string>();
  const [composing, setComposing] = useState(false);
  const [closing, setClosing] = useState<Campaign>();
  const uploadRef = useRef<HTMLFormElement>(null);

  async function reload(signal?: AbortSignal) {
    const me = await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    setSession(me);
    if (me.user) {
      const [requests, proposals, alerts] = await Promise.all([
        matchingApi<{ campaigns: Campaign[] }>("business/campaigns/", undefined, undefined, signal),
        matchingApi<{ offers: Offer[] }>("business/offers/", undefined, undefined, signal),
        matchingApi<{ notifications: MatchingNotification[] }>("business/notifications/", undefined, undefined, signal),
      ]);
      if (!signal?.aborted) { setCampaigns(requests.campaigns); setOffers(proposals.offers); setNotifications(alerts.notifications); }
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const fragment = new URLSearchParams(window.location.search).has("verify_email") ? window.location.hash.slice(1) : "";
    const token = fragment || sessionStorage.getItem("porturun_company_proof") || "";
    if (token) { setVerificationToken(token); sessionStorage.setItem("porturun_company_proof", token); window.history.replaceState(null, "", "/?verify_email=1"); }
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
    setEmail(session.business.corporate_email || session.business.login_email);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return false;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await act("profile/", { name, website, representative }, "기업 정보를 저장했습니다. 정보가 변경되면 다시 인증해 주세요.");
  }

  async function saveRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const submit = submitter?.value === "submit";
    setBusy(true); setError(""); setSuccess("");
    try {
      await matchingApi(`business/campaigns/${editing ? `${editing}/` : ""}save/`, session.csrf_token, { ...draftPayload(draft), submit });
      await reload(); setDraft(emptyDraft); setEditing(undefined); setComposing(false); setTab("requests"); setSuccess(submit ? "매칭 요청을 접수했습니다. 포투런이 조건을 검토한 뒤 안내드립니다." : "요청 초안을 저장했습니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi("business/verification/documents/", session.csrf_token, form); await reload(); uploadRef.current?.reset(); setSuccess("자료가 접수되었습니다. 검수 후 결과 또는 보완 요청을 안내드립니다."); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleEmail(enabled: boolean) {
    if (!session) return;
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>("account/email-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, email_enabled: result.email_enabled } });
    } catch (e) { setError((e as Error).message); }
  }

  async function toggleTalk(enabled: boolean) {
    if (!session) return;
    setError("");
    try {
      const result = await matchingApi<{ talk_enabled: boolean }>("account/talk-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, talk_enabled: result.talk_enabled } });
    } catch (e) { setError((e as Error).message); }
  }

  function openCompose(campaign?: Campaign) {
    setEditing(campaign?.id); setDraft(campaign ? toDraft(campaign) : emptyDraft);
    setComposing(true); setTab("requests"); setError(""); setSuccess("");
  }

  function openNotification(target: string) {
    setBellOpen(false); setError(""); setSuccess("");
    setTab(target === "profile" ? "settings" : ["requests", "settings", "home"].includes(target) ? target : ["offers", "ongoing", "room"].includes(target) ? "offers" : "home");
  }

  const business = session?.business;
  const needsInfo = !!business && !(business.name && business.website && business.representative);
  const needsVerification = !!business && !business.verified;
  const onboarding = needsInfo || needsVerification;

  const infoForm = (after: string) => <form className="matching-form profile-form" onSubmit={saveBusiness}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label></div><button className="button primary" disabled={busy} type="submit">{after}</button></form>;

  const verification = (business: Business) => <div className="verification-grid"><section className="matching-card"><h3>회사 이메일로 인증</h3><p>기업 사이트와 같은 도메인의 이메일을 사용해 주세요. 해당 주소로 받은 인증 링크를 확인합니다.</p><form className="matching-form" onSubmit={e => { e.preventDefault(); void act("verification/email/", { email }, "인증 메일을 보냈습니다. 요청한 계정으로 로그인한 브라우저에서 링크를 열어주세요."); }}><label>회사 이메일<input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label><button className="button primary" disabled={busy} type="submit">인증 메일 받기</button></form></section><section className="matching-card"><h3>회사 이메일이 없나요?</h3><p>재직증명서, 사업자등록증 또는 기업과 담당자의 관계를 확인할 수 있는 자료를 제출해 주세요. 검수 후 연락드리겠습니다.</p><p className="small-muted">주민등록번호·개인 주소 등 불필요한 개인정보는 가려주세요. PDF·PNG·JPG, 파일당 5MB 이하, 최대 3개. 자료는 운영자만 열람하며 검수 처리 후 30일이 지나면 삭제합니다.</p><form ref={uploadRef} className="matching-form" onSubmit={upload}><div className="matching-label"><span>인증자료 첨부</span><FileField name="document" accept=".pdf,.png,.jpg,.jpeg" required /></div><p className="action-consent">제출하면 기업 인증 검수를 위한 자료 처리에 동의하는 것으로 처리됩니다.</p><button className="button quiet" disabled={busy} type="submit">자료 제출·검수 요청</button></form>{business.documents.map(document => <div className="document-row" key={document.id}><span>{document.filename} · {timestamp(document.uploaded_at)}</span><button className="button quiet" disabled={busy} onClick={() => void act(`verification/documents/${document.id}/delete/`, {}, "자료를 삭제했습니다.")}>삭제</button></div>)}</section></div>;

  const onboardingPanel = business ? <section className="matching-section onboarding">
    <h2>매칭 요청을 접수하려면 기업 인증이 필요합니다</h2>
    <ol className="step-list">
      <li className={needsInfo ? "current" : "done"}>1. 기업 정보</li>
      <li className={needsVerification ? (needsInfo ? "" : "current") : "done"}>2. 기업 인증</li>
      <li>3. 요청 작성</li>
    </ol>
    {needsInfo ? <>
      <p className="section-description">요청할 기업의 정보를 알려주세요. 저장하면 인증 단계로 이어집니다.</p>
      {infoForm("저장하고 계속하기")}
    </> : <>
      {business.review_note ? <p className="setup-notice">{business.review_note}</p> : null}
      {verification(business)}
      <p className="section-description">기업 정보가 바뀌었다면 <button className="inline-action" onClick={() => setTab("settings")}>설정에서 수정</button>할 수 있습니다.</p>
    </>}
  </section> : null;

  const campaignForm = <form className="matching-form campaign-form" onSubmit={saveRequest}>
    {draft.legacy.length ? <p className="small-muted">이전 입력값은 새 선택지로 다시 선택해 주세요: {draft.legacy.join(" · ")}</p> : null}
    <fieldset className="form-section"><legend>기본 정보</legend><div className="form-grid">
      <label>브랜드·제품<input required maxLength={120} value={draft.brand} onChange={e => setDraft(p => ({ ...p, brand: e.target.value }))} placeholder="예: 슬립웰 베개" /></label>
      <Select id="campaign-category" label="업종" value={draft.category} onChange={category => setDraft(p => ({ ...p, category }))} options={CATEGORIES.map(value => ({ value, label: value }))} placeholder="업종 선택" />
      <label className="full-width">제품 URL (선택)<input type="url" value={draft.productUrl} onChange={e => setDraft(p => ({ ...p, productUrl: e.target.value }))} placeholder="https://" /></label>
    </div></fieldset>
    <fieldset className="form-section"><legend>목표·시청자·일정</legend>
      <div className="form-grid">
        <Select id="campaign-objective" label="캠페인 목표" value={draft.objective} onChange={objective => setDraft(p => ({ ...p, objective }))} options={CAMPAIGN_OBJECTIVES.map(value => ({ value, label: value }))} placeholder="목표 선택" />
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
    <fieldset className="form-section"><legend>예산·형식</legend><div className="form-grid">
      <div className="chip-field"><span className="chip-label">총예산 범위 (필수)</span><div className="range-inputs"><input type="number" min="0" inputMode="numeric" placeholder="최소 (원)" aria-label="최소 총예산" value={draft.budgetMin} onChange={e => setDraft(p => ({ ...p, budgetMin: e.target.value }))} /><span className="range-sep">~</span><input type="number" min="0" inputMode="numeric" placeholder="최대 (원)" aria-label="최대 총예산" value={draft.budgetMax} onChange={e => setDraft(p => ({ ...p, budgetMax: e.target.value }))} /></div></div>
      <Select id="campaign-format" label="콘텐츠 형식" value={draft.format} onChange={format => setDraft(p => ({ ...p, format }))} options={CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label, hint: option.hint }))} placeholder="형식 선택" />
      <Select id="campaign-revisions" label="검수·수정 횟수" value={String(draft.revisions)} onChange={value => setDraft(p => ({ ...p, revisions: Number(value) }))} options={REVISIONS.map(count => ({ value: String(count), label: count === 3 ? "3회" : `${count}회` }))} />
    </div><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수·제품 제공·촬영 등 필요한 비용을 포함한 총예산을 입력해 주세요. 계약과 지급은 외부에서 진행합니다.</p></fieldset>
    <fieldset className="form-section"><legend>산출물·권리</legend><div className="form-grid">
      <label className="full-width">산출물·필수 메시지<textarea required maxLength={5000} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, 노출 분량, 필수 메시지와 금지 표현 등" /></label>
      <Select id="campaign-rights-use" label="2차 활용" value={draft.rightsUse} onChange={use => setDraft(p => ({ ...p, rightsUse: use }))} options={SECONDARY_USE.map(value => ({ value, label: value }))} />
      <Select id="campaign-rights-competitor" label="경쟁사 제한" value={draft.rightsCompetitor} onChange={competitor => setDraft(p => ({ ...p, rightsCompetitor: competitor }))} options={COMPETITOR_LIMIT.map(value => ({ value, label: value }))} />
    </div></fieldset>
    <div className="form-actions"><button className="button quiet" type="submit" name="action" value="draft" formNoValidate disabled={busy}>초안 저장</button><button className="button primary" type="submit" name="action" value="submit" disabled={busy || !business?.verified}>매칭 요청 접수</button><button className="button quiet" type="button" onClick={() => { setComposing(false); setEditing(undefined); setDraft(emptyDraft); }}>목록으로</button></div>
    {!business?.verified ? <p className="action-consent">기업 인증을 완료하면 매칭 요청을 접수할 수 있습니다.</p> : null}
  </form>;

  return <main id="main" className={`business-page${session && !session.user ? " business-page--entry" : ""}`}>
    {error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}
    {loading ? <p role="status" className="loading">광고 협업을 준비하고 있습니다…</p> : !session?.user ? <RoleEntry csrf={session?.csrf_token || ""} configured={!!session?.oauth_configured} business /> : <>
      <div className="dashboard-heading"><div><h1>내 광고 협업</h1><p>{business?.name || session.user.name} · 섭외와 조건 협의를 한곳에서</p></div>
        <div className="heading-actions">
          <NotificationBell items={notifications} busy={busy} open={bellOpen} onOpenChange={setBellOpen} onRead={async id => { await act(`notifications/${id}/read/`, {}, ""); }} onOpen={item => openNotification(item.target)} />
          <button className="button quiet" disabled={busy} onClick={async () => { await act("auth/logout/", {}, ""); window.location.assign("/"); }}>로그아웃</button>
        </div>
      </div>
      <Tabs className="business-tabs" label="기업 메뉴" value={tab} onChange={key => { setTab(key); setError(""); setSuccess(""); if (key !== "requests") setComposing(false); }} items={[{ key: "home", label: "홈" }, { key: "requests", label: "요청" }, { key: "offers", label: "후보·협의" }, { key: "settings", label: "설정" }]} />
      {verificationToken ? <section className="setup-notice"><p>요청한 회사 이메일의 인증 링크를 확인합니다.</p><button className="button primary" disabled={busy} onClick={async () => { const ok = await act("verification/email/confirm/", { token: verificationToken }, "회사 이메일 확인이 완료되었습니다."); if (ok) { setVerificationToken(""); sessionStorage.removeItem("porturun_company_proof"); window.history.replaceState(null, "", "/"); openCompose(); } }}>회사 이메일 인증 완료하기</button></section> : null}
      {tab === "home" ? <>
        {onboarding ? <div className="workspace-start"><h2>매칭 요청 전에 기업 인증을 완료해 주세요</h2><p>기업 정보 등록과 인증은 처음 한 번만 진행됩니다. 인증이 끝나면 바로 요청을 작성할 수 있습니다.</p><button className="button primary" onClick={() => { setTab("requests"); setComposing(true); setEditing(undefined); }}>인증 시작하기</button></div> : null}
        <BusinessHome campaigns={campaigns} offers={offers} onNew={() => openCompose()} onOpen={(campaign, action) => { if (action.compose) openCompose(campaign); else setTab(action.tab === "profile" ? "settings" : action.tab); }} />
      </> : null}
      {tab === "requests" ? composing ? (onboarding && !editing ? onboardingPanel : <section className="matching-section"><h2>{editing ? "매칭 요청 수정" : "새 매칭 요청"}</h2><p className="section-description">실제 집행할 예산과 일정을 알려주세요. 포투런이 조건을 확인한 뒤 유튜버를 섭외합니다.</p>{campaignForm}</section>) : <section className="matching-section"><div className="card-heading"><h2>요청 현황</h2><button className="button primary" onClick={() => openCompose()}>새 요청</button></div>{campaigns.length ? <div className="card-list">{campaigns.map(campaign => <article className="matching-card" key={campaign.id}><div className="card-heading"><h3>{campaign.title || "제목 없는 요청"}</h3><Badge tone={CAMPAIGN_TONES[campaign.status] || "neutral"}>{campaign.status_label}</Badge></div><p>{[campaign.brand, campaign.budget_min || campaign.budget_max ? `${number(campaign.budget_min)}~${number(campaign.budget_max)}원` : "", campaign.schedule].filter(Boolean).join(" · ")}</p><p className="preserve-text">{campaign.public_note || CAMPAIGN_FALLBACK[campaign.status] || "포투런이 조건을 확인하고 있습니다."}</p>{campaign.next_update_at ? <p className="small-muted">다음 안내: {timestamp(campaign.next_update_at)}</p> : null}<div className="form-actions">{["DRAFT", "NEEDS_INFO"].includes(campaign.status) ? <button className="button primary" onClick={() => openCompose(campaign)}>수정·접수하기</button> : null}{!["CLOSED", "COMPLETED", "AGREED"].includes(campaign.status) ? <button className="button danger" disabled={busy} onClick={() => setClosing(campaign)}>요청 종료</button> : null}</div></article>)}</div> : <div className="empty-report"><p>등록한 요청이 없습니다.</p><p>새 요청을 작성하면 포투런이 조건을 검토하고 유튜버 섭외를 시작합니다.</p></div>}</section> : null}
      {tab === "offers" ? <OfferList offers={offers} side="business" csrf={session.csrf_token} reload={reload} setError={setError} /> : null}
      {tab === "settings" && business ? <div className="settings-groups">
        <section className="report-section settings"><div className="card-heading"><h2>기업 정보</h2><Badge tone={business.verified ? "success" : "warn"}>{business.status_label}</Badge></div>
          <p className="section-description">기업 정보가 변경되면 인증을 다시 진행합니다. 인증은 거래 이행이나 지급 능력을 보증하지 않습니다.</p>
          {business.review_note ? <p className="small-muted">{business.review_note}</p> : null}
          {infoForm("기업 정보 저장")}
          {needsVerification ? verification(business) : <p className="small-muted">인증이 완료되었습니다. {business.corporate_email ? `회사 이메일 ${business.corporate_email}` : "제출 자료로 검수되었습니다."}</p>}
        </section>
        <section className="report-section settings"><h2>알림</h2>
          {session.contact.talk_available ? <div className="switch-field">
            <button type="button" role="switch" aria-checked={session.contact.talk_enabled} aria-label="카카오톡 알림" className={session.contact.talk_enabled ? "switch active" : "switch"} onClick={() => void toggleTalk(!session.contact.talk_enabled)}><span className="switch-knob" aria-hidden="true" /></button>
            <span className="switch-text">새 메시지와 진행 안내를 카카오톡으로 받기<small>카카오톡 '나와의 채팅'으로 알림을 보내드립니다</small></span>
          </div> : <p className="small-muted">카카오 로그인의 '카카오톡 메시지 전송' 동의를 허용하면 카카오톡으로 진행 안내를 받을 수 있습니다. 동의는 다음 로그인 때 다시 확인할 수 있습니다.</p>}
          {session.contact.email_verified && session.contact.email ? <div className="switch-field">
            <button type="button" role="switch" aria-checked={session.contact.email_enabled} aria-label="이메일 알림" className={session.contact.email_enabled ? "switch active" : "switch"} onClick={() => void toggleEmail(!session.contact.email_enabled)}><span className="switch-knob" aria-hidden="true" /></button>
            <span className="switch-text">진행 안내를 카카오 계정 이메일로도 받기<small>{session.contact.email}</small></span>
          </div> : <p className="small-muted">카카오 계정에 확인된 이메일이 없어 이메일 알림을 사용할 수 없습니다. 진행 안내는 화면의 알림으로 확인할 수 있습니다.</p>}
        </section>
        <section className="report-section settings"><h2>계정</h2>
          <p>{session.user.name}님 · 카카오 계정으로 로그인 중입니다.</p>
          <button className="button quiet" disabled={busy} onClick={async () => { await act("auth/logout/", {}, ""); window.location.assign("/"); }}>로그아웃</button>
          <p className="small-muted">계정 연동 해제와 탈퇴는 카카오 계정의 연결된 서비스 관리에서 진행할 수 있습니다.</p>
        </section>
      </div> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
    </>}
  </main>;
}
